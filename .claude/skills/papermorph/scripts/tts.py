"""Generate narration audio and word-mark timings with Edge TTS, Kokoro, or Gemini TTS.

Usage (from the project root; SKILL is this skill's folder):
    uv run --with edge-tts $SKILL/scripts/tts.py content/<book>/ch01/narration.en.json site/<book>/ch01/audio/en
    uv run --python 3.12 --with kokoro $SKILL/scripts/tts.py ...      # narration with "engine": "kokoro"
    python3 $SKILL/scripts/tts.py content/<book>/ch01/narration.zh-TW.json site/<book>/ch01/audio/zh-TW   # "engine": "gemini"

The narration file names the engine ("edge", the default, "kokoro", or "gemini"), the voice and the rate. Edge needs
network access. Kokoro (Apache 2.0) runs locally: its first run downloads the model (about 330 MB) and an English
dictionary; voices start with the accent's letter (am_michael, af_heart: American; bm_george, bf_emma: British) and its
word timings cover English. Gemini ("engine": "gemini") uses the local `gemini-api tts` CLI when available (or falls back
to the Gemini Interactions HTTPS API with GEMINI_API_KEY from env, ancestor .env or ~/.config/papermorph/.env), supports
built-in vv-video presets (riho, yusuke) and inline "voice|style" specs, and aligns word timestamps locally via
whisper-cli + OpenCC (falling back to character-weighted timing with a warning if whisper-cli/model is absent).
All engines need ffmpeg/ffprobe.

A book with several speakers lists them under "voices" ({name: {"voice", "rate", "pitch"}}) and writes a
beat as {"speaker": name, "text": ...}; plain string beats (and beats without a speaker) use the file's own voice. Pitch is Edge only ("+20Hz").
A speaker may also have "af", an ffmpeg audio filter (a filter graph when it has [labels]) run on each of its clips,
as eleven.py does: "asetrate=24000*1.22,aresample=24000,atempo=1/1.22" raises a voice with its length kept (both
engines give 24 kHz). The words and marks come from the untreated take, kept as .tts/<narration>.<beat>.mp3 beside
the narration file; the cache records the filter, so a rerun never treats a clip twice and a changed filter treats
the kept take again with no new request. A filter that changes the length by more than 0.06 s is named.

Respell a word for the voice with {{shown|spoken}}: the voice says "spoken", the captions show "shown"
({{Safety-II|Safety Two}}, {{IT|I T}}, {{Luria|LOO-ree-uh}}). The spoken text alone keys the cache, so wrapping
words the voice already says this way costs nothing.

Narration text may contain [[mark]] tags placed before a word. The output
timings.js records each clip's duration and the time (seconds) at which the
word after every mark starts, so page animations can wait for that word,
plus one caption cue per sentence. Only beats whose text or voice changed are
regenerated; spoken word times are cached, so caption and mark rules can change
without new audio.

Narration files are read as UTF-8 (a byte order mark is allowed) on every platform.
Keep beat ids and mark names ASCII: they become file names and JS keys, and are
printed to the console.

Edge sometimes answers a request with no audio (NoAudioReceived), more often for
some voices; such a beat is requested again up to MAX_ATTEMPTS times with growing
pauses. If it still gets none, a short test phrase in the same voice tells whether
the voice is unavailable or this beat's text is the problem, and the run stops.
"""

import asyncio
import base64
import difflib
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path


MARK = re.compile(r"\[\[(\w+)\]\]")
SAY = re.compile(r"\{\{([^|{}]+)\|([^{}]+)\}\}")   # {{shown|spoken}}: the voice reads "spoken", captions show "shown"
MAX_ATTEMPTS = 5          # requests per beat when Edge returns no audio
FIRST_RETRY_DELAY = 2     # seconds before the second request; doubles after each failure
PROBE_TEXT = "1, 2, 3."   # checks the voice after a beat fails; any voice reads digits in its own language


async def synth(text, voice, rate, mp3_path, pitch="+0Hz"):
    import edge_tts
    words = []  # (seconds, word)
    comm = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch, boundary="WordBoundary")
    with open(mp3_path, "wb") as f:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                words.append((chunk["offset"] / 1e7, chunk["text"]))
    return words


async def synth_with_retries(beat, text, voice, rate, mp3_path, pitch):
    """synth(), requested again after NoAudioReceived; each attempt rewrites mp3_path from the start."""
    from edge_tts.exceptions import NoAudioReceived
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            return await synth(text, voice, rate, mp3_path, pitch)
        except NoAudioReceived:
            if attempt == MAX_ATTEMPTS:
                raise
            delay = FIRST_RETRY_DELAY * 2 ** (attempt - 1)
            print(f"{beat}: Edge returned no audio, retrying in {delay} s (attempt {attempt + 1} of {MAX_ATTEMPTS})",
                  file=sys.stderr, flush=True)
            await asyncio.sleep(delay)


async def explain_no_audio(beat, voice, rate, out_dir):
    """The message for a beat that ran out of attempts: whether the voice or this beat's text failed."""
    from edge_tts.exceptions import NoAudioReceived
    with tempfile.NamedTemporaryFile(dir=out_dir, prefix=".probe-", suffix=".mp3", delete=False) as f:
        probe_path = Path(f.name)
    try:
        await synth(PROBE_TEXT, voice, rate, probe_path)  # default pitch
        voice_works = True
    except NoAudioReceived:
        voice_works = False
    finally:
        probe_path.unlink(missing_ok=True)
    if voice_works:
        return (f"{beat}: the voice {voice} works, but Edge returned no audio for this beat's text "
                f"{MAX_ATTEMPTS} times. Look for unusual characters in it, or split the beat.")
    return (f"{beat}: the voice {voice} returned no audio {MAX_ATTEMPTS} times, and also for a short test phrase, "
            "so the voice is unavailable at Edge right now; the text is not the cause. Completed beats are saved. "
            "Rerun later, or choose another voice for the whole book (uv run --with edge-tts edge-tts --list-voices).")


async def edge_beat(beat, text, voice, rate, mp3_path, out_dir, pitch):
    from edge_tts.exceptions import NoAudioReceived
    try:
        return await synth_with_retries(beat, text, voice, rate, mp3_path, pitch)
    except NoAudioReceived:
        raise SystemExit(await explain_no_audio(beat, voice, rate, out_dir)) from None


KOKORO = {}   # one pipeline per accent, loaded once per run


