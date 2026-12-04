#!/usr/bin/env python3
"""
Generate رَسا's latency-cover filler clips.

These are short, neutral "thinking out loud" phrases (e.g. "بذار ببینم...",
"یه لحظه...") that play to bridge the silence between a visitor speaking and
the real LLM+TTS reply. Because they are produced with the *same* TTS endpoint
and voice as the real replies, the transition is seamless.

Run it once (offline, ahead of the exhibition); the clips are baked to disk and
loaded at startup by `core.filler_player.FillerPlayer`.

    # Real voice (recommended) — matches production exactly:
    python core/generate_fillers.py

    # Quick offline test without burning API keys (different voice!):
    python core/generate_fillers.py --engine edge

Configuration for the `openai` engine is read from the SAME environment your
app uses, so the voice matches automatically. Override per run with flags:

    GEMINI_API_KEY / GEMINI_API_KEY_1.. : API key(s)        (or --api-key)
    EDITTO_BASE_URL                      : OpenAI-compatible base URL (--base-url)
    EDITTO_TTS_MODEL                     : TTS model id      (--model)
    EDITTO_TTS_VOICE                     : voice name        (--voice)

Output: 24 kHz mono PCM-16 WAVs named filler_01.wav .. filler_NN.wav in
        core/assets/fillers/ (override with --out-dir).
"""

import os
import sys
import argparse
import logging
from pathlib import Path

import numpy as np
import soundfile as sf

# Make the `core` package importable whether run as a script or via -m.
_THIS = Path(__file__).resolve()
_ROOT = _THIS.parent.parent  # the directory that CONTAINS the `core` package
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("editto.generate_fillers")

TARGET_SR = 24_000

# The filler sentences: content-free, warm lead-ins about turning toward the
# visitor and starting to speak. They presuppose no question, so they fit before
# a greeting, a pleasantry, or a real answer. Each trails off with "..." for a
# leading intonation that flows into the reply. Synthesised with the production
# voice plus the delivery instruction in FILLER_STYLE_INSTRUCTIONS.

