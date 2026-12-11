<div align="center">

# eSalon

**Real-time conversational AI exhibition host** — a 3D avatar that *sees*, *recognizes*, *remembers*, and *sells*.

Speech-to-speech LLM dialogue · biometric face recognition & durable memory · active-speaker vision · proactive lead generation · a live Persian/RTL executive dashboard.

</div>

---

## ✨ What it does

- **Talks** — full speech→speech turn loop, speaking Persian. By **default** the turn runs on **Gemini 3.1 Flash Live** (Google AI Studio): one real-time, audio-to-audio session natively transcribes the utterance, reasons over the locally-resolved scene/identity context, **speaks** the reply, and returns the structured turn metadata via a tool call — collapsing the separate STT/LLM/TTS calls into a single low-latency round-trip for better speed and native-audio accuracy. _Trade-off:_ the raw utterance audio **is** uploaded to Google. Prefer privacy over latency? Set `llm.use_live=false` (or flip **Offline**) for the legacy path, where speech is transcribed **on-device** (Whisper large-v3-turbo) and the model receives **text only** — **no audio or camera image uploaded**.
- **Recognizes** — deterministic biometric face matching (YOLO face + embeddings) binds returning visitors to a durable identity, greets them by name, and never mints duplicates.
- **Remembers** — per-person dossiers and consolidated conversation transcripts persist across sessions.
- **Sells** — product campaigns, an aggressive profile-filling persona, lead capture with intent scoring, and a popup registration form on the avatar stage.
- **Reports** — a Persian, right-to-left **Executive Command Center** (KPIs, trends, sentiment, lead pipeline, campaign manager, visitor directory) with a data-grounded **CEO copilot**.

## 🗂 Project layout

```
eSalon/
├── Dockerfile                 # lean multi-stage image (CPU torch)
├── docker-compose.yml         # ports + volume mounts (models, data, config, web)
├── requirements.txt
├── pyproject.toml             # package: import `rasa`, console `rasaboom`
├── .env.example               # copy → .env, add API key(s)
│
├── src/rasa/                  # ← the application package
│   ├── __main__.py            # entry point  (python -m rasa)
│   ├── config.py              # central config + path resolution
│   ├── prompts.py             # LLM persona / system prompts
│   ├── core/                  # the engine
│   │   ├── orchestrator.py    #   turn pipeline coordinator
│   │   ├── llm_client.py  tts_client.py  audio_capture.py
│   │   ├── vision_service.py  face_detector.py  face_recognition_engine.py
│   │   ├── recognition_service.py  identity_store.py  archive_store.py
│   │   ├── analytics.py  dashboard_api.py  avatar_bridge.py
│   │   ├── session_manager.py  filler_player.py  config_store.py  key_pool.py
│   │   └── assets/fillers/    #   thinking-sound clips
│
├── web/                       # frontend (served at http://localhost:8000)
│   ├── index.html             #   3D avatar stage + lead-capture popup
│   ├── dashboard.html         #   Persian/RTL executive dashboard
│   ├── assets/                #   logo.png
│   └── models/                #   av.glb (3D avatar mesh)
│
├── models/                    # 🔒 heavy YOLO weights — VOLUME (gitignored)
├── data/identity_store/       # 🔒 manifest, transcripts, face crops — VOLUME
├── scripts/setup_models.py    # fetch model weights
├── tests/                     # pytest suite
└── docs/                      # technical documentation
```

> **Weights** (`models/`) and **runtime data** (`data/`) live *outside* the package and are mounted as Docker volumes — the image stays light and your data persists across rebuilds. Override their locations with `RASA_MODELS_DIR` / `RASA_DATA_DIR` / `RASA_WEB_DIR`.

## 🌐 Ports

| Port  | Service |
|-------|---------|
| `8000` | Dashboard + REST API + avatar page (one origin) — `http://localhost:8000/` (avatar), `http://localhost:8000/dashboard.html` (console) |
| `8765` | Avatar WebSocket bridge (live state / gaze / popups) |

## 🚀 Run locally

```bash
python -m venv .venv && source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install --extra-index-url https://download.pytorch.org/whl/cpu -r requirements.txt
pip install -e .

cp .env.example .env          # then add your GEMINI_API_KEY(s)
python scripts/setup_models.py   # fetch YOLO weights into ./models (if missing)

python -m rasa                # full pipeline (needs a mic + camera)
```