def kokoro_beat(text, voice, rate, mp3_path):
    """Synthesize locally with Kokoro; word start times come from its predicted durations."""
    import numpy as np
    from kokoro import KPipeline
    lang = voice[0]
    if lang not in KOKORO:
        KOKORO[lang] = KPipeline(lang_code=lang, repo_id="hexgrad/Kokoro-82M")
    speed = 1 + float(rate.rstrip("%")) / 100 if rate else 1
    words, chunks, offset = [], [], 0.0
    for r in KOKORO[lang](text, voice=voice, speed=speed):
        audio = np.asarray(r.audio, dtype=np.float32)
        for tk in r.tokens or []:
            if tk.start_ts is not None and any(c.isalnum() for c in tk.text):
                words.append((round(offset + tk.start_ts, 3), tk.text))
        chunks.append(audio)
        offset += len(audio) / 24000
    pcm = (np.clip(np.concatenate(chunks), -1, 1) * 32767).astype("<i2").tobytes()
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "s16le", "-ar", "24000", "-ac", "1", "-i", "-",
                    "-b:a", "64k", str(mp3_path)], input=pcm, check=True)
    return words


GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta"
GEMINI_DEFAULT_MODEL = "gemini-3.8-flash-tts"
_VV_MANDARIN_ONLY = (
    "Read the transcript word for word in Mandarin Chinese (Taiwan). Do not translate, do not add or drop any "
    "words, never insert any Japanese words or interjections. Numbers must be clearly understandable for a 12-year-old."
)
GEMINI_PRESETS = {
    # Project-agnostic prebuilt voices: work with ANY Gemini API key.
    "tw-female": (
        "Kore",
        "Speak the transcript verbatim in Mandarin Chinese (Taiwan). Warm, clear, encouraging teacher voice, "
        "natural Taiwan pronunciation and phrasing, steady pace about 4 syllables per second. Do not translate or add words.",
    ),
    "tw-male": (
        "Charon",
        "Speak the transcript verbatim in Mandarin Chinese (Taiwan). Calm, steady, clear male narrator voice, "
        "natural Taiwan pronunciation and phrasing, pace about 4 syllables per second. Do not translate or add words.",
    ),
    "tw-bright": (
        "Aoede",
        "Speak the transcript verbatim in Mandarin Chinese (Taiwan). Bright, friendly, lively storytelling voice, "
        "natural Taiwan pronunciation and phrasing, pace about 4 to 4.5 syllables per second. Do not translate or add words.",
    ),
    # Custom stored voices from vv-video (scoped to their owning GCP project; override in ~/.config/papermorph/voices.json if needed).
    "riho": (
        "voice_3b5y9u7904gp",
        "Speak the transcript exactly as written, in Mandarin Chinese (Taiwan). Do NOT translate it into Japanese. "
        "Every word must be Chinese. Only the ACCENT is Japanese: a very strong Japanese accent in Mandarin: flat "
        "tones, no retroflex sounds, Japanese vowels, sentence endings rising slightly. She speaks Mandarin fluently "
        "and fast, so the accent shows in the sounds, not in pauses. Persona: calm, clever, a little mysterious "
        "office worker. Fast pace, about 4 to 5 syllables per second; only a brief breath at commas.",
    ),
    "yusuke": (
        "voice_qee9zsjjeh6d",
        f"{_VV_MANDARIN_ONLY} Accent: a clear but light Japanese accent in Mandarin, like a Japanese person who has "
        "lived in Taiwan for years; every word easy to understand. Persona: gentle, slightly clumsy, proud section "
        "chief. Natural conversational pace, a little quicker than careful reading, about 4 syllables per second. "
        "Short breaths at commas only.",
    ),
}
GEMINI_PRESETS["tw-teacher"] = GEMINI_PRESETS["tw-female"]
GEMINI_PRESETS["台灣女聲"] = GEMINI_PRESETS["tw-female"]
GEMINI_PRESETS["台灣老師"] = GEMINI_PRESETS["tw-female"]
GEMINI_PRESETS["台灣男聲"] = GEMINI_PRESETS["tw-male"]
GEMINI_PRESETS["台灣輕快"] = GEMINI_PRESETS["tw-bright"]
GEMINI_PRESETS["voice_riho"] = GEMINI_PRESETS["riho"]
GEMINI_PRESETS["太田梨步"] = GEMINI_PRESETS["riho"]
GEMINI_PRESETS["voice_yusuke"] = GEMINI_PRESETS["yusuke"]
GEMINI_PRESETS["乃木憂助"] = GEMINI_PRESETS["yusuke"]

_VOICE_CONFIG_PATHS = (
    "~/.config/papermorph/voices.json",
    "~/.config/video-explainer-tw/voices.json",
)
_WHISPER_MODELS = (
    "~/models/plamo/ggml-large-v3-turbo.bin",
    "~/models/ggml-large-v3-turbo.bin",
    "~/models/ggml-medium-q5_0.bin",
    "~/models/ggml-small.bin",
    "~/models/ggml-base.bin",
)
_HAN_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")


def load_custom_voices() -> dict:
    """Load optional local Gemini voice aliases from PAPERMORPH_VOICES or ~/.config/{papermorph,video-explainer-tw}/voices.json."""
    out = {}
    paths = []
    if os.environ.get("PAPERMORPH_VOICES", "").strip():
        paths.append(Path(os.environ["PAPERMORPH_VOICES"].strip()).expanduser())
    paths.extend(Path(p).expanduser() for p in _VOICE_CONFIG_PATHS)
    # Apply lower-priority files first so higher-priority files (PAPERMORPH_VOICES > papermorph > video-explainer-tw) win.
    for path in reversed(paths):
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except Exception as e:
            print(f"WARNING {path}: could not read voices.json ({e}); skipped", file=sys.stderr)
            continue
        section = data.get("gemini", data) if isinstance(data, dict) else {}
        if isinstance(section, dict):
            out.update(section)
    return out


def _expand_alias_entry(entry) -> tuple[str, str]:
    if isinstance(entry, dict):
        return str(entry.get("voice") or "Kore").strip(), str(entry.get("style") or "").strip()
    if isinstance(entry, (list, tuple)) and len(entry) >= 2:
        return str(entry[0] or "Kore").strip(), str(entry[1] or "").strip()
    if isinstance(entry, str):
        raw = entry.strip()
        if raw.lower().startswith("gemini:"):
            raw = raw.split(":", 1)[1].strip()
        if "|" in raw:
            v, s = raw.split("|", 1)
            return v.strip() or "Kore", s.strip()
        return raw or "Kore", ""
    return "Kore", ""


