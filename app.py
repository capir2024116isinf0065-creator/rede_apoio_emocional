from flask import Flask, render_template, request, redirect, url_for, session, flash
from flask_socketio import SocketIO, emit, join_room
from threading import Lock
import sqlite3
import uuid
import os
import re
import unicodedata
from datetime import datetime

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "chave-local-apenas-para-desenvolvimento")
socketio = SocketIO(app, cors_allowed_origins="*", async_mode="threading")
DB_PATH = os.path.join(os.path.dirname(__file__), "apoio.db")

# Moderação básica aprimorada para português brasileiro.
# A normalização abaixo ajuda a detectar acentos omitidos, repetições e
# substituições comuns por números/símbolos. Ainda assim, nenhum filtro
# automático consegue identificar 100% das ofensas ou do contexto.
TERMOS_OFENSIVOS = [
    # Insultos diretos
    "idiota", "imbecil", "burro", "burra", "estupido", "estupida",
    "retardado", "retardada", "otario", "otaria", "babaca", "trouxa",
    "palhaco", "palhaca", "cretino", "cretina", "inutil", " lixo ",
    "arrombado", "arrombada", "corno", "vagabundo", "vagabunda",
    "desgracado", "desgracada", "canalha", " verme ",
    # Palavrões e expressões ofensivas
    "merda", "bosta", "porra", "caralho", "cacete", "foda", "fodase",
    "foder", "fudido", "fudida", "puta", "puto", "putaria",
    "cuzao", "cuzona", "filho da puta", "filha da puta",
    "vai se foder", "vai tomar no cu", "vai pra merda",
    "vai a merda", "vai se ferrar",
    # Abreviações comuns em mensagens
    "fdp", "vsf", "tnc", "pqp", "pnc"
]

def normalizar_para_moderacao(texto):
    texto = texto.lower().strip()
    # Remove acentos: "otário" passa a ser "otario".
    texto = unicodedata.normalize("NFD", texto)
    texto = "".join(ch for ch in texto if unicodedata.category(ch) != "Mn")
    # Substituições comuns usadas para disfarçar palavrões.
    tabela = str.maketrans({
        "0": "o", "1": "i", "3": "e", "4": "a",
        "5": "s", "7": "t", "@": "a", "$": "s"
    })
    texto = texto.translate(tabela)
    # Remove símbolos entre letras: "p.u.t.a" -> "puta".
    texto = re.sub(r"(?<=[a-z])[^a-z0-9\s]+(?=[a-z])", "", texto)
    # Reduz letras repetidas: "buuuurro" -> "burro".
    texto = re.sub(r"(\w)\1{2,}", r"\1\1", texto)
    return texto

def contem_termo_ofensivo(texto):
    normalizado = normalizar_para_moderacao(texto)
    for termo in TERMOS_OFENSIVOS:
        termo_normalizado = normalizar_para_moderacao(termo.strip())
        # Limites de palavra evitam bloquear palavras maiores por acidente.
        padrao = r"(?<!\w)" + re.escape(termo_normalizado) + r"(?!\w)"
        if re.search(padrao, normalizado):
            return True
    return False

