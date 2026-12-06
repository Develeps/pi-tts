import { type ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";
import { spawn, spawnSync } from "node:child_process";
import { appendFileSync } from "node:fs";

const EXT_LOG = join(homedir(), "TTS_AI", "tts-ext.log");
function extLog(event: string, details = ""): void {
  try {
    appendFileSync(EXT_LOG, `[${new Date().toISOString()}] ${event}${details ? ` — ${details}` : ""}\n`, "utf8");
  } catch {
    /* лог не должен ломать озвучку */
  }
}
import { existsSync } from "node:fs";
import { join } from "node:path";
import { homedir } from "node:os";

const TTS_DIR = process.env.TTS_AI_DIR ?? join(homedir(), "TTS_AI");
const PY = join(TTS_DIR, "venv", "Scripts", "python.exe");
const SERVER = join(TTS_DIR, "tts_server.py");
const BASE_URL = "http://127.0.0.1:8765";

const VOICES = ["aidar", "baya", "kseniya", "eugene", "xenia"] as const;

async function healthCheck(timeoutMs = 1500): Promise<boolean> {
  try {
    const res = await fetch(`${BASE_URL}/health`, { signal: AbortSignal.timeout(timeoutMs) });
    return res.ok;
  } catch {
    return false;
  }
}

async function ensureServer(): Promise<string | null> {
  if (await healthCheck()) return null; // already running

  if (!existsSync(PY) || !existsSync(SERVER)) {
    return `Не найдены ${PY} или ${SERVER}. Установите зависимости в ${TTS_DIR} (см. README.md).`;
  }

  // spawn detached server
  spawn(PY, [SERVER], {
    cwd: TTS_DIR,
    detached: true,
    stdio: "ignore",
    windowsHide: true,
  }).unref();

  // wait up to 60s for model load
  for (let i = 0; i < 60; i++) {
    await new Promise((r) => setTimeout(r, 1000));
    if (await healthCheck(1000)) return null;
  }
  return `TTS-сервер не ответил за 60с. Проверьте лог: ${join(TTS_DIR, "server.log")}`;
}

async function synthesize(text: string, voice: string, speed: number): Promise<{ wav: string; seconds: number }> {
  const res = await fetch(`${BASE_URL}/tts`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text, voice, speed }),
    signal: AbortSignal.timeout(120_000),
  });
  const json = (await res.json()) as { wav?: string; seconds?: number; error?: string };
  if (!res.ok || !json.wav) throw new Error(json.error ?? `HTTP ${res.status}`);
  return { wav: json.wav, seconds: json.seconds ?? 0 };
}

/** Текущий процесс проигрывания WAV (для остановки по Escape). */
let playProc: ReturnType<typeof spawn> | null = null;

/** Убивает любой сторонний плеер SoundPlayer (например из MCP tts_mcp.py). */
function killExternalPlayers(): boolean {
  try {
    const r = spawnSync(
      "powershell",
      [
        "-NoProfile",
        "-Command",
        "Get-CimInstance Win32_Process -Filter \"Name='powershell.exe'\" | Where-Object { $_.CommandLine -like '*SoundPlayer*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }",
      ],
      { windowsHide: true, timeout: 10_000 },
    );
    extLog("killExternalPlayers", `код=${r.status}`);
    return r.status === 0;
  } catch {
    return false;
  }
}

function stopWav(): boolean {
  if (!playProc) {
    extLog("stop: playProc пуст");
    return false;
  }
  extLog("stop: kill");
  try {
    playProc.kill();
  } catch {
    /* уже мёртв */
  }
  playProc = null;
  return true;
}

/** Проигрывает WAV в фоне, не блокируя инструмент. */
let widgetSetter: ((lines: string[] | undefined) => void) | null = null;

function playWavAsync(path: string): void {
  stopWav();
  const ps = `(New-Object Media.SoundPlayer '${path.replace(/'/g, "''")}').PlaySync()`;
  playProc = spawn("powershell", ["-NoProfile", "-Command", ps], { windowsHide: true });
  extLog("play start", path);
  widgetSetter?.(["🔊 играет речь… Escape или /stopvoice — остановить"]);
  const clear = () => {
    playProc = null;
    widgetSetter?.(undefined);
  };
  playProc.on("exit", clear);
  playProc.on("error", clear);
}