def resolve_gemini_voice(voice: str, style: str = "", custom_voices: dict | None = None) -> tuple[str, str]:
    """Expand a Gemini voice spec (custom voices.json > built-in preset > direct voice, with optional 'gemini:' or 'voice|style')."""
    raw = str(voice or "Kore").strip()
    if raw.lower().startswith("gemini:"):
        raw = raw.split(":", 1)[1].strip() or "Kore"
    inline_style = ""
    if "|" in raw:
        raw, inline_style = (s.strip() for s in raw.split("|", 1))
    custom = load_custom_voices() if custom_voices is None else custom_voices
    hit = custom.get(raw) if raw in custom else custom.get(raw.lower())
    if hit is not None:
        voice_id, preset_style = _expand_alias_entry(hit)
    else:
        builtin = GEMINI_PRESETS.get(raw) or GEMINI_PRESETS.get(raw.lower())
        if builtin:
            voice_id, preset_style = builtin
        else:
            voice_id, preset_style = raw or "Kore", ""
    final_style = str(style or "").strip() or inline_style or preset_style
    return voice_id, final_style


def _gemini_404_hint(voice_id: str, msg: str) -> str:
    if voice_id.startswith("voice_") and ("404" in msg or "not_found" in msg.lower()):
        return (
            f"\nhint: custom voice {voice_id!r} belongs to the GCP project that created it. "
            "Put that project's GEMINI_API_KEY in ~/.config/papermorph/.env (or project .env), "
            "remap the alias in ~/.config/papermorph/voices.json, or switch to a portable prebuilt preset "
            "(tw-female, tw-male, tw-bright, Kore, Charon, Aoede)."
        )
    return ""


def gemini_api_key(start_dir=None) -> str | None:
    """Read GEMINI_API_KEY / GOOGLE_API_KEY from env, ancestor .env files, or ~/.config/{papermorph,video-explainer*}/.env."""
    for var in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        if os.environ.get(var, "").strip():
            return os.environ[var].strip()
    env_files = []
    seen = set()
    for base in [Path(start_dir).resolve() if start_dir else None, Path.cwd().resolve()]:
        if not base:
            continue
        cur = base if base.is_dir() else base.parent
        for _ in range(6):
            cand = cur / ".env"
            if cand not in seen:
                seen.add(cand)
                env_files.append(cand)
            if cur.parent == cur:
                break
            cur = cur.parent
    for cfg in ("~/.config/papermorph/.env", "~/.config/video-explainer-tw/.env", "~/.config/video-explainer/.env"):
        cand = Path(cfg).expanduser()
        if cand not in seen:
            seen.add(cand)
            env_files.append(cand)
    for env_path in env_files:
        if env_path.is_file():
            for line in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, _, v = line.partition("=")
                if k.strip() in ("GEMINI_API_KEY", "GOOGLE_API_KEY") and v.strip():
                    return v.strip().strip('"').strip("'")
    return None


def _find_bin(env_var: str, name: str, extra_paths: tuple[str, ...]) -> str | None:
    for cand in (os.environ.get(env_var), shutil.which(name), *(str(Path(p).expanduser()) for p in extra_paths)):
        if cand and Path(cand).is_file() and os.access(cand, os.X_OK):
            return cand
    return None


def find_gemini_cli() -> str | None:
    return _find_bin("GEMINI_API_CLI", "gemini-api", ("~/.local/bin/gemini-api", "/opt/homebrew/bin/gemini-api", "/usr/local/bin/gemini-api"))


def find_whisper_cli() -> str | None:
    return _find_bin("WHISPER_CLI", "whisper-cli", ("/opt/homebrew/bin/whisper-cli", "/usr/local/bin/whisper-cli"))


def find_whisper_model() -> str | None:
    env_m = os.environ.get("WHISPER_MODEL", "").strip()
    if env_m:
        p = Path(env_m).expanduser()
        if p.is_file():
            return str(p)
    for cand in _WHISPER_MODELS:
        p = Path(cand).expanduser()
        if p.is_file():
            return str(p)
    cached = sorted(glob.glob(str(Path("~/.cache/video-explainer-tw/whisper/*.bin").expanduser())))
    return cached[0] if cached else None


def _pcm_to_wav_bytes(pcm: bytes, mime: str) -> bytes:
    rate_m = re.search(r"(?:^|;)\s*rate=(\d+)(?:;|$)", mime or "", re.I)
    rate = int(rate_m.group(1)) if rate_m else 24000
    hdr = bytearray(44)
    hdr[0:4], hdr[4:8], hdr[8:12] = b"RIFF", (36 + len(pcm)).to_bytes(4, "little"), b"WAVE"
    hdr[12:16], hdr[16:20] = b"fmt ", (16).to_bytes(4, "little")
    hdr[20:22], hdr[22:24] = (1).to_bytes(2, "little"), (1).to_bytes(2, "little")
    hdr[24:28], hdr[28:32] = rate.to_bytes(4, "little"), (rate * 2).to_bytes(4, "little")
    hdr[32:34], hdr[34:36] = (2).to_bytes(2, "little"), (16).to_bytes(2, "little")
    hdr[36:40], hdr[40:44] = b"data", len(pcm).to_bytes(4, "little")
    return bytes(hdr) + pcm


def synth_gemini_cli(text: str, voice_id: str, model: str, style_prompt: str, out_wav: Path, lang: str = "", project_root=None) -> bool:
    cli = find_gemini_cli()
    if not cli:
        return False
    cmd = [cli, "tts", "--stdin", "--voice", voice_id, "--model", model, "--out", str(out_wav)]
    if style_prompt:
        cmd += ["--style", style_prompt]
    if lang:
        cmd += ["--language", lang]
    env = dict(os.environ)
    key = gemini_api_key(project_root)
    if key and not env.get("GEMINI_API_KEY"):
        env["GEMINI_API_KEY"] = key
    p = subprocess.run(cmd, input=text, capture_output=True, text=True, env=env, timeout=180)
    if p.returncode != 0:
        msg = (p.stderr or p.stdout or "").strip()[-800:]
        if key:
            msg = msg.replace(key, "[redacted]")
        raise SystemExit(f"gemini-api tts failed (exit {p.returncode}):\n{msg}{_gemini_404_hint(voice_id, msg)}")
    if not out_wav.is_file() or out_wav.stat().st_size == 0:
        printed = (p.stdout or "").strip().splitlines()
        if printed and Path(printed[-1].strip()).is_file():
            shutil.move(printed[-1].strip(), str(out_wav))
        else:
            raise SystemExit(f"gemini-api tts did not produce audio at {out_wav}")
    return True


