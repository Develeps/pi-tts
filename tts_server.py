#!/usr/bin/env python
"""Постоянный TTS-сервер (Silero, оффлайн): модель загружена один раз, синтез ~2с.

Запуск:  venv\Scripts\python.exe tts_server.py [--port 8765]
API:     POST http://127.0.0.1:8765/tts
         тело: {"text": "...", "voice": "aidar", "speed": 1.0, "sample_rate": 24000}
         ответ: {"wav": "<path>", "seconds": 2.3}
         POST http://127.0.0.1:8765/play  тело: {"wav": "<path>"} — проиграть WAV (winsound, без новых процессов)
         POST http://127.0.0.1:8765/stop — остановить проигрывание
         GET /health -> {"ok": true}
"""

import argparse
import json
import os
import sys
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(HERE, "out")
VALID_VOICES = {"aidar", "baya", "kseniya", "eugene", "xenia"}

MODEL = None


def get_model():
    global MODEL
    if MODEL is None:
        import torch

        torch.hub.set_dir(os.path.join(HERE, ".hub"))
        MODEL, _ = torch.hub.load(
            "snakers4/silero-models", "silero_tts", "ru", "v5_6_ru", trust_repo=True
        )
    return MODEL


def synthesize(text: str, voice: str = "aidar", speed: float = 1.0,
               sample_rate: int = 24000) -> dict:
    import numpy as np

    t0 = time.time()
    model = get_model()
    audio = model.apply_tts(
        text=text, speaker=voice, sample_rate=sample_rate,
        put_accent=True, put_stress_homo=True, put_yo=True, put_yo_homo=True,
    )
    samples = audio.numpy().astype(np.float32)
    if abs(speed - 1.0) > 1e-3:
        n = samples.shape[0]
        new_n = max(1, int(n / speed))
        samples = np.interp(
            np.linspace(0, 1, new_n, endpoint=False),
            np.linspace(0, 1, n, endpoint=False),
            samples,
        ).astype(np.float32)
    data = (np.clip(samples, -1.0, 1.0) * 32767).astype(np.int16)

    os.makedirs(OUT_DIR, exist_ok=True)
    out_path = os.path.join(OUT_DIR, time.strftime("%Y%m%d-%H%M%S") + f"-{int(t0 % 1000):03d}.wav")
    with wave.open(out_path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(data.tobytes())
    return {"wav": out_path, "seconds": round(time.time() - t0, 2)}


import threading
import winsound

_PLAY_LOCK = threading.Lock()
_PLAYING = False


def _play_wav_threaded(path: str, seconds_hint: float) -> None:
    global _PLAYING
    with _PLAY_LOCK:
        _PLAYING = True
    winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC)
    threading.Timer(max(0.5, seconds_hint + 0.5), lambda: _set_playing(False)).start()


def _set_playing(v: bool) -> None:
    global _PLAYING
    with _PLAY_LOCK:
        _PLAYING = v


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        sys.stderr.write("[tts] " + (fmt % args) + "\n")

    def _send(self, code: int, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            self._send(200, {"ok": True, "model_loaded": MODEL is not None,
                             "playing": _PLAYING})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        if self.path in ("/play", "/stop"):
            length = int(self.headers.get("Content-Length", 0))
            payload = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
            if self.path == "/stop":
                with _PLAY_LOCK:
                    _PLAYING = False
                winsound.PlaySound(None, winsound.SND_PURGE | winsound.SND_ASYNC)
                self._send(200, {"ok": True, "stopped": True})
                return
            wav = payload.get("wav") or ""
            if not wav or not os.path.isfile(wav):
                self._send(400, {"error": f"wav not found: {wav}"})
                return
            _play_wav_threaded(wav, float(payload.get("seconds_hint", 0)))
            self._send(200, {"ok": True, "playing": wav})
            return
        if self.path != "/tts":
            self._send(404, {"error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            text = (payload.get("text") or "").strip()
            if not text:
                self._send(400, {"error": "empty text"})
                return
            voice = payload.get("voice", "aidar")
            if voice not in VALID_VOICES:
                self._send(400, {"error": f"voice must be one of {sorted(VALID_VOICES)}"})
                return
            speed = float(payload.get("speed", 1.0))
            sample_rate = int(payload.get("sample_rate", 24000))
            result = synthesize(text, voice, speed, sample_rate)
            result["seconds_hint"] = result.get("seconds", 0)
            self._send(200, result)
        except Exception as e:  # noqa: BLE001
            self._send(500, {"error": str(e)})


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args()

    print("loading model...", flush=True)
    get_model()
    print(f"ready on http://{args.host}:{args.port}", flush=True)
    ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
