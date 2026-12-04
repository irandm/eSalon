#!/usr/bin/env python3
"""
Offline-mode setup helper.

Warms everything the avatar's local/offline brain needs so the first offline
turn isn't a cold download:

  1. Pulls the local Gemma model with Ollama (``ollama pull gemma3:4b``).
  2. Pre-downloads + loads the faster-whisper model.

Prerequisites:
  - Ollama installed and running (https://ollama.com).  `ollama serve`
  - `pip install faster-whisper`

Usage:
    python scripts/setup_offline.py
    python scripts/setup_offline.py --model gemma3:4b --whisper small
"""

import argparse
import shutil
import subprocess
import sys


def pull_ollama_model(model: str) -> bool:
    if shutil.which("ollama") is None:
        print("  ✗ 'ollama' not found on PATH. Install it from https://ollama.com,")
        print("    then run:  ollama serve   (and re-run this script).")
        return False
    print(f"  ↓ ollama pull {model}")
    try:
        subprocess.run(["ollama", "pull", model], check=True)
        print(f"  ✓ {model} ready in Ollama.")
        return True
    except subprocess.CalledProcessError as e:
        print(f"  ✗ ollama pull failed: {e}")
        return False


def warm_whisper(size: str) -> bool:
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        print("  ✗ faster-whisper not installed. Run: pip install faster-whisper")
        return False
    try:
        import torch
        device = "cuda" if torch.cuda.is_available() else "cpu"
    except Exception:
        device = "cpu"
    compute = "float16" if device == "cuda" else "int8"
    print(f"  ↓ Loading faster-whisper '{size}' (device={device}, compute={compute}) …")
    try:
        WhisperModel(size, device=device, compute_type=compute)
        print(f"  ✓ faster-whisper '{size}' downloaded + loaded.")
        return True
    except Exception as e:
        print(f"  ✗ Failed to load whisper model: {e}")
        return False


def main() -> None:
    ap = argparse.ArgumentParser(description="Prepare RasaBoom offline mode.")
    ap.add_argument("--model", default="gemma3:4b", help="Ollama model id to pull.")
    ap.add_argument("--whisper", default="small",
                    help="faster-whisper size (tiny/base/small/medium).")
    args = ap.parse_args()

    print("Preparing offline mode …")
    ok_llm = pull_ollama_model(args.model)
    ok_stt = warm_whisper(args.whisper)

    if ok_llm and ok_stt:
        print("\n✓ Offline mode ready. Toggle 'Offline' on the avatar page.")
    else:
        print("\n⚠ Offline setup incomplete — see the messages above.")
        sys.exit(1)


if __name__ == "__main__":
    main()