def synth_gemini_http(text: str, voice_id: str, model: str, style_prompt: str, out_wav: Path, project_root=None) -> None:
    key = gemini_api_key(project_root)
    if not key:
        raise SystemExit("Gemini TTS needs `gemini-api` CLI on PATH (or ~/.local/bin/gemini-api) or GEMINI_API_KEY in env / .env / ~/.config/papermorph/.env")
    modern = model.startswith("gemini-3.8-")
    content = {
        "type": "text",
        "text": (f"Read the following text with this delivery: {style_prompt}\n\n{text}" if (not modern and style_prompt) else text),
    }
    if modern and style_prompt:
        content["annotations"] = [{"type": "speech_metadata", "style": style_prompt}]
    body = {
        "model": model,
        "input": [{"type": "user_input", "content": [content]}],
        "response_format": {"type": "audio", "mime_type": "audio/wav"} if modern else {"type": "audio"},
        "generation_config": {"speech_config": [{"voice": voice_id}]},
        "store": False,
    }
    req = urllib.request.Request(
        f"{GEMINI_API_BASE}/interactions",
        data=json.dumps(body).encode("utf-8"),
        headers={"x-goog-api-key": key, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            payload = json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        msg = e.read().decode(errors="replace")[:600].replace(key, "[redacted]")
        raise SystemExit(f"Gemini TTS HTTP {e.code}: {msg}{_gemini_404_hint(voice_id, f'{e.code} {msg}')}") from None
    except Exception as e:
        raise SystemExit(f"Gemini TTS request failed: {str(e).replace(key, '[redacted]')}") from None
    for step in payload.get("steps", []):
        if step.get("type") == "model_output":
            for item in step.get("content", []):
                if item.get("type") == "audio" and item.get("data"):
                    raw = base64.b64decode(item["data"])
                    mime = item.get("mime_type", "")
                    if not modern and mime.lower().startswith("audio/l16"):
                        raw = _pcm_to_wav_bytes(raw, mime)
                    out_wav.write_bytes(raw)
                    return
    raise SystemExit(f"Gemini TTS returned no audio: {json.dumps(payload)[:400]}")


def _opencc_tw(text: str) -> str:
    if not text or not _HAN_RE.search(text):
        return text
    cli = _find_bin("OPENCC_BIN", "opencc", ("/opt/homebrew/bin/opencc", "/usr/local/bin/opencc", "/usr/bin/opencc"))
    if not cli:
        return text
    cfg = next((p for p in ("/opt/homebrew/share/opencc/s2twp.json", "/usr/local/share/opencc/s2twp.json", "/usr/share/opencc/s2twp.json")
                if Path(p).is_file()), "s2twp.json")
    try:
        r = subprocess.run([cli, "-c", cfg], input=text, capture_output=True, text=True, timeout=15)
        return r.stdout if r.returncode == 0 and r.stdout else text
    except Exception:
        return text


def _norm_align_char(ch: str) -> str:
    c = ch.lower()
    if c == "臺":
        return "台"
    if c == "兩":
        return "二"
    return c


def _is_alignable_char(ch: str) -> bool:
    return ch.isalnum() or bool(_HAN_RE.match(ch))


def _allocate_tokens_over_span(ref_tokens: list[str], t_start: float, t_end: float) -> list[tuple[float, str]]:
    if not ref_tokens:
        return []
    span = max(0.15, float(t_end) - float(t_start))
    weights = [max(1.0, float(len(tok))) for tok in ref_tokens]
    total_w = sum(weights)
    cur, out = float(t_start), []
    for tok, w in zip(ref_tokens, weights):
        out.append((round(cur, 3), tok))
        cur += span * (w / total_w)
    return out


def align_to_reference(asr_words: list[dict], ref_text: str, total_dur: float | None = None) -> list[tuple[float, str]]:
    """Project ASR word/token timestamps onto verbatim tokens(ref_text) so time_at()/mark_times()/caption_cues() match."""
    ref_tokens = [tok for tok in tokens(ref_text) if any(_is_alignable_char(c) for c in tok)]
    if not ref_tokens:
        return []
    if not asr_words:
        dur = total_dur if (total_dur and total_dur > 0) else max(0.5, len(ref_tokens) * 0.25)
        return _allocate_tokens_over_span(ref_tokens, 0.08, max(0.2, dur - 0.12))

    asr_chars, asr_times = [], []
    for w in asr_words:
        t0 = float(w["start"])
        t1 = max(float(w.get("end", t0 + 0.04)), t0 + 0.03)
        chars = [c for c in str(w.get("text", "")) if _is_alignable_char(c)]
        if not chars:
            continue
        step = (t1 - t0) / len(chars)
        for idx, ch in enumerate(chars):
            asr_chars.append(_norm_align_char(ch))
            asr_times.append((t0 + idx * step, t0 + (idx + 1) * step))

    if not asr_chars:
        t0 = float(asr_words[0]["start"])
        t1 = max(float(asr_words[-1].get("end", t0 + 0.2)), t0 + 0.2)
        return _allocate_tokens_over_span(ref_tokens, t0, t1)

    ref_chars, ref_tok_spans = [], []
    for tok in ref_tokens:
        start_idx = len(ref_chars)
        for ch in tok:
            if _is_alignable_char(ch):
                ref_chars.append(_norm_align_char(ch))
        ref_tok_spans.append((start_idx, len(ref_chars)))

    matcher = difflib.SequenceMatcher(None, ref_chars, asr_chars, autojunk=False)
    char_start, char_end = [None] * len(ref_chars), [None] * len(ref_chars)
    for block in matcher.get_matching_blocks():
        for k in range(block.size):
            char_start[block.a + k] = asr_times[block.b + k][0]
            char_end[block.a + k] = asr_times[block.b + k][1]

    span_lo = asr_times[0][0]
    span_hi = max(asr_times[-1][1], total_dur or asr_times[-1][1])
    known = [i for i, v in enumerate(char_start) if v is not None]
    if not known:
        return _allocate_tokens_over_span(ref_tokens, asr_times[0][0], asr_times[-1][1])

    first_k = known[0]
    if first_k > 0:
        hi_t = char_start[first_k]
        lo_t = min(span_lo, max(0.0, hi_t - first_k * 0.16))
        step = max(0.02, (hi_t - lo_t) / first_k) if hi_t > lo_t else 0.04
        for i in range(first_k):
            char_start[i] = max(0.0, lo_t + i * step)
            char_end[i] = max(char_start[i] + 0.02, lo_t + (i + 1) * step)

    for left_k, right_k in zip(known, known[1:]):
        gap = right_k - left_k - 1
        if gap <= 0:
            continue
        lo_t = char_end[left_k]
        hi_t = max(lo_t + 0.02 * gap, char_start[right_k])
        step = (hi_t - lo_t) / gap
        for offset in range(gap):
            idx = left_k + 1 + offset
            char_start[idx] = lo_t + offset * step
            char_end[idx] = lo_t + (offset + 1) * step

    last_k = known[-1]
    rem = len(ref_chars) - 1 - last_k
    if rem > 0:
        lo_t = char_end[last_k]
        hi_t = max(lo_t + 0.04 * rem, min(span_hi, asr_times[-1][1]))
        step = (hi_t - lo_t) / rem
        for offset in range(rem):
            idx = last_k + 1 + offset
            char_start[idx] = lo_t + offset * step
            char_end[idx] = lo_t + (offset + 1) * step

    out = []
    for tok, (c0, c1) in zip(ref_tokens, ref_tok_spans):
        t0 = max(0.0, float(char_start[c0]))
        if total_dur is not None:
            t0 = min(t0, max(0.0, total_dur - 0.03))
        out.append((round(t0, 3), tok))
    return out


def parse_whisper_json(data: dict) -> list[dict]:
    """Extract token-level or segment-level timed words from whisper-cli -ojf JSON output."""
    words = []
    for seg in data.get("transcription", []):
        seg_off = seg.get("offsets") or {}
        seg_t0 = float(seg_off.get("from", 0)) / 1000.0
        seg_t1 = float(seg_off.get("to", seg_off.get("from", 0))) / 1000.0
        token_hits = []
        for tok in seg.get("tokens") or []:
            txt = str(tok.get("text", ""))
            if not txt or (txt.startswith("[_") and txt.endswith("]")):
                continue
            off = tok.get("offsets") or {}
            if "from" in off and "to" in off:
                t0, t1 = float(off["from"]) / 1000.0, float(off["to"]) / 1000.0
            else:
                t0, t1 = seg_t0, seg_t1
            cleaned = txt.strip()
            if cleaned:
                token_hits.append({"text": cleaned, "start": round(t0, 3), "end": round(max(t0 + 0.03, t1), 3)})
        if token_hits:
            words.extend(token_hits)
        else:
            txt = str(seg.get("text", "")).strip()
            if txt:
                seg_toks = [t for t in tokens(txt) if any(_is_alignable_char(c) for c in t)]
                for t0, w in _allocate_tokens_over_span(seg_toks, seg_t0, max(seg_t0 + 0.1, seg_t1)):
                    words.append({"text": w, "start": t0, "end": round(t0 + 0.05, 3)})
    if words and any(_HAN_RE.search(w["text"]) for w in words):
        joined = "\n".join(w["text"] for w in words)
        converted = _opencc_tw(joined).splitlines()
        if len(converted) == len(words):
            for w, c in zip(words, converted):
                w["text"] = c
    return words


def align_words_whisper(wav_path: Path, ref_text: str, whisper_lang: str = "zh", beat: str = "") -> list[tuple[float, str]]:
    dur = duration(wav_path)
    cli, model = find_whisper_cli(), find_whisper_model()
    if not cli or not model:
        missing = "whisper-cli (brew install whisper-cpp)" if not cli else "a local ggml model (set WHISPER_MODEL or place ggml-large-v3-turbo.bin in ~/models/)"
        print(f"{beat}: WARNING {missing} not found; falling back to approximate character-weighted word timings", file=sys.stderr)
        return align_to_reference([], ref_text, total_dur=dur)
    with tempfile.TemporaryDirectory() as tmp:
        w16 = Path(tmp) / "audio16k.wav"
        out_base = Path(tmp) / "out"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(wav_path), "-vn", "-ac", "1", "-ar", "16000",
                        "-c:a", "pcm_s16le", str(w16)], check=True)
        cmd = [cli, "-m", model, "-l", whisper_lang or "auto", "-ojf", "-ml", "1", "-of", str(out_base), str(w16)]
        p = subprocess.run(cmd, capture_output=True, text=True)
        jpath = Path(f"{out_base}.json")
        if p.returncode or not jpath.is_file():
            raise SystemExit(f"{beat}: whisper-cli alignment failed:\n{(p.stderr or p.stdout)[-800:]}")
        data = json.loads(jpath.read_text(encoding="utf-8"))
    raw_words = parse_whisper_json(data)
    return align_to_reference(raw_words, ref_text, total_dur=dur)