"""
FILLER_PHRASES = [
    "خب، بذار ببینم؛ یه لحظه بهم وقت بده تا درست‌وحسابی باهات حرف بزنم...",
    # Well, let me see; give me a moment so I can talk with you properly...
    "آها، اومم؛ یه ثانیه بهم فرصت بده، الان می‌رسم بهت...",
    # Ah, hmm; give me a second, I'll get to you in just a moment...
    "اومم، بذار ببینم چی بگم بهت؛ یه لحظه صبر کن...",
    # Hmm, let me see what to say to you; hold on a moment...
    "خب خب، یه لحظه وایسا، الان حواسم کاملاً پیش توئه...",
    # Okay okay, hold on a moment, my attention is fully on you now...
    "آره، یه لحظه بهم مهلت بده تا قشنگ جوابتو بدم...",
    # Yeah, give me a moment so I can answer you nicely... (جواب = response; fits a greeting too)
    "اوه، بذار یه لحظه؛ همین الان باهات حرف می‌زنم...",
    # Oh, just a moment; I'll talk with you right now...
    "خب پس، بذار یه نفس بکشم؛ یه لحظه‌ی کوچیک، الان برمی‌گردم پیشت...",
    # Well then, let me take a breath; one little moment, I'll be right back with you...
    "هوم، بذار ببینم؛ یه لحظه بهم وقت بده، چیزی نمونده...",
    # Hmm, let me see; give me a moment, it won't be long...
    "آها، اوکی؛ یه ثانیه صبر کن، الان آماده‌ام برات...",
    # Ah, okay; wait a second, I'm just about ready for you...
    "اومم، یه لحظه بذار جمع‌وجور شم، الان کامل باهاتم...",
    # Hmm, let me pull myself together for a moment, I'm fully with you now...
    "خب، یه لحظه‌ی کوچولو بهم وقت بده، الان همه‌ی حواسم پیش توئه...",
    # Well, give me one tiny moment, all my attention is on you now...
    "آره، بذار ببینم؛ یه لحظه صبر کن، الان درست‌وحسابی باهات حرف می‌زنم...",
    # Yeah, let me see; hold on a moment, I'll speak with you properly now...
    "اوه، چه خوب؛ یه لحظه بهم فرصت بده تا برسم بهت...",
    # Oh, lovely; give me a moment to get to you...
    "هوم، بذار یه لحظه؛ نمی‌خوام عجله کنم، الان میام سراغت...",
    # Hmm, just a moment; I don't want to rush, I'll come to you now...
    "خب، اومم؛ یه ثانیه بهم وقت بده، همین الان برمی‌گردم پیشت...",
    # Well, hmm; give me a second, I'm coming right back to you...
    "آها، بذار ببینم؛ یه لحظه‌ای صبر کن، الان حسابی حواسم بهته...",
    # Ah, let me see; hold on a moment, you've got my full attention now...
    "اوممم، یه لحظه بهم مهلت بده، الان قشنگ باهات حرف می‌زنم...",
    # Ummm, give me a moment, I'll have a nice chat with you now...
    "خب، یه لحظه دندون رو جیگر بذار، الان میام پیشت...",
    # Well, just bear with me a moment, I'll be right with you...
    "آره، اوکی؛ یه لحظه بهم وقت بده، چیزی نمونده تا باهات حرف بزنم...",
    # Yeah, okay; give me a moment, it won't be long till I'm talking with you...
    "اوه، بذار یه ثانیه؛ همین حالا حواسم رو میدم بهت...",
    # Oh, just a second; I'm giving you my full attention right now...
    "هوم، بذار ببینم؛ یه لحظه باهام صبور باش، الان آماده می‌شم...",
    # Hmm, let me see; be patient with me a moment, I'm getting ready now...
    "خب خب، یه لحظه؛ بذار درست تمرکز کنم، الان بهت می‌گم...",
    # Okay okay, one moment; let me focus properly, I'll tell you now...
    "آها، اومم؛ یه لحظه بهم وقت بده، نمی‌خوام سرسری جوابتو بدم...",
    # Ah, hmm; give me a moment, I don't want to answer you carelessly...
    "اوممم، بذار یه لحظه؛ الان کامل حواسم پیش حرفاته...",
    # Ummm, just a moment; my attention is fully on what you said now...
    "خب، یه ثانیه بهم فرصت بده، همین الان میام سراغت...",
    # Well, give me a second, I'll come right to you now...
    "آره، بذار ببینم؛ یه لحظه‌ای، الان درست‌ودرمون باهات حرف می‌زنم...",
    # Yeah, let me see; just a moment, I'll talk with you properly now...
    "اوه، اوکی؛ یه لحظه بهم وقت بده، الان حواسم رو جمع می‌کنم...",
    # Oh, okay; give me a moment, I'm gathering my focus now...
    "هوم، یه لحظه صبر کن باهام؛ چیزی نمونده، الان میام پیشت...",
    # Hmm, hold on with me a moment; almost there, I'll be with you...
    "خب، اومم؛ بذار یه نفس بگیرم، یه لحظه و کاملاً باهاتم...",
    # Well, hmm; let me catch my breath, a moment and I'm fully with you...
    "آها، بذار یه لحظه؛ همین الان حواسم رو میدم به تو...",
    # Ah, just a moment; I'm turning my attention to you right now...
    "اوممم، یه لحظه باهام راه بیا، الان قشنگ جوابتو می‌دم...",
    # Ummm, bear with me a moment, I'll answer you nicely now...
    "خب، یه لحظه‌ی کوتاه؛ بذار حواسمو بدم بهت، الان می‌گم...",
    # Well, a brief moment; let me give you my attention, I'll say now...
]
"""


FILLER_PHRASES = [
    "خب، بذار ببینم؛ یه لحظه بهم وقت بده تا درست‌وحسابی باهات حرف بزنم...",
    # Well, let me see; give me a moment so I can talk with you properly...
    "آها، اومم؛ یه ثانیه بهم فرصت بده، الان می‌رسم بهت...",
    # Ah, hmm; give me a second, I'll get to you in just a moment...
    "اومم، بذار ببینم چی بگم بهت؛ یه لحظه صبر کن...",
    # Hmm, let me see what to say to you; hold on a moment...
]

# Audio post-processing (applied to every clip for a consistent, clean result)
def _peak_normalize(pcm: np.ndarray, target_dbfs: float = -1.5, max_gain: float = 8.0) -> np.ndarray:
    """Bring each clip to a consistent peak level without pumping quiet noise."""
    if pcm.size == 0:
        return pcm
    peak = float(np.max(np.abs(pcm.astype(np.float32))))
    if peak < 1.0:
        return pcm
    target_peak = (10.0 ** (target_dbfs / 20.0)) * 32767.0
    gain = min(target_peak / peak, max_gain)
    out = pcm.astype(np.float32) * gain
    return np.clip(out, -32768, 32767).astype(np.int16)