TERMOS_DE_RISCO = [
    "quero me matar", "vou me matar", "tirar minha vida", "suicidio",
    "suicídio", "me machucar", "não quero mais viver", "nao quero mais viver",
    "acabar com tudo"
]
MENSAGENS_SENTIMENTOS = {
    "ansiedade": "Respire com calma. Você não precisa resolver tudo agora. Dê um passo de cada vez; pedir ajuda também é uma forma de coragem.",
    "tristeza": "Sinto muito que você esteja passando por isso. Você merece acolhimento, e não precisa fingir que está tudo bem. Seus sentimentos importam.",
    "solidão": "Mesmo que agora pareça que você está sozinho, sua presença importa. Tente se aproximar de alguém de confiança. Você merece ser ouvido.",
    "estresse": "Parece que muita coisa está pesando ao mesmo tempo. Faça uma pausa, se possível. Você não precisa dar conta de tudo perfeitamente.",
    "medo": "Sentir medo não faz de você uma pessoa fraca. Vá no seu ritmo e procure alguém de confiança para conversar. Você não precisa enfrentar tudo sozinho.",
    "frustração": "É difícil quando as coisas não saem como esperamos. Um momento complicado não define sua capacidade nem seu futuro. Permita-se recomeçar.",
    "cansaço": "Você também precisa de cuidado e descanso. Seu valor não depende de produtividade. Se puder, faça uma pausa e respeite seus limites.",
    "raiva": "Sua raiva pode estar mostrando que algo importante precisa de atenção. Tente respirar e se afastar um pouco antes de agir. Você pode cuidar desse sentimento sem se machucar ou machucar alguém.",
    "insegurança": "Você não precisa ter todas as respostas nem ser perfeito. Reconheça o que já conseguiu enfrentar. Você merece a mesma gentileza que oferece aos outros.",
    "culpa": "Cometer erros faz parte de ser humano. Se houver algo a reparar, você pode fazer isso aos poucos. Um erro não resume quem você é."
}

# Filas e salas ficam em memória enquanto o servidor está ligado.
# Para um sistema real, use Redis/um serviço de filas compartilhado.
fila_lock = Lock()
filas = {"estudante": [], "ouvinte": []}
salas = {}  # room_id -> {"participantes": set(socket_ids), "usuarios": {sid: apelido}}