def gemini_beat(beat: str, text: str, voice: str, mp3_path: Path, model: str = GEMINI_DEFAULT_MODEL,
                style: str = "", lang: str = "", sub: str | None = None, backend: str = "auto",
                project_root=None) -> list[tuple[float, str]]:
    """Synthesize with Gemini TTS (CLI preferred, HTTPS fallback), convert to 24 kHz MP3, and align words via whisper-cli."""
    voice_id, style_prompt = resolve_gemini_voice(voice, style)
    be = (backend or "auto").strip().lower()
    if be not in ("auto", "cli", "api"):
        raise SystemExit(f"{beat}: unknown gemini backend {backend!r}: use auto, cli or api")
    with tempfile.TemporaryDirectory() as tmp:
        raw_wav = Path(tmp) / "raw.wav"
        used_cli = False
        if be in ("auto", "cli"):
            used_cli = synth_gemini_cli(text, voice_id, model, style_prompt, raw_wav, lang=lang, project_root=project_root)
            if not used_cli and be == "cli":
                raise SystemExit(f"{beat}: Gemini backend is 'cli' but `gemini-api` CLI was not found on PATH or ~/.local/bin/gemini-api")
        if not used_cli:
            synth_gemini_http(text, voice_id, model, style_prompt, raw_wav, project_root=project_root)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(raw_wav), "-vn", "-ac", "1", "-ar", "24000",
                        "-b:a", "128k", "-f", "mp3", str(mp3_path)], check=True)
        whisper_lang = "auto" if sub else (lang.split("-")[0].lower() if lang else "auto")
        return align_words_whisper(raw_wav, text, whisper_lang=whisper_lang, beat=beat)