def _apply_edge_fades(pcm: np.ndarray, fade_ms: float = 8.0) -> np.ndarray:
    """Tiny fade-in/out so a standalone clip never clicks at its boundaries."""
    n = int(TARGET_SR * fade_ms / 1000.0)
    if pcm.size < 2 * n or n == 0:
        return pcm
    out = pcm.astype(np.float32)
    out[:n] *= np.linspace(0.0, 1.0, n, dtype=np.float32)
    out[-n:] *= np.linspace(1.0, 0.0, n, dtype=np.float32)
    return out.astype(np.int16)


def _finalize(pcm: np.ndarray) -> np.ndarray:
    return _apply_edge_fades(_peak_normalize(pcm))


# Engine A — production TTS (رَسا's real voice). Reuses the app's TTS client.
class _LLMCfgShim:
    """Minimal stand-in for `config.llm` (the only object the TTS path needs)."""
    def __init__(self, api_keys, base_url, tts_model, tts_voice):
        self.api_keys = api_keys
        self.base_url = base_url
        self.tts_model = tts_model
        self.tts_voice = tts_voice


class _ConfigShim:
    def __init__(self, llm):
        self.llm = llm


def _collect_api_keys(cli_key) -> list[str]:
    if cli_key:
        return [cli_key]
    keys = []
    single = os.environ.get("GEMINI_API_KEY") or os.environ.get("OPENAI_API_KEY")
    if single:
        keys.append(single)
    i = 1
    while True:
        k = os.environ.get(f"GEMINI_API_KEY_{i}")
        if not k:
            break
        keys.append(k)
        i += 1
    return keys


def _build_openai_client(args):
    try:
        from core.key_pool import KeyRegistry, DEFAULT_TTS_TIMEOUT
        from core.tts_client import EdittoTTSClient
    except ImportError as e:
        raise SystemExit(
            f"Could not import the app's TTS client ({e}). Run this from the "
            f"project root with the app's dependencies installed, or use "
            f"`--engine edge` for an offline test."
        )

    api_keys = _collect_api_keys(args.api_key)
    if not api_keys:
        raise SystemExit(
            "No API keys found. Set GEMINI_API_KEY (or GEMINI_API_KEY_1, ...), "
            "pass --api-key, or use --engine edge for an offline test."
        )

    llm_cfg = _LLMCfgShim(
        api_keys=api_keys,
        base_url=args.base_url or os.environ.get("EDITTO_BASE_URL"),
        tts_model=args.model or os.environ.get("EDITTO_TTS_MODEL", "gpt-4o-mini-tts"),
        tts_voice=args.voice or os.environ.get("EDITTO_TTS_VOICE", "coral"),
    )
    if not llm_cfg.base_url:
        raise SystemExit(
            "No base URL. Set EDITTO_BASE_URL or pass --base-url "
            "(the OpenAI-compatible TTS endpoint your app uses)."
        )

    config = _ConfigShim(llm_cfg)
    registry = KeyRegistry(llm_cfg)
    pool = registry.create_pool(scope="tts", max_retries=0, timeout=DEFAULT_TTS_TIMEOUT)
    client = EdittoTTSClient(config, pool=pool)
    logger.info(f"openai engine: model={llm_cfg.tts_model}, voice={llm_cfg.tts_voice}")
    return client, llm_cfg.tts_voice


# Delivery tuned to match the normal speaking voice with a light "gathering my
# thoughts" ease, so a clip blends into whatever reply follows.
FILLER_STYLE_INSTRUCTIONS = (
    "Delivery for this line: relaxed, warm, and natural — the easy, friendly "
    "tone of a charming host taking a brief, unhurried beat to gather her "
    "thoughts before she speaks. Lightly thinking-aloud and gentle; never "
    "tense, rushed, or over-eager, and not strongly emotional in any one "
    "direction. Use the same warm voice she speaks with throughout, with a "
    "soft trailing intonation that leads naturally into what she says next."
)


