#!/usr/bin/env python3
"""
Generate the pre-baked voice clips. Supersedes the standalone generate_fillers.
Bakes two kinds:

  - scene cues: short, self-contained prompts for the multi-speaker moments the
    turn pipeline detects (one_at_a_time, come_closer, reengage, await_invite,
    finishing_up), where the host speaks up or holds rather than answering;
  - latency-cover fillers: warm, trailing-off lead-ins that bridge the silence
    while the real reply is prepared, flowing into the next line.

Produced with the same TTS endpoint and voice as real replies. Run once, offline.
Cues bake to assets/scene_cues/<category>/cue_NN.wav; fillers to
assets/fillers/filler_NN.wav.

    python -m rasa.core.generate_scene_cues
    python -m rasa.core.generate_scene_cues --engine edge      # offline test voice
    python -m rasa.core.generate_scene_cues --only one_at_a_time
    python -m rasa.core.generate_scene_cues --dry-run

The openai engine reads config (keys / base URL / model / voice) from the same
environment the app uses. Override with --voice / --model / --base-url / --api-key.
"""

import sys
import argparse
import logging
from pathlib import Path

import numpy as np
import soundfile as sf

# Make the `rasa` package importable when run as a loose script.
_THIS = Path(__file__).resolve()
_SRC = _THIS.parents[2]              # …/src  (src/rasa/core/this.py → src)
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("rasa.generate_scene_cues")

TARGET_SR = 24_000

# Clip lines, grouped by category. Every category except `filler` is a complete
# utterance that replaces a turn; `filler` lines are trailing-off lead-ins that
# flow into the real reply. The players pick one at random, never repeating
# back-to-back.
FILLER_CATEGORY = "filler"

CUES: dict[str, list[str]] = {
    # 2+ people address the kiosk simultaneously — ask them to take turns.
  
    # Latency-cover lead-ins — warm, content-free, trailing off into the reply.
    # A portion of the lines from the legacy generate_fillers, kept here so this
    # is the single generator. These bake to assets/fillers/ (not scene_cues/).
    FILLER_CATEGORY: [
        "خب... بذار ببینم؛ یه لحظه بهم وقت بده...",
        # Well, let me see; give me a moment so I can talk with you properly...
        " یه ثانیه بهم فرصت بده...",
        # Ah, hmm; give me a second, I'll get to you in just a moment...
        "بذار ببینم چی بگم بهت؛ یه لحظه صبر کن...",
        # Hmm, let me see what to say to you; hold on a moment...
        "یه لحظه وایسا، الان حواسم کاملاً پیش توئه...",
        # Okay okay, hold on a moment, my attention is fully on you now...
        "یه لحظه بهم مهلت بده تا قشنگ جوابتو بدم...",
        # Yeah, give me a moment so I can answer you nicely...
        "بذار یه لحظه؛ همین الان باهات حرف می‌زنم...",
        # Oh, just a moment; I'll talk with you right now...
        "بذار ببینم؛ یه لحظه بهم وقت بده، چیزی نمونده...",
        # Hmm, let me see; give me a moment, it won't be long...
        "اوکی؛ یه ثانیه صبر کن، الان آماده‌ام...",
        # Ah, okay; wait a second, I'm just about ready for you...
    ],
}

# Per-category delivery style handed to the TTS model (overrides the canned
# avatar_state tone; persona / Persian-only / age lines still apply).
CUE_STYLE: dict[str, str] = {
    "one_at_a_time": (
        "Delivery: bright, playful, and good-humoured — gently wrangling an "
        "eager little crowd. Warm and amused, never scolding or impatient."
    ),
    "come_closer": (
        "Delivery: warm, soft, and inviting — kindly coaxing someone to step "
        "closer. Gentle and encouraging, never demanding."
    ),
    "reengage": (
        "Delivery: pleasantly surprised and affectionate — delighted the person "
        "is back. Light, warm, and welcoming."
    ),
    "await_invite": (
        "Delivery: soft, low-key, and unobtrusive — a friendly aside letting "
        "people know she's available, gently spoken so it never intrudes on "
        "their own conversation. Relaxed and warm, never attention-grabbing."
    ),
    "finishing_up": (
        "Delivery: polite, calm, and reassuring — courteously asking someone to "
        "wait their turn without any brush-off. Warm and respectful."
    ),
    FILLER_CATEGORY: (
        "Delivery: relaxed, warm, and natural — the easy, friendly tone of a "
        "charming host taking a brief, unhurried beat to gather her thoughts "
        "before she speaks. Lightly thinking-aloud and gentle; never tense, "
        "rushed, or over-eager, and not strongly emotional in any one direction. "
        "Use the same warm voice she speaks with throughout, with a soft trailing "
        "intonation that leads naturally into what she says next."
    ),
}


