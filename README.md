# pi-tts

Расширение для [pi coding agent](https://github.com/earendil-works/pi-coding-agent): оффлайн-синтез речи (Silero TTS, русские голоса).

## Возможности

- **Инструмент `speak`** — озвучить текст вслух (голоса: aidar, baya, kseniya, eugene, xenia).
  Синтез быстрый, проигрывание — **в фоне**, инструмент не блокируется.
- **`Escape`** — остановить текущее проигрывание речи (работает только когда что-то играет).
- **`/tts <текст> [голос]`** — озвучить текст командой.
- **`/stopvoice`** — остановить речь командой.
- TTS-сервер (`~/TTS_AI/tts_server.py`, порт 8765) поднимается автоматически при первом использовании.

## Установка

```bash
mkdir -p ~/.pi/agent/extensions/tts
cp index.ts ~/.pi/agent/extensions/tts/
```

Зависимости: Python-venv в `~/TTS_AI` с `tts_server.py` (настраивается через `TTS_AI_DIR`).
Затем `/reload` в pi.

## Лицензия

MIT

## MCP-сервер (`tts_mcp.py`)

Отдельный stdio MCP-сервер (`python tts_mcp.py`, порт синтеза 8765): инструменты
`speak` (асинхронное проигрывание, вызов не блокируется) и `stop_speak`
(остановка речи). Подключается в `~/.pi/agent/mcp.json`.