def _synth_openai(client, voice, text) -> np.ndarray:
    out = client.synthesize(
        text=text, voice=voice,
        avatar_state="speaking", age_group="adult", mood="neutral",
        style_instructions=FILLER_STYLE_INSTRUCTIONS,
    )
    pcm = out.pcm_data
    if out.sample_rate != TARGET_SR:  # safety; TTS already emits 24 kHz
        from core.filler_player import _resample_int16
        pcm = _resample_int16(pcm, out.sample_rate, TARGET_SR)
    return pcm.astype(np.int16)


# Engine B — offline edge-tts (NO API key). For local testing only; this is a
# different voice from production, so regenerate with the openai engine before
# the real exhibition.
def _synth_edge_all(texts, voice) -> list[np.ndarray]:
    try:
        import asyncio
        import edge_tts  # pip install edge-tts
        import imageio_ffmpeg
        import subprocess
    except Exception as e:
        raise SystemExit(f"edge engine needs `edge-tts` and ffmpeg: {e}")

    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()

    def _decode_mp3(mp3: bytes) -> np.ndarray:
        proc = subprocess.run(
            [ffmpeg, "-hide_banner", "-loglevel", "error", "-i", "pipe:0",
             "-f", "s16le", "-acodec", "pcm_s16le", "-ac", "1",
             "-ar", str(TARGET_SR), "pipe:1"],
            input=mp3, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.decode(errors="replace"))
        return np.frombuffer(proc.stdout, dtype="<i2").astype(np.int16)

    async def _one(text: str) -> bytes:
        buf = bytearray()
        async for chunk in edge_tts.Communicate(text, voice).stream():
            if chunk["type"] == "audio":
                buf.extend(chunk["data"])
        return bytes(buf)

    async def _all():
        return [await _one(t) for t in texts]

    logger.info(f"edge engine (offline test voice): {voice}")
    mp3s = asyncio.run(_all())
    return [_decode_mp3(m) for m in mp3s]


# Main
def main():
    default_out = str(_THIS.parent / "assets" / "fillers")

    ap = argparse.ArgumentParser(description="Generate رَسا's filler audio clips.")
    ap.add_argument("--engine", choices=["openai", "edge"], default="openai",
                    help="openai = real production voice (default); edge = offline test voice")
    ap.add_argument("--out-dir", default=default_out, help=f"output directory (default: {default_out})")
    ap.add_argument("--voice", help="voice override (openai: e.g. coral; edge: e.g. fa-IR-DilaraNeural)")
    ap.add_argument("--model", help="TTS model id (openai engine)")
    ap.add_argument("--base-url", help="OpenAI-compatible base URL (openai engine)")
    ap.add_argument("--api-key", help="single API key override (openai engine)")
    ap.add_argument("--dry-run", action="store_true", help="print the phrases and exit")
    args = ap.parse_args()

    if args.dry_run:
        for i, p in enumerate(FILLER_PHRASES, 1):
            print(f"{i:2d}. {p}")
        return

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # Synthesize all clips.
    if args.engine == "openai":
        client, voice = _build_openai_client(args)
        clips = []
        for i, phrase in enumerate(FILLER_PHRASES, 1):
            try:
                clips.append(_synth_openai(client, voice, phrase))
                logger.info(f"[{i}/{len(FILLER_PHRASES)}] synthesized: {phrase}")
            except Exception as e:
                logger.error(f"[{i}/{len(FILLER_PHRASES)}] FAILED ({phrase!r}): {e}")
                clips.append(None)
    else:
        voice = args.voice or "fa-IR-DilaraNeural"
        raw = _synth_edge_all(FILLER_PHRASES, voice)
        clips = list(raw)

    # Post-process and save.
    saved = 0
    for i, (phrase, pcm) in enumerate(zip(FILLER_PHRASES, clips), 1):
        if pcm is None or len(pcm) == 0:
            continue
        pcm = _finalize(np.asarray(pcm, dtype=np.int16))
        path = out_dir / f"filler_{i:02d}.wav"
        sf.write(str(path), pcm, TARGET_SR, subtype="PCM_16")
        dur = len(pcm) / TARGET_SR
        logger.info(f"saved {path.name}  ({dur:.2f}s)  «{phrase}»")
        saved += 1

    if saved == 0:
        raise SystemExit("No clips were saved — check the errors above.")
    logger.info(f"Done: {saved}/{len(FILLER_PHRASES)} clips in {out_dir}")
    if args.engine == "edge":
        logger.warning(
            "These were made with the offline test voice. Regenerate with "
            "`--engine openai` before the exhibition so fillers match رَسا."
        )


if __name__ == "__main__":
    main()
