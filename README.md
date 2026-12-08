# Rede Anônima de Apoio Emocional — Chat em tempo real

Projeto acadêmico em Python + Flask + Flask-SocketIO, preparado para GitHub Codespaces.

## Funcionalidades
- Identificador temporário sem solicitar nome, e-mail ou matrícula.
- Seleção de sentimentos com mensagens de acolhimento.
- Pareamento automático em tempo real: estudante é conectado a um ouvinte.
- Mensagens instantâneas via WebSocket (Socket.IO).
- Filtro demonstrativo de termos ofensivos e alerta de risco com CVV 188.
- Encerramento da conversa e descarte das mensagens da sala.

## Executar no GitHub Codespaces
No terminal, na pasta que contém `app.py`, execute:

pip install -r requirements.txt
python app.py