def split_marks(raw):
    """Return the spoken text, {mark: char position in it} and [(spoken, shown, n)], the captions' respellings:
    each pair's spoken form is its n-th whole-word occurrence in the spoken text, counted from 0."""
    pairs = list(SAY.finditer(raw))
    for m in pairs:
        if MARK.search(m.group(0)):
            raise ValueError(f"{m.group(0)}: put the [[mark]] before the {{{{, not inside it")
    raw_said = SAY.sub(lambda m: m.group(2), raw)
    if "{{" in raw_said or "}}" in raw_said:
        raise ValueError(f"{raw!r}: a {{{{ or }}}} is not a {{{{shown|spoken}}}} pair, so the voice would read it")
    said = MARK.sub("", raw_said)
    shown = []
    for m in pairs:
        at = len(MARK.sub("", SAY.sub(lambda x: x.group(2), raw[:m.start()])))   # where it starts in the spoken text
        shown.append((m.group(2), m.group(1), sum(x.start() < at for x in whole(m.group(2)).finditer(said))))
    raw = raw_said
    marks, clean, pos = {}, [], 0
    # MARK.split alternates text, name, text, name, ...
    for i, part in enumerate(MARK.split(raw)):
        if i % 2:
            if part in marks:
                raise ValueError(f"duplicate mark {part!r} in one beat")
            marks[part] = pos
        else:
            clean.append(part)
            pos += len(part)
    return "".join(clean), marks, shown


def bare(text):
    """The text without vowel marks (Arabic harakat, combining accents) or the Arabic stretch ـ."""
    return "".join(c for c in text if not unicodedata.category(c).startswith("M") and c != "ـ")


def cut_short(clean, last_spoken):
    """The word the text ends with, when the voice's last word is another one (a clip that stops early), else None.
    Words are compared without vowel marks, case or the punctuation around them (quotes, an ellipsis, the Arabic
    comma), and a word the voice says in parts ("twenty-one" ending "one") counts as said. A text that ends with a
    number should end the clip on that number: Edge names a number in its word list as it is written (1914, 50%,
    ١٩١٤), and sometimes as one entry with the numbers before it ("from 1914 to 1918"), so the last number in the
    voice's last entry must be that number ("from 15 to 5" stopping at "15" is cut). One that ends in a word should not end the clip on a number. No verdict for
    Chinese and Japanese, which have no spaces to find a last word by."""
    if re.search(f"[{CJK}]", clean):
        return None
    number = re.search(r"(\d[\d.,٫٬،]*\d|\d)\W*$", clean)
    if number:
        said = re.findall(r"\d[\d.,٫٬،]*\d|\d", last_spoken)
        digits = lambda n: re.sub(r"\D", "", n)
        return None if said and digits(said[-1]) == digits(number.group(1)) else number.group(1)
    word = r"[^\W\d_][\w'-]*"
    ends = [w.strip("'-") for w in re.findall(word, bare(clean[-40:]))]
    if not ends:
        return None
    spoken = [w.strip("'-") for w in re.findall(word, bare(last_spoken))]
    if not spoken:
        return ends[-1] if re.search(r"\d", last_spoken) else None
    end, said = ends[-1].lower(), spoken[-1].lower()
    return None if said == end or end.endswith("-" + said) else ends[-1]


def misread_numbers(clean):
    """[(number, how to write it or None)] for each number written with an Arabic separator, which Edge's Arabic voices
    misread:
    measured 2026-11-23, ar-EG-SalmaNeural says nothing for ١٬٠٠٠ or ١٫٥ (the clip is as long as without them),
    ar-SA-HamedNeural nothing for ١٬٠٠٠, and both read ١،٠٠٠ as two numbers. ١٠٠٠ and ١.٥ are read right. The way to
    write it is None when the separators do not make one number (١،٠٠٠،٥, ١٬٠٠٠٬٥, ١٬٠٠٠،٠٠٠)."""
    out = []
    for n in re.findall(r"\d+(?:[٫٬،]\d+)+", clean):
        if re.fullmatch(r"\d{1,3}([٬،])\d{3}(?:\1\d{3})*(?:٫\d+)?", n):   # thousands, one sign throughout, then a decimal part
            fixed = re.sub("[٬،]", "", n).replace("٫", ".")
        elif re.fullmatch(r"\d{1,3}(?:٬\d{3})+،(?!\d{3}$)\d+", n):   # ٬ groups, then ، before the decimal part
            fixed = n.replace("٬", "").replace("،", ".")
        elif re.fullmatch(r"\d+[٫،]\d+", n):   # a decimal part alone, or two numbers of a list (the warning says "if")
            fixed = re.sub("[٫،]", ".", n)
        else:
            fixed = None
        out.append((n, fixed))
    return out


def time_at(clean, words, estimate=False):
    """Return f(pos): start time of the first spoken word at or after char pos. The voice's word list can stop
    short of the text; with estimate, a position past its last word is timed at the speaking rate so far (seconds
    per character within sentences) plus the voice's mean pause at each sentence end on the way."""
    cursor, located = 0, []
    for t, w in words:
        i = clean.find(w, cursor)
        if i < 0:
            continue
        located.append((i, t))
        cursor = i + len(w)
    ends = lambda a, b: len(SENTENCE_END.findall(clean, a, b))
    pairs = list(zip(located, located[1:]))
    inner = [(i1 - i0, t1 - t0) for (i0, t0), (i1, t1) in pairs if not ends(i0, i1)]
    rate = sum(d for _, d in inner) / max(sum(c for c, _ in inner), 1) if inner else located[-1][1] / max(located[-1][0], 1) if located else 0
    gaps = [t1 - t0 - (i1 - i0) * rate for (i0, t0), (i1, t1) in pairs if ends(i0, i1)]
    pause = max(0, sum(gaps) / len(gaps)) if gaps else .4   # ponytail: a guess when the clip shows no sentence end
    def at(pos):
        t = next((t for i, t in located if i >= pos), None)
        if t is None and estimate and located:
            i, t = located[-1]
            t += (pos - i) * rate + ends(i, pos) * pause
        return None if t is None else round(t, 3)
    return at


def mark_times(clean, marks, words):
    at, out = time_at(clean, words), {}
    for name, pos in marks.items():
        out[name] = at(pos)
        if out[name] is None:
            raise SystemExit(f"mark {name!r} not matched to a spoken word")
    return out


