#!/usr/bin/env python3
"""
Rabo entry point.

    python -m rasa [--log-level DEBUG]

Port 8000 serves the dashboard API and the avatar page; 8765 is the avatar
WebSocket.
"""

import os
import sys
import asyncio
import logging
import argparse
from pathlib import Path

# Skip a corrupt certificate in the Windows store. Python's default loader reads
# every cert into one blob and loads it in a single call, so one truncated cert
# throws [ASN1: NOT_ENOUGH_DATA] and crashes aiohttp at import. Load them one at a
# time and skip the bad one. Must run before anything imports aiohttp.
if sys.platform == "win32":
    import ssl as _ssl

    _orig_load_windows_store_certs = _ssl.SSLContext._load_windows_store_certs

    def _safe_load_windows_store_certs(self, storename, purpose):
        try:
            return _orig_load_windows_store_certs(self, storename, purpose)
        except _ssl.SSLError:
            certs = bytearray()
            try:
                for cert, encoding, trust in _ssl.enum_certificates(storename):
                    if encoding == "x509_asn" and (trust is True or purpose.oid in trust):
                        try:
                            self.load_verify_locations(cadata=bytes(cert))
                            certs.extend(cert)
                        except _ssl.SSLError:
                            pass
            except PermissionError:
                pass
            return certs

    _ssl.SSLContext._load_windows_store_certs = _safe_load_windows_store_certs

os.environ["KMP_DUPLICATE_LIB_OK"] = "TRUE"

import warnings
warnings.filterwarnings("ignore", category=UserWarning, module="google.protobuf")

from dotenv import load_dotenv

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
# Frontend assets live under web/; overridable via RASA_WEB_DIR (Docker → /app/web).
WEB_DIR = Path(os.environ.get("RASA_WEB_DIR") or (PROJECT_ROOT / "web"))


def setup_logging(level: str = "INFO") -> None:
    """Configure structured logging."""
    logging.basicConfig(
        level=getattr(logging, level.upper()),
        format="%(asctime)s │ %(name)-22s │ %(levelname)-5s │ %(message)s",
        datefmt="%H:%M:%S",
    )
    logging.getLogger("websockets").setLevel(logging.WARNING)
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    logging.getLogger("aiohttp.access").setLevel(logging.WARNING)


def check_environment() -> None:
    """Verify required environment variables and dependencies."""
    from rasa.config import CONFIG

    avalai_keys = len(CONFIG.llm.api_keys)
    google_keys = len(CONFIG.llm.google_api_keys)
    use_live = bool(getattr(CONFIG.llm, "use_live", False)) \
        and str(getattr(CONFIG.llm, "backend", "api")).lower() != "local"

    # Need at least one usable brain: a Google key (Live) or AvalAI keys (legacy).
    if not avalai_keys and not google_keys:
        print("╔════════════════════════════════════════════════════════════╗")
        print("║  ERROR: No API keys found                                   ║")
        print("║    Gemini Live (default):  GOOGLE_API_KEY='AIza...'         ║")
        print("║    Legacy AvalAI backend:  GEMINI_API_KEY='key1,key2'       ║")
        print("║  Set one in your .env (see .env.example).                   ║")
        print("╚════════════════════════════════════════════════════════════╝")
        sys.exit(1)

    if use_live and not google_keys:
        print("⚠️  llm.use_live is on but GOOGLE_API_KEY is not set — the Gemini Live")
        print("    backend can't start; falling back to the legacy AvalAI path.")
        print("    Get a key at https://aistudio.google.com/apikey")
    else:
        print(f"🔑 Keys loaded — Google(Live): {google_keys}, AvalAI(legacy): {avalai_keys}")
        if use_live:
            print(f"🎙  Gemini Live backend: {CONFIG.llm.live_model} (voice: {CONFIG.llm.live_voice})")

    missing = []
    for pkg in ("openai", "numpy", "sounddevice", "aiohttp"):
        try:
            __import__(pkg)
        except ImportError:
            missing.append(pkg)
    # google-genai is only needed for the Live backend.
    if use_live and google_keys:
        try:
            __import__("google.genai")
        except ImportError:
            missing.append("google-genai")
    if missing:
        print(f"Missing packages: {', '.join(missing)}")
        print(f"Run: pip install {' '.join(missing)}")
        sys.exit(1)


async def run_rasa() -> None:
    """Start the core pipeline, avatar WebSocket (8765), and dashboard API (8000)."""
    from rasa.config import CONFIG
    from rasa.core.orchestrator import RasaOrchestrator
    from rasa.core.dashboard_api import DashboardAPI
    from rasa.core.sms_client import RasaSMSClient

    # Serve the avatar page from the same origin as /api/* so relative fetches resolve.
    index_file = WEB_DIR / "index.html"

    orchestrator = RasaOrchestrator(CONFIG)

    # Share the orchestrator's own ArchiveStore so reads here and writes in the turn
    # loop hit one in-memory index. Security knobs are env-driven:
    #   RASA_ADMIN_PASSWORD, RASA_DASHBOARD_HOST, RASA_DASHBOARD_REQUIRE_AUTH,
    #   RASA_DASHBOARD_ALLOWED_ORIGINS
    require_auth = os.environ.get("RASA_DASHBOARD_REQUIRE_AUTH", "1").strip().lower() \
        not in ("0", "false", "no", "off")
    allowed_origins = [o.strip() for o in
                       os.environ.get("RASA_DASHBOARD_ALLOWED_ORIGINS", "").split(",")
                       if o.strip()]
    api = DashboardAPI(
        identity_store=orchestrator.identity,
        archive_store=orchestrator.archive,
        embed_image=(lambda b64: orchestrator.recognition.engine.embed(b64)),
        llm_client=orchestrator.llm_client,
        sms_client=RasaSMSClient(CONFIG),
        admin_password=os.environ.get("RASA_ADMIN_PASSWORD", "rasaboom-admin"),
        host=os.environ.get("RASA_DASHBOARD_HOST", "0.0.0.0"),
        port=CONFIG.dashboard.streamlit_port,
        static_file=str(index_file) if index_file.exists() else None,
        static_dir=str(WEB_DIR) if WEB_DIR.is_dir() else None,
        require_auth=require_auth,
        allowed_origins=allowed_origins,
    )
    await api.start()

    print(f"🖥  Dashboard + API : http://localhost:{CONFIG.dashboard.streamlit_port}/")
    print(f"📊 Executive console: http://localhost:{CONFIG.dashboard.streamlit_port}/dashboard.html")
    print(f"🔌 Avatar WebSocket : ws://localhost:{CONFIG.avatar.websocket_port}")

    try:
        await orchestrator.start()
    except KeyboardInterrupt:
        print("\n🛑 Shutting down...")
    finally:
        await orchestrator.stop()
        await api.stop()


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="rasa",
        description="Rabo — Interactive AI Exhibition Host",
    )
    parser.add_argument(
        "--log-level", default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging verbosity",
    )
    args = parser.parse_args()

    setup_logging(args.log_level)
    check_environment()
    asyncio.run(run_rasa())


if __name__ == "__main__":
    main()