# Audio post-processing (identical treatment to the fillers, for a consistent
# level and clean edges across every baked clip).
def _peak_normalize(pcm: np.ndarray, target_dbfs: float = -1.5, max_gain: float = 8.0) -> np.ndarray:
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
    n = int(TARGET_SR * fade_ms / 1000.0)
    if pcm.size < 2 * n or n == 0:
        return pcm
    out = pcm.astype(np.float32)
    out[:n] *= np.linspace(0.0, 1.0, n, dtype=np.float32)
    out[-n:] *= np.linspace(1.0, 0.0, n, dtype=np.float32)
    return out.astype(np.int16)


def _finalize(pcm: np.ndarray) -> np.ndarray:
    return _apply_edge_fades(_peak_normalize(pcm))


# Engine A: production TTS, reusing the app's TTS client.
def _build_openai_client(args):
    try:
        from rasa.config import RasaConfig
        from rasa.core.key_pool import KeyRegistry, DEFAULT_TTS_TIMEOUT
        from rasa.core.tts_client import RasaTTSClient
    except ImportError as e:
        raise SystemExit(
            f"Could not import the app's TTS client ({e}). Run from the project "
            f"root with the app's dependencies installed, or use `--engine edge`."
        )

    # Load the repo-root .env so keys/base URL/model/voice are picked up when run
    # standalone. Must run before RasaConfig() reads the environment.
    try:
        from dotenv import load_dotenv
        load_dotenv(_SRC.parent / ".env")      # repo-root .env (…/RasaBoom/.env)
        load_dotenv()                           # also a .env in CWD / nearest parent
    except Exception as e:
        logger.debug("dotenv not loaded (%s); relying on the process environment", e)

    config = RasaConfig()
    if args.voice:
        config.llm.tts_voice = args.voice
    if args.model:
        config.llm.tts_model = args.model
    if args.base_url:
        config.llm.base_url = args.base_url
    if args.api_key:
        config.llm.api_keys = [args.api_key]
    if not config.llm.api_keys:
        raise SystemExit(
            "No API keys found. Set GEMINI_API_KEY (or GEMINI_API_KEY_1, ...), "
            "pass --api-key, or use --engine edge for an offline test."
        )

    registry = KeyRegistry(config.llm)
    pool = registry.create_pool(scope="tts", max_retries=0, timeout=DEFAULT_TTS_TIMEOUT)
    client = RasaTTSClient(config, pool=pool)
    logger.info("openai engine: model=%s, voice=%s", config.llm.tts_model, config.llm.tts_voice)
    return client, config.llm.tts_voice


def _synth_openai(client, voice, text, style) -> np.ndarray:
    out = client.synthesize(
        text=text, voice=voice,
        avatar_state="speaking", age_group="adult", mood="neutral",
        style_instructions=style,
    )
    pcm = out.pcm_data
    if out.sample_rate != TARGET_SR:       # safety; TTS already emits 24 kHz
        from rasa.core.filler_player import _resample_int16
        pcm = _resample_int16(pcm, out.sample_rate, TARGET_SR)
    return pcm.astype(np.int16)


# Engine B: offline edge-tts (no API key). A different voice from production, for
# local testing only.
def _synth_edge(texts, voice) -> list[np.ndarray]:
    try:
        import asyncio
        import edge_tts                    # pip install edge-tts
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

    logger.info("edge engine (offline test voice): %s", voice)
    return [_decode_mp3(m) for m in asyncio.run(_all())]