def whole(said):
    # no word edges: Chinese has none, and counting the same text in the same order finds the same occurrence anyway;
    # any run of spaces, since eleven.py's captions close up double spaces
    return re.compile(r"\s+".join(map(re.escape, said.split())))


def respell(cues, shown, beat=""):
    """Show each {{shown|spoken}} pair's written form in the captions, at that pair's own occurrence only, so the same
    words said plainly elsewhere stay as said. A spoken form that no single caption holds whole (split by a sentence
    end) is named, since that caption keeps the spoken form."""
    for spoken, written, n in reversed(shown):   # last first: a swap never moves an earlier pair's count
        seen, hit = 0, False
        for cue in cues:
            def swap(m):
                nonlocal seen, hit
                seen += 1
                if seen - 1 == n:
                    hit = True
                    return written
                return m.group()
            cue[1] = whole(spoken).sub(swap, cue[1])
        if not hit:
            print(f"{beat}: WARNING {{{{{written}|{spoken}}}}} is in no caption whole, so the captions show {spoken!r}",
                  file=sys.stderr)
    return cues


# tts.py and eleven.py split narration with these, so their captions and marks cannot drift apart
SENTENCE_END = re.compile(r"(?<!\.\.)[.?!؟]\s+|[。！？]\s*")   # ؟ is the Arabic question mark; "I... I can't" is one line
CLAUSE_END = re.compile(r"(?<!\.\.)[.?!؟:؛]\s+|[。！？：]\s*")   # eleven.py's cues: a clause after a colon (or the Arabic ؛) too
ABBREV = re.compile(r"(?<![\w.])(?:Mr|Mrs|Ms|Dr|Prof|St|vs|approx|e\.g|i\.e|cf)\.$")
CJK = "　-ヿ㐀-䶿一-鿿豈-﫿＀-￯"   # kana, ideographs, CJK and full-width punctuation
TOKEN = re.compile(rf"[{CJK}]|[^\s{CJK}]+")


def tokens(text):
    """A text's words: the runs between spaces, and each Chinese or Japanese character on its own (those scripts put
    no spaces between words, so a character is the unit a mark can sit before and a transcript can be matched by)."""
    return TOKEN.findall(text)


def sentences(text, colon=False):
    """(start, end) of each sentence in text (with colon, of each clause after a colon too); the space after one goes
    with it. "Mr. Lee" and "e.g. a lot" go on."""
    spans, start = [], 0
    for m in list((CLAUSE_END if colon else SENTENCE_END).finditer(text)) + [None]:
        if m and ABBREV.search(text, 0, m.start() + 1):
            continue
        end = m.end() if m else len(text)
        if text[start:end].strip():
            spans.append((start, end))
        start = end
    return spans


def caption_cues(clean, words):
    """One cue per sentence: [start seconds, sentence]."""
    at = time_at(clean, words, estimate=True)
    return [[at(s) or 0, clean[s:e].strip()] for s, e in sentences(clean)]


def duration(mp3):
    """An audio file's (or URL's) length in seconds, the one ffprobe reading every script uses; a file ffprobe cannot
    read stops the run with its name rather than passing on a length of 0."""
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(mp3)],
        capture_output=True, text=True)
    try:
        return round(float(r.stdout), 3)
    except ValueError:
        raise SystemExit(f"{mp3}: ffprobe read no duration ({r.stderr.strip()[:300] or r.stdout.strip() or 'no output'})") from None


def treat(mp3, af, beat, ar=44100, bitrate="128k"):
    """A speaker's own treatment (its "af" in the narration file's voices), in place, written at ar Hz and bitrate;
    warns when it changes the length, since the marks come from the untreated clip. eleven.py and tts.py share it."""
    tmp, d0 = mp3.with_suffix(".part"), duration(mp3)
    flt = ["-filter_complex", af] if "[" in af else ["-af", af]   # a chain with labels is a filter graph
    r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(mp3), *flt, "-ar", str(ar), "-b:a", bitrate, "-f", "mp3", str(tmp)],
                       capture_output=True, text=True)
    if r.returncode: sys.exit(f"{beat}: its speaker's \"af\" did not run in ffmpeg: {r.stderr.strip().splitlines()[-1] if r.stderr.strip() else 'no output'}")
    tmp.replace(mp3)
    if abs((d1 := duration(mp3)) - d0) > .06:
        print(f"{beat}: WARNING its treatment changed the length {d0:.2f} -> {d1:.2f} s: the marks and captions, aligned on the "
              "untreated clip, drift by that much (pitch with asetrate and give the length back with atempo)", file=sys.stderr)


def js_object(path):
    """The one object a data file such as timings.js or mouths.js assigns (window.TIMINGS = {...};), read as JSON from
    its first { to its last }, so a comment before it does no harm."""
    t = Path(path).read_text(encoding="utf-8")
    return json.loads(t[t.index("{"):t.rindex("}") + 1])


def write_atomic(path, text):
    """Replace output only after its complete contents have been written."""
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}-", delete=False) as f:
        tmp = Path(f.name)
    try:
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def is_foreign_voice(voice: str, src) -> bool:
    """True when a BCP-47 voice's primary language differs from narration.<lang>.json's primary language."""
    head = str(voice or "").split("|", 1)[0].strip()
    if not re.match(r"^[a-z]{2,3}-[A-Za-z0-9-]+", head):
        return False
    return head.split("-")[0].lower() != Path(src).stem.split(".")[-1].split("-")[0].lower()


