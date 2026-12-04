#!/usr/bin/env python3
"""
Model downloader utility.

Usage:
    python setup_models.py
"""

import sys
import urllib.request
from pathlib import Path

MODELS_DIR = Path(__file__).resolve().parent.parent / "models"

MODELS = {
    "yolov8n.pt": {
        "description": "YOLOv8 Nano — person detection (6.2MB)",
        "urls": [
            "https://github.com/ultralytics/assets/releases/download/v8.3.0/yolov8n.pt",
            "https://github.com/ultralytics/assets/releases/download/v8.2.0/yolov8n.pt",
            "https://github.com/ultralytics/assets/releases/download/v8.1.0/yolov8n.pt",
        ],
        "min_size": 5_000_000,
    },
}


def download_model(name: str, info: dict) -> bool:
    dest = MODELS_DIR / name

    if dest.exists() and dest.stat().st_size > info["min_size"]:
        print(f"  ✓ {name} already exists ({dest.stat().st_size // 1024}KB)")
        return True

    for url in info["urls"]:
        try:
            print(f"  ↓ Downloading from: {url}")
            req = urllib.request.Request(url, headers={"User-Agent": "Rasa/1.0"})
            response = urllib.request.urlopen(req, timeout=120)
            total = int(response.headers.get("Content-Length", 0))

            tmp = dest.with_suffix(".tmp")
            downloaded = 0
            with open(tmp, "wb") as f:
                while True:
                    chunk = response.read(256 * 1024)
                    if not chunk:
                        break
                    f.write(chunk)
                    downloaded += len(chunk)
                    if total > 0:
                        pct = downloaded * 100 // total
                        bar = "█" * (pct // 5) + "░" * (20 - pct // 5)
                        print(
                            f"\r    [{bar}] {pct}% "
                            f"({downloaded // 1024}KB / {total // 1024}KB)",
                            end="", flush=True,
                        )
            print()

            if tmp.stat().st_size < info["min_size"]:
                print(f"  ✗ File too small ({tmp.stat().st_size}B), trying next URL...")
                tmp.unlink(missing_ok=True)
                continue

            tmp.rename(dest)
            print(f"  ✓ Saved: {dest} ({dest.stat().st_size // 1024}KB)")
            return True

        except Exception as e:
            print(f"  ✗ Failed: {e}")
            tmp = dest.with_suffix(".tmp")
            tmp.unlink(missing_ok=True)
            continue

    print(f"  ✗ All URLs failed for {name}")
    return False


def main():
    print("=" * 50)
    print("  Model Setup")
    print("=" * 50)
    print()

    MODELS_DIR.mkdir(exist_ok=True)
    print(f"Models directory: {MODELS_DIR}")
    print()

    success = True
    for name, info in MODELS.items():
        print(f"[{info['description']}]")
        if not download_model(name, info):
            success = False
        print()

    if success:
        print("✓ All models ready.")
    else:
        print("✗ Some downloads failed.")
        sys.exit(1)

    print()
    print("Verifying model...")
    try:
        from ultralytics import YOLO
        import numpy as np
        model = YOLO(str(MODELS_DIR / "yolov8n.pt"))
        dummy = np.zeros((64, 64, 3), dtype=np.uint8)
        model.predict(dummy, verbose=False)
        print("✓ Model loads and runs correctly!")
    except ImportError:
        print("⚠ ultralytics not installed — run: pip install ultralytics")
    except Exception as e:
        print(f"✗ Model load failed: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