# Main
def main():
    # The cue lines are Persian; a legacy Windows console (cp1252) raises
    # UnicodeEncodeError when we print/log them. Force UTF-8 so a real run
    # (which logs each synthesized line) never crashes mid-generation.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass

    default_out = str(_THIS.parent / "assets" / "scene_cues")
    default_fillers = str(_THIS.parent / "assets" / "fillers")

    ap = argparse.ArgumentParser(
        description="Generate رَسا's voice clips — complex-scenario cues AND latency fillers.")
    ap.add_argument("--engine", choices=["openai", "edge"], default="openai",
                    help="openai = real production voice (default); edge = offline test voice")
    ap.add_argument("--out-dir", default=default_out,
                    help=f"scene-cue output directory (default: {default_out})")
    ap.add_argument("--fillers-out-dir", default=default_fillers,
                    help=f"filler output directory (default: {default_fillers})")
    ap.add_argument("--only", choices=sorted(CUES.keys()),
                    help="generate just one category, e.g. 'filler' (default: all)")
    ap.add_argument("--voice", help="voice override (openai: e.g. fable; edge: e.g. fa-IR-DilaraNeural)")
    ap.add_argument("--model", help="TTS model id (openai engine)")
    ap.add_argument("--base-url", help="OpenAI-compatible base URL (openai engine)")
    ap.add_argument("--api-key", help="single API key override (openai engine)")
    ap.add_argument("--dry-run", action="store_true", help="print the lines and exit")
    args = ap.parse_args()

    categories = [args.only] if args.only else list(CUES.keys())

    if args.dry_run:
        for cat in categories:
            print(f"\n[{cat}]")
            for i, p in enumerate(CUES[cat], 1):
                print(f"  {i:2d}. {p}")
        return

    out_root = Path(args.out_dir)
    fillers_root = Path(args.fillers_out_dir)

    def _target(cat: str):
        """(directory, filename_prefix) for a category. Fillers bake flat into
        the fillers dir (filler_NN.wav, read by FillerPlayer); scene cues go
        under scene_cues/<cat>/cue_NN.wav (read by SceneCuePlayer)."""
        if cat == FILLER_CATEGORY:
            return fillers_root, "filler"
        return out_root / cat, "cue"

    # Build the synth engine once.
    if args.engine == "openai":
        client, voice = _build_openai_client(args)

        def synth(text, style):
            return _synth_openai(client, voice, text, style)
        edge_clips = None
    else:
        voice = args.voice or "fa-IR-DilaraNeural"
        # edge engine ignores per-line style; pre-synthesize per category below.
        synth = None
        edge_clips = {}

    total_saved = 0
    for cat in categories:
        phrases = CUES[cat]
        style = CUE_STYLE.get(cat, "")
        cat_dir, prefix = _target(cat)
        cat_dir.mkdir(parents=True, exist_ok=True)

        # Synthesize this category's clips.
        if args.engine == "openai":
            clips = []
            for i, phrase in enumerate(phrases, 1):
                try:
                    clips.append(synth(phrase, style))
                    logger.info("[%s %d/%d] synthesized: %s", cat, i, len(phrases), phrase)
                except Exception as e:
                    logger.error("[%s %d/%d] FAILED (%r): %s", cat, i, len(phrases), phrase, e)
                    clips.append(None)
        else:
            clips = _synth_edge(phrases, voice)

        # Post-process and save.
        for i, (phrase, pcm) in enumerate(zip(phrases, clips), 1):
            if pcm is None or len(pcm) == 0:
                continue
            pcm = _finalize(np.asarray(pcm, dtype=np.int16))
            path = cat_dir / f"{prefix}_{i:02d}.wav"
            sf.write(str(path), pcm, TARGET_SR, subtype="PCM_16")
            logger.info("saved %s/%s  (%.2fs)  «%s»",
                        cat, path.name, len(pcm) / TARGET_SR, phrase)
            total_saved += 1

    if total_saved == 0:
        raise SystemExit("No clips were saved — check the errors above.")
    roots = {str(_target(c)[0]) for c in categories}
    logger.info("Done: %d clip(s) across %d categ(ies) in %s",
                total_saved, len(categories), ", ".join(sorted(roots)))
    if args.engine == "edge":
        logger.warning("These used the offline test voice. Regenerate with "
                       "`--engine openai` before the exhibition so cues match رَسا.")


if __name__ == "__main__":
    main()