async def main(src, out_dir):
    spec = json.loads(Path(src).read_text(encoding="utf-8-sig"))
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_path = Path(src).with_suffix(".timings.json")  # build cache, kept out of the site
    cache = json.loads(cache_path.read_text(encoding="utf-8-sig")) if cache_path.exists() else {}
    engine, voices = spec.get("engine", "edge"), spec.get("voices", {})
    if engine not in ("edge", "kokoro", "gemini"):
        raise SystemExit(f"unknown engine {engine!r}: use edge, kokoro or gemini")
    stem_lang = Path(src).stem.split(".")[-1]
    nar_lang = stem_lang if re.fullmatch(r"[a-z]{2,3}(?:-[A-Za-z0-9]+)*", stem_lang) else ""
    result = {}
    public = lambda v: {k: v[k] for k in ("dur", "marks", "cues", "forced") if k in v}
    live = {b: public(v) for b, v in cache.items()
            if {"dur", "marks", "cues"} <= v.keys() and (out_dir / f"{b}.mp3").exists()}
    timings_path = out_dir / "timings.js"
    plain_dir = Path(src).parent / ".tts"   # a treated speaker's untreated clips, kept out of the site
    for beat, raw in spec["beats"].items():
        name = raw.get("speaker") if isinstance(raw, dict) else None
        if name is not None and name not in voices:
            raise SystemExit(f"{beat}: speaker {name!r} is not under the narration file's \"voices\"")
        who = voices[name] if name is not None else spec   # no speaker: the file's own voice
        sub = raw.get("sub") if isinstance(raw, dict) else None   # the line's subtitle, one cue for the whole clip
        beat_forced = bool(raw.get("forced")) if isinstance(raw, dict) else False
        raw = raw["text"] if isinstance(raw, dict) else raw
        voice, rate, pitch = who["voice"], who.get("rate", "+0%"), who.get("pitch", "+0Hz")
        af = who.get("af") if name is not None else None   # the speaker's own treatment, an ffmpeg filter
        if pitch != "+0Hz" and engine != "edge":
            raise SystemExit(f"{beat}: pitch is Edge only")
        mp3 = out_dir / f"{beat}.mp3"
        old = cache.get(beat)
        clean, marks, shown = split_marks(raw)
        for n, fixed in misread_numbers(clean) if engine == "edge" and voice.lower().startswith("ar-") else []:
            how = (f"write {fixed!r}, or {{{{{n}|{fixed}}}}} to keep {n!r} in the captions" if fixed else
                   "write it with no thousands sign and a point before its decimal part (١٠٠٠, ١٠٠٠.٥)")
            print(f"{beat}: WARNING Edge's Arabic voices skip {n!r} or read it as separate numbers (it is written with ٬, ٫ "
                  f"or ،): if it is one number, {how}, and synthesize it again")
        if engine == "gemini":
            g_model = who.get("model", spec.get("model", GEMINI_DEFAULT_MODEL))
            g_style = who.get("style", spec.get("style", ""))
            g_backend = who.get("backend", spec.get("backend", "auto"))
            g_vid, g_prompt = resolve_gemini_voice(voice, g_style)
            key = hashlib.sha1(f"gemini|{g_model}|{g_vid}|{g_prompt}|{nar_lang}|{clean}".encode()).hexdigest()
        else:
            tag = "" if engine == "edge" else f"{engine}|"   # Edge keys stay as they were, so its audio is kept
            key = hashlib.sha1(f"{tag}{voice}|{rate}|{'' if pitch == '+0Hz' else pitch + '|'}{clean}".encode()).hexdigest()
        # Existing caches included [[marks]] in the key; reuse an unchanged old beat once,
        # then save its spoken-text key so future mark edits do not regenerate audio.
        legacy_key = hashlib.sha1(f"{voice}|{rate}|{raw}".encode()).hexdigest()
        reusable = old and old.get("key") in (key, legacy_key if engine == "edge" else key) and "words" in old and mp3.exists() and mp3.stat().st_size > 0
        plain = plain_dir / f"{Path(src).stem}.{beat}.mp3"   # this beat's take before its treatment
        treated = old.get("af") if reusable else None   # the treatment the clip in out_dir already has
        if treated and treated != af and not plain.exists():
            print(f"{beat}: its untreated clip {plain} is gone, so its changed \"af\" needs it voiced again", file=sys.stderr)
            reusable, treated = False, None
        tmp = None
        if reusable:
            words = old["words"]
        if not reusable or treated != af:   # a new take, or a treatment added, changed or taken off
            with tempfile.NamedTemporaryFile(dir=out_dir, prefix=f".{beat}-", suffix=".mp3", delete=False) as f:
                tmp = Path(f.name)
        clip = tmp or mp3
        try:
            if not reusable:
                if engine == "kokoro":
                    words = kokoro_beat(clean, voice, rate, clip)
                elif engine == "gemini":
                    words = gemini_beat(beat, clean, voice, clip, model=g_model, style=g_style, lang=nar_lang,
                                        sub=sub, backend=g_backend, project_root=Path(src).resolve().parent)
                else:
                    words = await edge_beat(beat, clean, voice, rate, clip, out_dir, pitch)
            elif tmp:
                shutil.copyfile(plain if treated else mp3, clip)   # the take as voiced, without its old treatment
            if tmp and af:   # the words came from the untreated take, so the marks hold if the length does
                plain_dir.mkdir(exist_ok=True)
                shutil.copyfile(clip, plain)
                treat(clip, af, beat, ar=24000, bitrate="128k" if engine == "gemini" else "64k")   # Edge, Kokoro and Gemini all give 24 kHz
            entry = {"key": key, "dur": duration(clip), "words": words,
                     "marks": mark_times(clean, marks, words), "cues": [[0, sub]] if sub else respell(caption_cues(clean, words), shown, beat)}
            if af:
                entry["af"] = af
            # a line in another language than the book's (its voice's locale differs): the page shows its subtitle even
            # with captions off, as films do with foreign dialogue
            if sub and (is_foreign_voice(voice, src) or beat_forced):
                entry["forced"] = True
            if tmp:
                tmp.replace(mp3)
                print(f"{beat}: synthesized{' and treated' if af else ''}" if not reusable else
                      f"{beat}: {'treated' if af else 'treatment taken off'}, no new request (level it again if it was levelled)")
            # Edge has returned clips that stop a sentence early: the last spoken word should end the text
            end = cut_short(clean, words[-1][1]) if words else None
            if end:
                print(f"{beat}: WARNING the voice's last word is {words[-1][1]!r} but the text ends {end!r}: the clip "
                      "may be cut short; listen to it, and synthesize it again (change its cached key) if so")
            result[beat] = entry
            cache[beat] = entry
            # A later failed beat must not discard the successful beats' cache.
            write_atomic(cache_path, json.dumps(cache, indent=1))
            # Keep the successful MP3's timings consistent even if a later beat fails.
            live[beat] = public(entry)
            write_atomic(timings_path, "window.TIMINGS = " + json.dumps(live, indent=1) + ";\n")
        finally:
            if tmp:
                tmp.unlink(missing_ok=True)
    write_atomic(cache_path, json.dumps(result, indent=1))
    js = {b: public(v) for b, v in result.items()}
    write_atomic(timings_path, "window.TIMINGS = " + json.dumps(js, indent=1) + ";\n")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(0 if sys.argv[1:] in (["-h"], ["--help"]) else 2)
    asyncio.run(main(*sys.argv[1:3]))