export default function (pi: ExtensionAPI) {
  pi.registerTool({
    name: "speak",
    label: "Speak (TTS)",
    description:
      "Озвучивает текст вслух через оффлайн Silero TTS (русские голоса). " +
      "По умолчанию проигрывает WAV динамиками и возвращает путь к файлу. " +
      `Голоса: ${VOICES.join(", ")}.`,
    parameters: Type.Object({
      text: Type.String({ description: "Текст для озвучки" }),
      voice: Type.Optional(
        Type.String({ description: `Голос: ${VOICES.join(", ")} (по умолчанию aidar)` })
      ),
      speed: Type.Optional(
        Type.Number({ description: "Скорость речи: 0.5 медленнее, 1.5 быстрее (по умолчанию 1.0)" })
      ),
      play: Type.Optional(
        Type.Boolean({ description: "Проиграть звук сразу (по умолчанию true)" })
      ),
    }),
    async execute(_toolCallId, params) {
      const text = params.text?.trim();
      if (!text) {
        return { content: [{ type: "text", text: "Ошибка: пустой текст" }], details: {}, isError: true };
      }
      const voice = params.voice ?? "aidar";
      if (!VOICES.includes(voice as (typeof VOICES)[number])) {
        return {
          content: [{ type: "text", text: `Ошибка: голос должен быть одним из ${VOICES.join(", ")}` }],
          details: {},
          isError: true,
        };
      }
      const speed = params.speed ?? 1.0;
      const play = params.play ?? true;

      const serverError = await ensureServer();
      if (serverError) {
        return { content: [{ type: "text", text: `Ошибка TTS: ${serverError}` }], details: {}, isError: true };
      }

      try {
        const { wav, seconds } = await synthesize(text, voice, speed);
        if (play) playWavAsync(wav);
        return {
          content: [
            {
              type: "text",
              text: `Озвучено: ${wav} (${seconds}с, голос ${voice}${play ? ", играет в фоне; Escape — остановить" : ""})`,
            },
          ],
          details: { wav, seconds, voice, played: play },
        };
      } catch (e) {
        return {
          content: [{ type: "text", text: `Ошибка синтеза: ${e instanceof Error ? e.message : String(e)}` }],
          details: {},
          isError: true,
        };
      }
    },
  });

  pi.registerCommand("tts", {
    description: "Озвучить текст: /tts <текст> [голос]",
    handler: async (args, ctx) => {
      const parts = args.trim().split(/\s+/);
      const knownVoice = VOICES.find((v) => v === parts[parts.length - 1]);
      const voice = knownVoice ?? "aidar";
      const text = (knownVoice ? parts.slice(0, -1) : parts).join(" ");
      if (!text) {
        ctx.ui.notify("Использование: /tts <текст> [aidar|baya|kseniya|eugene|xenia]", "warning");
        return;
      }
      ctx.ui.notify(`Озвучиваю (${voice})...`, "info");
      const serverError = await ensureServer();
      if (serverError) {
        ctx.ui.notify(serverError, "error");
        return;
      }
      try {
        const { wav, seconds } = await synthesize(text, voice, 1.0);
        playWavAsync(wav);
        ctx.ui.notify(`Готово: ${wav} (${seconds}с). Escape — остановить.`, "info");
      } catch (e) {
        ctx.ui.notify(`Ошибка: ${e instanceof Error ? e.message : String(e)}`, "error");
      }
    },
  });

  pi.registerCommand("stopvoice", {
    description: "Остановить текущее проигрывание речи",
    handler: async (_args, ctx) => {
      ctx.ui.notify(stopWav() ? "Речь остановлена." : "Сейчас ничего не играет.", "info");
    },
  });

  // Escape останавливает проигрывание речи (только когда она играет).
  pi.on("session_start", async (_event, ctx) => {
    widgetSetter = (lines) => {
      try {
        ctx.ui.setWidget?.("tts-playing", lines);
      } catch {
        /* widget недоступен */
      }
    };
    try {
      extLog("session_start: onTerminalInput зарегистрирован");
      ctx.ui.onTerminalInput?.((data: string) => {
        // одиночный ESC (возможно двойной) — останавливаем речь,
        // в том числе плееры, запущенные извне (MCP tts_mcp.py)
        if (data === "\x1b" || data === "\x1b\x1b" || data.startsWith("\x1b\x1b")) {
          extLog("escape получен", JSON.stringify(data));
          const own = stopWav();
          const external = killExternalPlayers();
          if (own || external) {
            ctx.ui.notify("Речь остановлена (Escape).", "info");
            return { consume: true };
          }
        }
        return undefined;
      });
    } catch {
      /* onTerminalInput доступен только в интерактивном режиме */
    }
  });

}