def conectar_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def iniciar_banco():
    with conectar_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS mensagens (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sala TEXT NOT NULL,
                autor TEXT NOT NULL,
                conteudo TEXT NOT NULL,
                criada_em TEXT NOT NULL
            )
        """)

def analisar_texto(texto):
    if contem_termo_ofensivo(texto):
        return "ofensa", False
    normalizado = normalizar_para_moderacao(texto)
    termos_risco_normalizados = [normalizar_para_moderacao(t) for t in TERMOS_DE_RISCO]
    risco = any(t in normalizado for t in termos_risco_normalizados)
    return None, risco

def alerta_risco():
    return (
        "Percebemos que você pode estar passando por um momento muito difícil. "
        "Você não precisa lidar com isso sozinho(a). Se houver perigo imediato, "
        "procure um adulto de confiança ou um serviço de emergência. "
        "O CVV oferece apoio emocional gratuito pelo telefone 188, 24 horas, "
        "e pelo chat em https://cvv.org.br/. Este site não é um serviço de emergência."
    )

@app.route("/")
def inicio():
    if "anon_id" not in session:
        session["anon_id"] = str(uuid.uuid4())[:8]
    return render_template("index.html", sentimentos=MENSAGENS_SENTIMENTOS)

@app.route("/acolhimento", methods=["POST"])
def acolhimento():
    sentimento = request.form.get("sentimento", "")
    mensagem = MENSAGENS_SENTIMENTOS.get(sentimento)
    if not mensagem:
        flash("Selecione um sentimento da lista.", "erro")
        return redirect(url_for("inicio"))
    return render_template("acolhimento.html", sentimento=sentimento, mensagem=mensagem)

@app.route("/chat", methods=["GET"])
def chat():
    if "anon_id" not in session:
        session["anon_id"] = str(uuid.uuid4())[:8]
    return render_template("chat.html", anon_id=session["anon_id"])

@app.route("/sobre")
def sobre():
    return render_template("sobre.html")

@socketio.on("entrar_fila")
def entrar_fila(data):
    papel = (data or {}).get("papel")
    if papel not in ("estudante", "ouvinte"):
        emit("erro_chat", {"mensagem": "Escolha estudante ou ouvinte para continuar."})
        return

    anon_id = session.get("anon_id")
    if not anon_id:
        anon_id = str(uuid.uuid4())[:8]
        session["anon_id"] = anon_id

    meu_sid = request.sid
    papel_oposto = "ouvinte" if papel == "estudante" else "estudante"

    with fila_lock:
        # Evita colocar o mesmo socket mais de uma vez na fila.
        for lista in filas.values():
            lista[:] = [item for item in lista if item["sid"] != meu_sid]

        if filas[papel_oposto]:
            parceiro = filas[papel_oposto].pop(0)
            room_id = str(uuid.uuid4())[:10]
            join_room(room_id)
            socketio.server.enter_room(parceiro["sid"], room_id, namespace="/")
            apelido = "Estudante-" + anon_id if papel == "estudante" else "Ouvinte-" + anon_id
            salas[room_id] = {
                "participantes": {meu_sid, parceiro["sid"]},
                "usuarios": {
                    meu_sid: apelido,
                    parceiro["sid"]: parceiro["apelido"]
                }
            }
            emit("pareado", {"sala": room_id, "parceiro": parceiro["apelido"]})
            socketio.emit(
                "pareado",
                {"sala": room_id, "parceiro": apelido},
                to=parceiro["sid"]
            )
        else:
            apelido = ("Estudante-" if papel == "estudante" else "Ouvinte-") + anon_id
            filas[papel].append({"sid": meu_sid, "apelido": apelido})
            emit("aguardando", {"mensagem": "Procurando alguém disponível. Assim que uma pessoa compatível entrar, vocês serão conectados."})

@socketio.on("enviar_mensagem")
def enviar_mensagem(data):
    data = data or {}
    room_id = data.get("sala")
    conteudo = str(data.get("mensagem", "")).strip()

    if not room_id or not conteudo or len(conteudo) > 1000:
        emit("erro_chat", {"mensagem": "Mensagem vazia ou maior que 1000 caracteres."})
        return
    sala = salas.get(room_id)
    if not sala or request.sid not in sala["participantes"]:
        emit("erro_chat", {"mensagem": "Sua sessão de conversa não está ativa."})
        return

    tipo, risco = analisar_texto(conteudo)
    if tipo == "ofensa":
        emit("erro_chat", {"mensagem": "Mensagem não enviada: identificamos uma possível ofensa. Mantenha o respeito."})
        return

    autor = sala["usuarios"].get(request.sid, "Participante anônimo")
    horario = datetime.now().strftime("%H:%M")
    with conectar_db() as conn:
        conn.execute(
            "INSERT INTO mensagens (sala, autor, conteudo, criada_em) VALUES (?, ?, ?, ?)",
            (room_id, autor, conteudo, horario)
        )

    socketio.emit("nova_mensagem", {
        "autor": autor,
        "mensagem": conteudo,
        "horario": horario,
        "sid": request.sid
    }, to=room_id)

    if risco:
        emit("alerta_risco", {"mensagem": alerta_risco()})

@socketio.on("sair_conversa")
def sair_conversa(data):
    room_id = (data or {}).get("sala")
    finalizar_participante(request.sid, room_id, avisar=True)

def finalizar_participante(sid, room_id=None, avisar=True):
    # Remove o socket de qualquer fila.
    with fila_lock:
        for lista in filas.values():
            lista[:] = [item for item in lista if item["sid"] != sid]

    salas_alvo = [room_id] if room_id else list(salas.keys())
    for rid in salas_alvo:
        sala = salas.get(rid)
        if not sala or sid not in sala["participantes"]:
            continue
        sala["participantes"].discard(sid)
        sala["usuarios"].pop(sid, None)
        if avisar:
            socketio.emit("parceiro_saiu", {"mensagem": "A outra pessoa encerrou a conversa. O histórico foi apagado. Você pode voltar à fila para encontrar alguém."}, to=rid)
        # A conversa termina quando qualquer participante sai: apaga o histórico
        # e invalida a sala para impedir novas mensagens nessa sessão encerrada.
        with conectar_db() as conn:
            conn.execute("DELETE FROM mensagens WHERE sala = ?", (rid,))
        salas.pop(rid, None)
        break

@socketio.on("disconnect")
def desconectar():
    finalizar_participante(request.sid, avisar=True)

iniciar_banco()

if __name__ == "__main__":
    socketio.run(
        app,
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 5000)),
        debug=True,
        allow_unsafe_werkzeug=True
    )