Open **http://localhost:8000/** for the eSalon landing page, **http://localhost:8000/avatar.html** for the original avatar, **http://localhost:8000/yalda** for the sample event page, and **http://localhost:8000/dashboard.html** for the executive console.

The responsive landing files are under `web/esalon/`. The initial `catalog.json` contains clearly labelled sample categories and visual assets, not live venues or available reservations. Supply verified listings before enabling booking or publishing actual events. The sample Yalda page has no ticketing or announced date; both `/yalda` and `/یلدا` serve it. Set `ESALON_HOME=avatar` in the process environment (or Docker `.env`) and restart to make the avatar the root page again. The original avatar and dashboard files are unchanged.

## 🐳 Run with Docker

```bash
cp .env.example .env          # add your API key(s)
docker compose up --build
```

The full audio/vision pipeline needs hardware. On a Linux host, uncomment the
`devices:` / `group_add:` block in `docker-compose.yml` to pass the microphone
(`/dev/snd`) and camera (`/dev/video0`) into the container.

## 🎙 Realtime voice — Gemini 3.1 Flash Live (default)

The conversational turn runs on Google AI Studio's **Live API** (`gemini-3.1-flash-live-preview`): the captured utterance is streamed to one bidirectional audio-to-audio session that transcribes, reasons, **speaks**, and emits the structured turn metadata (identity decision, dossier, lead/`db_actions`, photo intent, avatar state) through a `report_turn` tool call — so everything downstream of the orchestrator is unchanged.

Setup:

```bash
pip install google-genai                     # included in requirements.txt
# Get a key at https://aistudio.google.com/apikey  ("AIza...")
echo "GOOGLE_API_KEY=AIza..." >> .env         # comma-separate or GOOGLE_API_KEY_1.. to rotate
```

- **Tunables** (`src/rasa/config.py` → `LLMConfig`, also live in Control Center → *Voice & Model*): `use_live` (on/off), `live_model`, `live_voice` (e.g. `Charon`, `Kore`, `Puck`), `live_timeout_s`.
- **Keys are separate**: `GOOGLE_API_KEY` drives Live; the legacy `GEMINI_API_KEY` (AvalAI) still powers the dashboard CEO copilot and the idle-roast overlay. The AvalAI keys do **not** work with the Live API, and vice-versa.
- **Privacy**: this path uploads the raw utterance audio to Google. To keep the "audio never leaves the device" guarantee, set `llm.use_live=false` (falls back to the on-device Whisper → AvalAI-text → AvalAI-TTS pipeline) or use **Offline** mode below.
- The camera image is **still never uploaded** — vision, face/voice recognition, and demographics stay fully on-device and are handed to the model as text, exactly as before.

## 🔌 Offline mode (local LLM, no internet)

The avatar can run on a **fully local brain** for an air-gapped / offline demo on
a laptop (tuned for ~8 GB VRAM / 16 GB RAM). Click the **Offline** toggle on the
avatar stage (or set `llm.backend` in the Control Center → *Voice & Model*). In
this mode:

- **Speech → text** is done locally by [faster-whisper](https://github.com/SYSTRAN/faster-whisper).
- **The reply** is generated by a local **Gemma** model served by
  [Ollama](https://ollama.com) (`gemma3:4b`, multimodal — it still sees the camera frame).
- **Output is shown on-screen as text** (TTS is skipped), so no audio is generated.
- Face/voice **recognition is local in both modes**, so identity still works offline.

One-time setup:

```bash
pip install faster-whisper                 # local speech-to-text
#  install Ollama (https://ollama.com), then:
ollama serve                               # start the local model server
ollama pull gemma3:4b                      # ~3.3 GB, multimodal, laptop-friendly

python scripts/setup_offline.py            # (optional) warms both models up front
```

Then run the app as usual and click **Offline** on the avatar page — switching is
live, no restart. Tunables live under `llm.backend` / `llm.local_model` /
`llm.local_base_url` and the `stt` section in `src/rasa/config.py`.

## ⚙️ Configuration

All tunables live in `src/rasa/config.py` (audio, vision/tracking, recognition
thresholds, LLM model/keys, sessions, analytics). API keys are read from the
environment: **`GOOGLE_API_KEY`** for the default Gemini Live backend and
**`GEMINI_API_KEY`** (AvalAI) for the legacy text path + dashboard copilot — each
comma-separated or numbered (`…_1`, `…_2`, …) to rotate across keys.

## 📄 License

MIT — see [LICENSE](LICENSE).
