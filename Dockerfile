# ─────────────────────────────────────────────────────────────────────────────
#  RasaBoom — production container image
# ─────────────────────────────────────────────────────────────────────────────
#  Multi-stage build. Heavy model weights and persistent data are NOT baked into
#  the image — they are mounted as volumes at runtime (see docker-compose.yml),
#  keeping the image lean and the data durable across rebuilds.
#
#  Build:   docker build -t rasaboom .
#  Run:     docker compose up --build
# ─────────────────────────────────────────────────────────────────────────────

# ── Stage 1: builder ─────────────────────────────────────────────────────────
FROM python:3.10-slim AS builder

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /build

# Toolchain for any packages that need to compile (portaudio headers for
# sounddevice, etc.). Lives only in the builder stage.
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        pkg-config \
        portaudio19-dev \
    && rm -rf /var/lib/apt/lists/*

# Install Python deps into an isolated prefix. The CPU PyTorch index keeps the
# image hundreds of MB lighter than the default CUDA wheels.
COPY requirements.txt .
RUN pip install --prefix=/install \
        --extra-index-url https://download.pytorch.org/whl/cpu \
        -r requirements.txt


# ── Stage 2: runtime ─────────────────────────────────────────────────────────
FROM python:3.10-slim AS runtime

LABEL org.opencontainers.image.title="RasaBoom" \
      org.opencontainers.image.description="Conversational AI exhibition host — avatar, face recognition, TTS, dashboard" \
      org.opencontainers.image.source="https://rasaboom.ir"

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    KMP_DUPLICATE_LIB_OK=TRUE \
    # Volume-backed locations resolved by the app (see src/rasa/config.py)
    RASA_MODELS_DIR=/app/models \
    RASA_DATA_DIR=/app/data \
    RASA_WEB_DIR=/app/web

# Runtime shared libraries: OpenCV + MediaPipe (libGL/glib/X), OpenMP for
# Torch/Ultralytics, PortAudio/ALSA for the microphone, ffmpeg for audio I/O.
RUN apt-get update && apt-get install -y --no-install-recommends \
        libgl1 \
        libglib2.0-0 \
        libsm6 \
        libxext6 \
        libxrender1 \
        libgomp1 \
        libportaudio2 \
        libasound2 \
        ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# Bring in the pre-built Python environment.
COPY --from=builder /install /usr/local

# Non-root runtime user.
RUN useradd --create-home --shell /bin/bash rasa
WORKDIR /app

# Application code + frontend + helper scripts (NOT weights/data — those mount).
COPY --chown=rasa:rasa pyproject.toml requirements.txt README.md ./
COPY --chown=rasa:rasa src/ ./src/
COPY --chown=rasa:rasa web/ ./web/
COPY --chown=rasa:rasa scripts/ ./scripts/

# Mount points for the volume-backed weights & data (created + owned up front).
RUN mkdir -p /app/models /app/data && chown -R rasa:rasa /app

# Install the package itself (deps already present from the builder layer).
RUN pip install --no-cache-dir --no-deps -e .

USER rasa

# 8000 → Dashboard HTTP API + avatar page (one origin) | 8765 → avatar WebSocket
EXPOSE 8000 8765

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://localhost:8000/api/analytics', timeout=4).status==200 else 1)" || exit 1

ENTRYPOINT ["python", "-m", "rasa"]
CMD []
