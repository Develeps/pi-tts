#!/usr/bin/env python
"""MCP-сервер озвучки (Silero TTS, оффлайн, русский).

Транспорт: stdio. Подключается из Pi (~/.pi/agent/mcp.json) и других MCP-клиентов.

Инструменты:
  speak(text, voice, speed, play) — озвучить текст, опционально проиграть
  voices() — список доступных голосов

Внутренне использует tts_server.py (HTTP 127.0.0.1:8765), поднимает его сам,
если он не запущен (модель держится в одном экземпляре).
"""

import json
import subprocess
import sys
import time
import urllib.request
import urllib.error
from pathlib import Path

from mcp.server.mcpserver import MCPServer

HERE = Path(__file__).resolve().parent
SERVER_PY = HERE / "tts_server.py"
BASE_URL = "http://127.0.0.1:8765"
VOICES = ["aidar", "baya", "kseniya", "eugene", "xenia"]

mcp = MCPServer(
    "tts",
    instructions=(
        "Оффлайн-озвучка текста (Silero TTS, русские голоса). "
        "Инструмент speak синтезирует речь и при play=true проигрывает её динамиками."
    ),
)


def _http_json(method: str, path: str, payload: dict | None = None, timeout: float = 5) -> dict:
    url = BASE_URL + path
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if data:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _ensure_server() -> None:
    """Поднимает tts_server.py, если он не отвечает."""
    try:
        _http_json("GET", "/health", timeout=1.5)
        return
    except Exception:
        pass

    if not SERVER_PY.exists():
        raise RuntimeError(f"Не найден {SERVER_PY}")

    # pythonw.exe — без консольного окна
    pyw = Path(sys.executable).with_name("pythonw.exe")
    subprocess.Popen(
        [str(pyw) if pyw.exists() else sys.executable, str(SERVER_PY)],
        cwd=str(HERE),
        creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
        stdout=open(HERE / "server.log", "a", encoding="utf-8"),
        stderr=subprocess.STDOUT,
    )
    # ждём загрузки модели (до 90 секунд)
    deadline = time.time() + 90
    while time.time() < deadline:
        time.sleep(1)
        try:
            _http_json("GET", "/health", timeout=1.5)
            return
        except Exception:
            continue
    raise RuntimeError(f"TTS-сервер не поднялся за 90с. Лог: {HERE / 'server.log'}")


def _play(path: str) -> bool:
    """Проигрывает WAV через TTS-сервер (winsound) — без новых процессов и окон."""
    try:
        r = _http_json("POST", "/play", {"wav": path}, timeout=5)
        return bool(r.get("ok"))
    except Exception:
        return False


def _stop_play() -> bool:
    """Останавливает проигрывание на сервере."""
    try:
        r = _http_json("POST", "/stop", {}, timeout=5)
        return bool(r.get("ok"))
    except Exception:
        return False


@mcp.tool()
def speak(text: str, voice: str = "aidar", speed: float = 1.0, play: bool = True) -> str:
    """Озвучивает текст вслух через оффлайн Silero TTS (русские голоса).

    Args:
        text: текст для озвучки
        voice: голос — aidar, baya, kseniya, eugene, xenia (по умолчанию aidar)
        speed: скорость речи: 0.5 медленнее, 1.5 быстрее (по умолчанию 1.0)
        play: проиграть звук сразу динамиками (по умолчанию true);
              при false только сохраняется WAV-файл

    Returns:
        Путь к WAV-файлу, длительность синтеза и статус проигрывания.
    """
    text = text.strip()
    if not text:
        return "Ошибка: пустой текст"
    if voice not in VOICES:
        return f"Ошибка: голос должен быть одним из {', '.join(VOICES)}"

    try:
        _ensure_server()
        result = _http_json("POST", "/tts", {"text": text, "voice": voice, "speed": speed}, timeout=300)
    except urllib.error.HTTPError as e:
        return f"Ошибка синтеза HTTP {e.code}: {e.read().decode('utf-8', 'replace')}"
    except Exception as e:
        return f"Ошибка TTS: {e}"

    wav = result.get("wav", "?")
    seconds = result.get("seconds", "?")
    if play:
        ok = _play(wav)
        status = "играет в фоне" if ok else "НЕ удалось проиграть"
        return f"Озвучено ({status}): {wav} (синтез {seconds}с, голос {voice})"
    return f"Сохранено: {wav} (синтез {seconds}с, голос {voice})"


@mcp.tool()
def stop_speak() -> str:
    """Останавливает текущее проигрывание речи."""
    killed = _stop_play()
    return "Речь остановлена." if killed else "Сейчас ничего не играет."


@mcp.tool()
def voices() -> str:
    """Список доступных голосов Silero TTS."""
    return "Голоса: " + ", ".join(VOICES) + " (модель v5_6_ru, автоударения и омографы)"


if __name__ == "__main__":
    mcp.run()  # stdio
