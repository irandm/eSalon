"""
Camera-based detection and tracking with cascading backend selection.
"""

import asyncio
import base64
import logging
import math
import os
import time
import urllib.request

from pathlib import Path
from typing import Optional, Callable, Awaitable, List, Tuple

import cv2
import numpy as np

logger = logging.getLogger("rasa.face")

_BACKEND_YOLO_FACE = "yolo-face"
_BACKEND_YOLO_PERSON = "yolo-person"
_BACKEND_HAAR = "haar-cascade"


class FaceDetector:
    """
    Detects faces from a webcam and pushes tracking data via callback.
    """

    def __init__(self, config=None):
        self._running = False
        self._cap: Optional[cv2.VideoCapture] = None
        self._cfg = config

        self._camera_ready: bool = False

        self._backend: str = _BACKEND_HAAR
        self._yolo_model = None
        self._haar_cascade = None
 
        self._face_conf: float = 0.4
        self._person_conf: float = 0.4
        self._iou_thresh: float = 0.4
        self._person_class_id: int = 0

        if config is not None:
            self._face_conf = getattr(config, 'face_confidence', self._face_conf)
            self._person_conf = getattr(config, 'person_confidence', self._person_conf)
            self._iou_thresh = getattr(config, 'iou_threshold', self._iou_thresh)

        self.last_faces: List[Tuple[int, int, int, int]] = []
        self.face_count: int = 0
        self.primary_face: Optional[Tuple[float, float, float]] = None
        self.last_seen: float = 0
        self.is_new: bool = False
        self._last_frame: Optional[np.ndarray] = None
        self._last_best_face: Optional[Tuple[int, int, int, int]] = None

        self._smooth_gaze_x: float = 0.0
        self._smooth_gaze_y: float = 0.0
        self._smooth_engagement: float = 0.0
        self._smooth_alpha: float = 0.35

        self._face_mesh = None
        self._last_landmarks: Optional[np.ndarray] = None
        self._smooth_landmarks: Optional[np.ndarray] = None
        self._smooth_landmarks_z: Optional[np.ndarray] = None
        self._landmark_alpha: float = 0.75
        # Run MediaPipe landmark extraction every Nth detection frame.
        self._lm_extract_every: int = 1
        if config is not None:
            self._lm_extract_every = max(
                1, int(getattr(config, "landmark_extract_every", 2))
            )
        self._lm_frame_counter: int = 0
        self._init_face_mesh()

        self._init_detector()

    def _init_face_mesh(self):
        """Initialise facial landmark extraction if available."""
        try:
            import mediapipe as mp
            self._face_mesh = mp.solutions.face_mesh.FaceMesh(
                static_image_mode=False,
                max_num_faces=1,
                refine_landmarks=True,
                min_detection_confidence=0.2,
                min_tracking_confidence=0.2,
            )
            logger.info("✓ MediaPipe Face Mesh loaded (landmark overlay enabled)")
        except ImportError:
            logger.info(
                "mediapipe not installed — biometric overlay will use "
                "bbox-estimated landmarks (pip install mediapipe for full quality)"
            )
        except Exception as e:
            logger.warning(f"MediaPipe Face Mesh init failed: {e}")

    def _extract_landmarks(self, frame: np.ndarray) -> Optional[np.ndarray]:
        """Extract and smooth landmark positions from the current frame."""
        if self._face_mesh is None:
            return self._estimate_landmarks_from_bbox(frame)

        h, w = frame.shape[:2]
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        results = self._face_mesh.process(rgb)

        if not results.multi_face_landmarks:
            self._smooth_landmarks = None
            self._smooth_landmarks_z = None
            self._last_landmarks = None
            return None

        face_lm = results.multi_face_landmarks[0]
        raw = np.array(
            [(lm.x * w, lm.y * h) for lm in face_lm.landmark],
            dtype=np.float32,
        )
        # Relative depth (z) per landmark — more negative is closer to the
        # camera. Used purely to depth-shade the mesh for a 3D look; the
        # renderer falls back to a flat colour whenever it is unavailable.
        raw_z = np.array(
            [lm.z for lm in face_lm.landmark],
            dtype=np.float32,
        )

        self._last_landmarks = raw

        a = self._landmark_alpha
        if self._smooth_landmarks is None or self._smooth_landmarks.shape != raw.shape:
            self._smooth_landmarks = raw.copy()
        else:
            self._smooth_landmarks = self._smooth_landmarks * (1 - a) + raw * a

        if (
            self._smooth_landmarks_z is None
            or self._smooth_landmarks_z.shape != raw_z.shape
        ):
            self._smooth_landmarks_z = raw_z.copy()
        else:
            self._smooth_landmarks_z = self._smooth_landmarks_z * (1 - a) + raw_z * a

        return self._smooth_landmarks

    def _estimate_landmarks_from_bbox(
        self, frame: np.ndarray
    ) -> Optional[np.ndarray]:
        """Synthesise approximate landmark positions from the bounding box."""
        face = self._last_best_face
        if face is None:
            self._last_landmarks = None
            self._smooth_landmarks = None
            self._smooth_landmarks_z = None
            return None

        fx, fy, fw, fh = face
        cx, cy = fx + fw / 2, fy + fh / 2

        pts = np.zeros((478, 2), dtype=np.float32)

        pts[10]  = (cx, fy + fh * 0.02)
        pts[152] = (cx, fy + fh * 0.98)

        pts[6]   = (cx, fy + fh * 0.38)
        pts[1]   = (cx, fy + fh * 0.52)
        pts[168] = (cx, fy + fh * 0.30)
        pts[2]   = (cx, fy + fh * 0.56)

        le_cx = fx + fw * 0.35
        le_cy = fy + fh * 0.36
        le_hw = fw * 0.10
        le_hh = fh * 0.04
        pts[33]  = (le_cx - le_hw, le_cy)
        pts[133] = (le_cx + le_hw, le_cy)
        pts[159] = (le_cx, le_cy - le_hh)
        pts[145] = (le_cx, le_cy + le_hh)
        pts[468] = (le_cx, le_cy)

        re_cx = fx + fw * 0.65
        re_cy = fy + fh * 0.36
        re_hw = fw * 0.10
        re_hh = fh * 0.04
        pts[362] = (re_cx + re_hw, re_cy)
        pts[263] = (re_cx - re_hw, re_cy)
        pts[386] = (re_cx, re_cy - re_hh)
        pts[374] = (re_cx, re_cy + re_hh)
        pts[473] = (re_cx, re_cy)

        pts[70]  = (fx + fw * 0.22, fy + fh * 0.27)
        pts[107] = (fx + fw * 0.44, fy + fh * 0.28)
        pts[300] = (fx + fw * 0.78, fy + fh * 0.27)
        pts[336] = (fx + fw * 0.56, fy + fh * 0.28)

        pts[61]  = (fx + fw * 0.37, fy + fh * 0.68)
        pts[291] = (fx + fw * 0.63, fy + fh * 0.68)
        pts[13]  = (cx, fy + fh * 0.65)
        pts[14]  = (cx, fy + fh * 0.72)

        _oval_indices = [10, 338, 297, 332, 284, 251, 389, 356, 454,
                         323, 361, 288, 397, 365, 379, 378, 400, 377,
                         152, 148, 176, 149, 150, 136, 172, 58, 132,
                         93, 234, 127, 162, 21, 54, 103, 67, 109]
        n_oval = len(_oval_indices)
        for i, idx in enumerate(_oval_indices):
            angle = 2 * math.pi * i / n_oval - math.pi / 2
            ox = cx + (fw * 0.48) * math.cos(angle)
            oy = cy + (fh * 0.50) * math.sin(angle)
            pts[idx] = (ox, oy)

        self._last_landmarks = pts

        if self._smooth_landmarks is None or self._smooth_landmarks.shape != pts.shape:
            self._smooth_landmarks = pts.copy()
        else:
            a = self._landmark_alpha
            mask = np.any(pts != 0, axis=1)
            self._smooth_landmarks[mask] = (
                self._smooth_landmarks[mask] * (1 - a) + pts[mask] * a
            )

        # No real depth information available from a bounding box.
        self._smooth_landmarks_z = None

        return self._smooth_landmarks

    def _init_detector(self):
        """Select and initialise the best available detection backend."""
        self._load_haar()

        if self._try_load_yolo_face():
            return

        if self._try_load_yolo_person():
            return

        self._backend = _BACKEND_HAAR
        logger.info("Using Haar cascade as primary detector (YOLO unavailable)")

    def _load_haar(self):
        """Load the Haar cascade."""
        try:
            self._haar_cascade = cv2.CascadeClassifier(
                cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
            )
            logger.debug("Haar cascade loaded")
        except Exception as e:
            logger.error(f"Haar cascade init failed: {e}")

    def _try_load_yolo_face(self) -> bool:
        """Attempt to load a YOLO face model from a local file."""
        try:
            from ultralytics import YOLO
        except ImportError:
            logger.info("ultralytics not installed — skipping YOLO backends")
            return False

        model_path = None

        if self._cfg:
            cfg_path = getattr(self._cfg, 'yolo_face_model_path', '')
            if cfg_path:
                p = Path(cfg_path)
                if p.exists():
                    model_path = str(p)
                else:
                    logger.warning(
                        f"Configured YOLO face model not found: {cfg_path}"
                    )

        if model_path is None:
            for name in ("yolov8n-face.pt", "yolov8s-face.pt", "yolo-face.pt"):
                local = Path(__file__).resolve().parent.parent / "models" / name
                if local.exists():
                    model_path = str(local)
                    break

        if model_path is None:
            logger.debug(
                "No local YOLO face model found — "
                "place one at models/yolov8n-face.pt or set config path"
            )
            return False

        try:
            logger.info(f"Loading YOLO face model: {model_path}")
            model = YOLO(model_path)
            dummy = np.zeros((64, 64, 3), dtype=np.uint8)
            model.predict(dummy, verbose=False)
            self._yolo_model = model
            self._backend = _BACKEND_YOLO_FACE
            logger.info(f"✓ YOLO face model loaded: {model_path}")
            return True
        except Exception as e:
            logger.warning(f"Failed to load YOLO face model '{model_path}': {e}")
            return False

    _YOLO_DOWNLOAD_URLS = {
        "yolov8n.pt": [
            "https://github.com/ultralytics/assets/releases/download/v8.3.0/yolov8n.pt",
            "https://github.com/ultralytics/assets/releases/download/v8.2.0/yolov8n.pt",
            "https://github.com/ultralytics/assets/releases/download/v8.1.0/yolov8n.pt",
        ],
    }

    def _get_models_dir(self) -> Path:
        """Return the top-level models directory (repo root /models), creating it
        if needed. Overridable via RASA_MODELS_DIR (Docker → /app/models)."""
        env = os.environ.get("RASA_MODELS_DIR")
        models_dir = Path(env) if env else (Path(__file__).resolve().parents[3] / "models")
        models_dir.mkdir(parents=True, exist_ok=True)
        return models_dir

    def _download_model(self, filename: str) -> Optional[Path]:
        """Download a model weights file. Returns the local path on success."""
        urls = self._YOLO_DOWNLOAD_URLS.get(filename)
        if not urls:
            logger.warning(f"No download URLs known for '{filename}'")
            return None

        dest = self._get_models_dir() / filename

        if dest.exists() and dest.stat().st_size > 1_000_000:
            logger.info(f"Model already exists: {dest}")
            return dest

        for url in urls:
            try:
                logger.info(f"Downloading {filename} from {url} ...")

                req = urllib.request.Request(
                    url,
                    headers={"User-Agent": "Rasa/1.0"},
                )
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
                            if pct % 20 == 0:
                                logger.info(
                                    f"  {filename}: {downloaded // (1024*1024)}MB / "
                                    f"{total // (1024*1024)}MB ({pct}%)"
                                )

                if tmp.stat().st_size < 1_000_000:
                    logger.warning(f"Downloaded file too small ({tmp.stat().st_size}B), retrying...")
                    tmp.unlink(missing_ok=True)
                    continue

                tmp.rename(dest)
                logger.info(
                    f"✓ Downloaded {filename}: "
                    f"{dest.stat().st_size // (1024*1024)}MB → {dest}"
                )
                return dest

            except Exception as e:
                logger.warning(f"Download failed from {url}: {e}")
                tmp = dest.with_suffix(".tmp")
                tmp.unlink(missing_ok=True)
                continue

        logger.error(f"All download URLs failed for {filename}")
        return None

    def _try_load_yolo_person(self) -> bool:
        """Load the person detection model, downloading if necessary."""
        try:
            from ultralytics import YOLO
        except ImportError:
            return False

        model_path: Optional[Path] = None

        if self._cfg:
            cfg_path = getattr(self._cfg, 'yolo_person_model_path', '')
            if cfg_path:
                p = Path(cfg_path)
                if p.exists():
                    model_path = p

        if model_path is None:
            local = self._get_models_dir() / "yolov8n.pt"
            if local.exists() and local.stat().st_size > 1_000_000:
                model_path = local

        if model_path is None:
            logger.info(
                "yolov8n.pt not found locally — downloading from GitHub..."
            )
            model_path = self._download_model("yolov8n.pt")

        if model_path is None:
            logger.warning("Could not obtain yolov8n.pt — YOLO person backend unavailable")
            return False

        try:
            logger.info(f"Loading YOLO person model: {model_path}")
            model = YOLO(str(model_path))
            dummy = np.zeros((64, 64, 3), dtype=np.uint8)
            model.predict(dummy, verbose=False)
            self._yolo_model = model
            self._backend = _BACKEND_YOLO_PERSON
            logger.info(f"✓ YOLO person model loaded: {model_path}")
            return True
        except Exception as e:
            logger.warning(f"Failed to load YOLO person model: {e}")
            return False

    def _configure_capture(self, cap: "cv2.VideoCapture") -> None:
        """Apply the standard capture settings used for gaze tracking."""
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        cap.set(cv2.CAP_PROP_FPS, 60)

    def _open_camera(self) -> bool:
        """Open the laptop's built-in camera, which is reserved for gaze.

        The built-in webcam is *always* dedicated to the avatar's gaze
        tracking. On virtually every laptop the integrated camera enumerates
        as device index 0, so we pin to that index by default. The frontend
        is responsible for keeping this device free (it only ever opens
        *external* cameras for the scene background), so we deliberately do
        NOT fall through to higher indices unless index 0 is genuinely
        unavailable — grabbing an external camera here would steal it from
        the background picker.

        The reserved index can be overridden via ``config.gaze_camera_index``
        for unusual setups where the built-in camera is not index 0.
        """
        reserved_idx = 0
        if self._cfg is not None:
            try:
                reserved_idx = int(getattr(self._cfg, "gaze_camera_index", 0))
            except (TypeError, ValueError):
                reserved_idx = 0

        # Primary attempt: the reserved (built-in / laptop) camera.
        cap = cv2.VideoCapture(reserved_idx)
        if cap.isOpened():
            self._configure_capture(cap)
            self._cap = cap
            self._camera_ready = True
            logger.info(
                f"Gaze camera opened: index={reserved_idx} "
                f"(laptop/built-in, reserved for avatar gaze)"
            )
            return True
        cap.release()

        # Fallback: the configured camera could not be opened (e.g. the
        # machine has no built-in camera). Probe other indices so gaze still
        # works, but warn that this may collide with the background picker.
        logger.warning(
            f"Reserved gaze camera index={reserved_idx} unavailable — "
            f"falling back to scanning other indices"
        )
        for idx in range(4):
            if idx == reserved_idx:
                continue
            cap = cv2.VideoCapture(idx)
            if cap.isOpened():
                self._configure_capture(cap)
                self._cap = cap
                self._camera_ready = True
                logger.warning(
                    f"Gaze camera opened on fallback index={idx} — if an "
                    f"external camera is in use as the background, set "
                    f"config.gaze_camera_index to the built-in camera's index"
                )
                return True
            cap.release()

        logger.warning("No camera found")
        return False

    async def start(self, on_faces: Callable[[dict], Awaitable[None]]):
        """Start the detection loop, calling on_faces with tracking data."""
        if not self._open_camera():
            logger.error("Face detection disabled — no camera")
            return

        self._running = True
        loop = asyncio.get_event_loop()
        logger.info(f"Face detection started (~15fps, backend={self._backend})")

        while self._running:
            result = await loop.run_in_executor(None, self._detect_frame)
            if result is not None:
                await on_faces(result)
            await asyncio.sleep(0.033)

    def _detect_frame(self) -> Optional[dict]:
        """Process one frame and return tracking data."""
        if self._cap is None or not self._cap.isOpened():
            return None

        ret, frame = self._cap.read()
        if not ret:
            return None

        self._last_frame = frame

        if self._backend == _BACKEND_YOLO_FACE:
            faces = self._detect_yolo_face(frame)
        elif self._backend == _BACKEND_YOLO_PERSON:
            faces = self._detect_yolo_person(frame)
        else:
            faces = self._detect_haar(frame)

        tracking = self._build_tracking_data(frame, faces)

        # Landmark extraction (MediaPipe FaceMesh) is the most expensive
        # per-frame step and is only consumed by the on-demand overlay
        # snapshots. Run it at a reduced cadence to free CPU for the
        # latency-critical audio/TTS executor work, while keeping
        # _smooth_landmarks continuously fresh enough for overlays.
        self._lm_frame_counter += 1
        if self._lm_frame_counter >= self._lm_extract_every:
            self._lm_frame_counter = 0
            self._extract_landmarks(frame)

        return tracking

    def _detect_yolo_face(self, frame: np.ndarray) -> List[Tuple[int, int, int, int]]:
        """Run the YOLO face model. Returns (x, y, w, h) bounding boxes."""
        results = self._yolo_model.predict(
            frame,
            conf=self._face_conf,
            iou=self._iou_thresh,
            verbose=False,
            half=False,
            imgsz=320,
        )

        faces = []
        for r in results:
            if r.boxes is None:
                continue
            for box in r.boxes:
                x1, y1, x2, y2 = box.xyxy[0].cpu().numpy().astype(int)
                w, h = x2 - x1, y2 - y1
                if w > 15 and h > 15:
                    faces.append((x1, y1, w, h))

        return faces

    def _detect_yolo_person(self, frame: np.ndarray) -> List[Tuple[int, int, int, int]]:
        """Run the person model and estimate face regions. Returns (x, y, w, h) boxes."""
        results = self._yolo_model.predict(
            frame,
            conf=self._person_conf,
            iou=self._iou_thresh,
            classes=[self._person_class_id],
            verbose=False,
            half=False,
            imgsz=320,
        )

        fh, fw = frame.shape[:2]
        faces = []
        for r in results:
            if r.boxes is None:
                continue
            for box in r.boxes:
                x1, y1, x2, y2 = box.xyxy[0].cpu().numpy().astype(int)
                pw, ph = x2 - x1, y2 - y1
                if pw < 20 or ph < 30:
                    continue

                face_h = int(ph * 0.35)
                face_w = int(pw * 0.60)
                face_x = x1 + (pw - face_w) // 2
                face_y = y1

                face_x = max(0, min(face_x, fw - face_w))
                face_y = max(0, min(face_y, fh - face_h))

                if face_w > 15 and face_h > 15:
                    faces.append((face_x, face_y, face_w, face_h))

        return faces

    def _detect_haar(self, frame: np.ndarray) -> List[Tuple[int, int, int, int]]:
        """Run Haar cascade detection. Returns (x, y, w, h) bounding boxes."""
        if self._haar_cascade is None:
            return []

        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        gray = cv2.equalizeHist(gray)

        detections = self._haar_cascade.detectMultiScale(
            gray,
            scaleFactor=1.15,
            minNeighbors=5,
            minSize=(40, 40),
            flags=cv2.CASCADE_SCALE_IMAGE,
        )

        if len(detections) == 0:
            return []
        return [tuple(d) for d in detections]

    def _build_tracking_data(
        self, frame: np.ndarray, faces: List[Tuple[int, int, int, int]]
    ) -> dict:
        """Convert bounding boxes into smoothed normalised tracking data."""
        h, w = frame.shape[:2]
        self.last_faces = faces
        self.face_count = len(faces)

        if len(faces) > 0:
            best = max(faces, key=lambda f: f[2] * f[3])
            fx, fy, fw, fh = best
            self._last_best_face = (fx, fy, fw, fh)

            cx_norm = (fx + fw / 2) / w
            cy_norm = (fy + fh / 2) / h
            w_norm = fw / w

            raw_gaze_x = -(cx_norm - 0.5) * 2
            raw_gaze_y = (cy_norm - 0.5) * 2
            raw_engagement = min(w_norm * 3, 1.0)

            a = self._smooth_alpha
            self._smooth_gaze_x = self._smooth_gaze_x * (1 - a) + raw_gaze_x * a
            self._smooth_gaze_y = self._smooth_gaze_y * (1 - a) + raw_gaze_y * a
            self._smooth_engagement = self._smooth_engagement * (1 - a) + raw_engagement * a

            self.is_new = (time.time() - self.last_seen) > 3.0
            self.last_seen = time.time()
            self.primary_face = (cx_norm, cy_norm, w_norm)

            return {
                "type": "face_update",
                "count": int(len(faces)),
                "gazeX": round(self._smooth_gaze_x, 3),
                "gazeY": round(self._smooth_gaze_y, 3),
                "engagement": round(self._smooth_engagement, 3),
                "is_new": self.is_new,
            }
        else:
            self._last_best_face = None
            self._smooth_gaze_x *= 0.9
            self._smooth_gaze_y *= 0.9
            self._smooth_engagement *= 0.85

            return {
                "type": "face_update",
                "count": 0,
                "gazeX": round(self._smooth_gaze_x, 3),
                "gazeY": round(self._smooth_gaze_y, 3),
                "engagement": round(self._smooth_engagement, 3),
                "is_new": False,
            }

    def capture_snapshot_b64(self) -> Optional[str]:
            """Capture the current frame as a base64 JPEG string."""
            if self._last_frame is None and self._camera_ready and self._running:
                deadline = time.time() + 0.3  # wait up to 300ms for first frame
                while self._last_frame is None and time.time() < deadline:
                    time.sleep(0.033)

            frame = self._last_frame
            if frame is None:
                return None
            try:
                _, buf = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
                return base64.b64encode(buf).decode('utf-8')
            except Exception as e:
                logger.warning(f"Snapshot encode failed: {e}")
                return None

    def capture_snapshot_with_overlay_b64(self) -> Optional[str]:
        """Capture the current frame with the biometric overlay drawn."""
        frame = self._last_frame
        if frame is None:
            return None
        try:
            overlay_frame = frame.copy()
            landmarks = self._smooth_landmarks
            face = self._last_best_face
            if landmarks is not None and face is not None:
                self._draw_biometric_overlay(overlay_frame, face, landmarks)
            _, buf = cv2.imencode('.jpg', overlay_frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
            return base64.b64encode(buf).decode('utf-8')
        except Exception as e:
            logger.warning(f"Overlay snapshot encode failed: {e}")
            return self.capture_snapshot_b64()

    # Face-mesh overlay styling
    # Colours are in BGR order (OpenCV convention). Swap these for a
    # different look — e.g. brand colours, or the classic green
    # (0, 255, 0) / (0, 130, 60) — the renderer itself is colour-agnostic.
    _C_MESH_NEAR = (255, 226, 112)   # bright cyan  — landmarks nearest the camera
    _C_MESH_FAR  = (150,  95,  20)   # deep teal    — landmarks furthest away
    _C_CONTOUR   = (255, 244, 196)   # near-white cyan — eyes / brows / lips / oval
    _C_ACCENT    = (255, 255, 255)   # white — iris markers and key points

    # Tunables (safe to adjust to taste):
    _GLOW_SIGMA        = 5.0   # softness of the glow halo, in pixels
    _GLOW_INTENSITY    = 0.6   # 0–1, brightness of the glow bloom
    _MESH_OPACITY      = 0.5   # 0–1, how visible the faint tessellation web is
    _MESH_DEPTH_SCALE  = 0.7   # brightness multiplier for the depth-shaded mesh
    _CONTOUR_THICKNESS = 1     # feature-contour line thickness, in pixels

    _TESS_EDGES: Optional[List[Tuple[int, int]]] = None
    _CONTOUR_EDGES: Optional[List[Tuple[int, int]]] = None

    @classmethod
    def _get_tessellation_edges(cls) -> List[Tuple[int, int]]:
        """Load and cache MediaPipe tessellation edges."""
        if cls._TESS_EDGES is not None:
            return cls._TESS_EDGES

        try:
            import mediapipe as mp
            tess = mp.solutions.face_mesh.FACEMESH_TESSELATION
            cls._TESS_EDGES = [(a, b) for a, b in tess]
            logger.debug(f"Loaded {len(cls._TESS_EDGES)} tessellation edges")
        except (ImportError, AttributeError):
            cls._TESS_EDGES = []
            logger.debug("MediaPipe tessellation unavailable — using simple wireframe")

        return cls._TESS_EDGES

    @classmethod
    def _get_contour_edges(cls) -> List[Tuple[int, int]]:
        """Load and cache MediaPipe feature-contour edges.

        These trace the face oval, eyes, eyebrows, lips and (when available)
        the irises — the lines that define the face and are drawn brightly on
        top of the dim tessellation web.
        """
        if cls._CONTOUR_EDGES is not None:
            return cls._CONTOUR_EDGES

        try:
            import mediapipe as mp
            fm = mp.solutions.face_mesh
            connection_sets = [
                fm.FACEMESH_FACE_OVAL,
                fm.FACEMESH_LEFT_EYE,
                fm.FACEMESH_RIGHT_EYE,
                fm.FACEMESH_LEFT_EYEBROW,
                fm.FACEMESH_RIGHT_EYEBROW,
                fm.FACEMESH_LIPS,
            ]
            # Iris connections only exist when refine_landmarks=True.
            for iris_name in ("FACEMESH_LEFT_IRIS", "FACEMESH_RIGHT_IRIS"):
                iris = getattr(fm, iris_name, None)
                if iris is not None:
                    connection_sets.append(iris)

            edges: List[Tuple[int, int]] = []
            for cset in connection_sets:
                edges.extend((a, b) for a, b in cset)
            cls._CONTOUR_EDGES = edges
            logger.debug(f"Loaded {len(edges)} contour edges")
        except (ImportError, AttributeError):
            cls._CONTOUR_EDGES = []
            logger.debug("MediaPipe contours unavailable")

        return cls._CONTOUR_EDGES

    _OVAL_IDX = [
        10, 338, 297, 332, 284, 251, 389, 356, 454, 323, 361, 288,
        397, 365, 379, 378, 400, 377, 152, 148, 176, 149, 150, 136,
        172, 58, 132, 93, 234, 127, 162, 21, 54, 103, 67, 109,
    ]

    _SIMPLE_EDGES = [
        (10, 70), (10, 300), (10, 107), (10, 336),
        (70, 107), (300, 336), (107, 336),
        (70, 33), (107, 133), (300, 362), (336, 263),
        (33, 159), (159, 133), (133, 145), (145, 33),
        (33, 468), (133, 468), (159, 468), (145, 468),
        (362, 386), (386, 263), (263, 374), (374, 362),
        (362, 473), (263, 473), (386, 473), (374, 473),
        (133, 6), (263, 6), (468, 6), (473, 6),
        (6, 1), (1, 2),
        (1, 61), (1, 291), (2, 13), (2, 14),
        (61, 13), (13, 291), (61, 14), (14, 291),
        (61, 152), (291, 152), (14, 152),
        (33, 70), (362, 300),
        (61, 33), (291, 362),
        (70, 6), (300, 6),
        (107, 6), (336, 6),
        (133, 1), (263, 1),
        (145, 61), (374, 291),
        (33, 61), (362, 291),
    ]

    def _lm(self, landmarks: np.ndarray, idx: int) -> Tuple[int, int]:
        """Return a landmark as integer (x, y)."""
        return (int(round(landmarks[idx, 0])), int(round(landmarks[idx, 1])))

    def _is_valid_lm(self, landmarks: np.ndarray, idx: int) -> bool:
        """Check whether a landmark has non-zero coordinates."""
        if idx >= len(landmarks):
            return False
        return landmarks[idx, 0] != 0 or landmarks[idx, 1] != 0

    def _depth_colors(self, n: int) -> Optional[np.ndarray]:
        """Map per-landmark depth to a far→near colour ramp.

        Returns an (N, 3) uint8 array of BGR colours, or None when no depth
        information is available (in which case the mesh is drawn flat).
        """
        z = self._smooth_landmarks_z
        if z is None or len(z) < n:
            return None

        zz = z[:n].astype(np.float32)
        lo = float(np.percentile(zz, 5))
        hi = float(np.percentile(zz, 95))
        if hi - lo < 1e-6:
            t = np.full(n, 0.5, dtype=np.float32)
        else:
            # Smaller z is closer to the camera → t toward 1 (nearer colour).
            t = np.clip((hi - zz) / (hi - lo), 0.0, 1.0)

        near = np.array(self._C_MESH_NEAR, dtype=np.float32)
        far = np.array(self._C_MESH_FAR, dtype=np.float32)
        colors = far[None, :] * (1.0 - t[:, None]) + near[None, :] * t[:, None]
        return colors.astype(np.uint8)

    def _composite_glow(
        self,
        frame: np.ndarray,
        layer: np.ndarray,
        sigma: float,
        intensity: float,
    ):
        """Bloom `layer` over `frame`: a soft additive halo plus crisp cores.

        The blurred copy of the drawn lines is added to the frame (clamped),
        giving the glow; the original sharp pixels are then stamped on top so
        the mesh stays crisp and bright at its centre.
        """
        glow = cv2.GaussianBlur(layer, (0, 0), sigmaX=sigma, sigmaY=sigma)
        out = frame.astype(np.float32) + glow.astype(np.float32) * intensity
        np.clip(out, 0, 255, out=out)
        frame[:] = out.astype(np.uint8)

        mask = np.any(layer > 0, axis=2)
        frame[mask] = layer[mask]

    def _draw_tessellation(
        self,
        canvas: np.ndarray,
        landmarks: np.ndarray,
        edges: List[Tuple[int, int]],
    ):
        """Draw the dim, depth-shaded tessellation web onto `canvas`."""
        h, w = canvas.shape[:2]
        n = len(landmarks)
        pts = landmarks.astype(np.int32)

        colors = self._depth_colors(n)
        scale = self._MESH_DEPTH_SCALE
        flat = tuple(int(c * scale) for c in self._C_MESH_FAR)

        for a, b in edges:
            if a >= n or b >= n:
                continue
            x1, y1 = int(pts[a, 0]), int(pts[a, 1])
            x2, y2 = int(pts[b, 0]), int(pts[b, 1])

            if (x1 == 0 and y1 == 0) or (x2 == 0 and y2 == 0):
                continue
            if (x1 < 0 or x1 >= w or y1 < 0 or y1 >= h or
                    x2 < 0 or x2 >= w or y2 < 0 or y2 >= h):
                continue

            if colors is not None:
                ca, cb = colors[a], colors[b]
                col = (
                    int((int(ca[0]) + int(cb[0])) * 0.5 * scale),
                    int((int(ca[1]) + int(cb[1])) * 0.5 * scale),
                    int((int(ca[2]) + int(cb[2])) * 0.5 * scale),
                )
            else:
                col = flat

            cv2.line(canvas, (x1, y1), (x2, y2), col, 1, cv2.LINE_AA)

    def _draw_contours(self, canvas: np.ndarray, landmarks: np.ndarray):
        """Draw the bright feature contours (oval, eyes, brows, lips, irises)."""
        edges = self._get_contour_edges()
        if not edges:
            return

        h, w = canvas.shape[:2]
        n = len(landmarks)
        pts = landmarks.astype(np.int32)
        color = self._C_CONTOUR
        thickness = self._CONTOUR_THICKNESS

        for a, b in edges:
            if a >= n or b >= n:
                continue
            x1, y1 = int(pts[a, 0]), int(pts[a, 1])
            x2, y2 = int(pts[b, 0]), int(pts[b, 1])

            if (x1 == 0 and y1 == 0) or (x2 == 0 and y2 == 0):
                continue
            if (x1 < 0 or x1 >= w or y1 < 0 or y1 >= h or
                    x2 < 0 or x2 >= w or y2 < 0 or y2 >= h):
                continue

            cv2.line(canvas, (x1, y1), (x2, y2), color, thickness, cv2.LINE_AA)

    def _draw_accent_points(self, canvas: np.ndarray, landmarks: np.ndarray):
        """Draw iris markers and a few structural key points onto `canvas`."""
        h, w = canvas.shape[:2]
        n = len(landmarks)

        def _in(p: Tuple[int, int]) -> bool:
            return 0 <= p[0] < w and 0 <= p[1] < h

        # Iris centres (present when refine_landmarks=True): 468 left, 473 right.
        for idx in (468, 473):
            if idx < n and self._is_valid_lm(landmarks, idx):
                p = self._lm(landmarks, idx)
                if _in(p):
                    cv2.circle(canvas, p, 5, self._C_CONTOUR, 1, cv2.LINE_AA)
                    cv2.circle(canvas, p, 2, self._C_ACCENT, -1, cv2.LINE_AA)

        # Structural anchors: brow centre, nose tip, chin, eye and mouth corners.
        for idx in (10, 1, 152, 33, 133, 362, 263, 61, 291):
            if idx < n and self._is_valid_lm(landmarks, idx):
                p = self._lm(landmarks, idx)
                if _in(p):
                    cv2.circle(canvas, p, 2, self._C_ACCENT, -1, cv2.LINE_AA)

    def _draw_biometric_overlay(
        self,
        frame: np.ndarray,
        face: Tuple[int, int, int, int],
        landmarks: np.ndarray,
    ):
        """Render a layered, glowing face mesh over the detected face."""
        n_landmarks = len(landmarks)

        tess_edges = self._get_tessellation_edges()
        use_full_mesh = (
            len(tess_edges) > 0
            and n_landmarks >= 468
            and self._face_mesh is not None
        )

        # Two layers keep the look clean: a faint depth-shaded tessellation web
        # (composited with no glow) and the bright feature contours / key points
        # (composited with a glow bloom). Tying the glow to meaningful structure
        # rather than the whole mesh is what reads as "professional" instead of
        # a flat green net.
        accent_layer = np.zeros_like(frame)

        if use_full_mesh:
            mesh_layer = np.zeros_like(frame)
            self._draw_tessellation(mesh_layer, landmarks, tess_edges)
            self._draw_contours(accent_layer, landmarks)
            self._draw_accent_points(accent_layer, landmarks)

            mesh_mask = np.any(mesh_layer > 0, axis=2)
            if mesh_mask.any():
                op = self._MESH_OPACITY
                blended = (
                    frame[mesh_mask].astype(np.float32) * (1.0 - op)
                    + mesh_layer[mesh_mask].astype(np.float32) * op
                )
                frame[mesh_mask] = blended.astype(np.uint8)
        else:
            # No MediaPipe mesh available: glow the simplified wireframe so the
            # fallback still looks consistent with the full-quality overlay.
            self._draw_simple_wireframe(accent_layer, landmarks)

        self._composite_glow(
            frame, accent_layer, self._GLOW_SIGMA, self._GLOW_INTENSITY
        )

    def _draw_simple_wireframe(self, canvas: np.ndarray, landmarks: np.ndarray):
        """Draw a simplified wireframe (used when MediaPipe FaceMesh is absent)."""
        color = self._C_CONTOUR
        n = len(landmarks)

        for a, b in self._SIMPLE_EDGES:
            if a >= n or b >= n:
                continue
            if not self._is_valid_lm(landmarks, a) or not self._is_valid_lm(landmarks, b):
                continue
            p1 = self._lm(landmarks, a)
            p2 = self._lm(landmarks, b)
            cv2.line(canvas, p1, p2, color, 1, cv2.LINE_AA)

        oval_pts = [
            self._lm(landmarks, idx)
            for idx in self._OVAL_IDX
            if idx < n and self._is_valid_lm(landmarks, idx)
        ]
        if len(oval_pts) > 4:
            cv2.polylines(
                canvas,
                [np.array(oval_pts, dtype=np.int32)],
                True,
                color,
                1,
                cv2.LINE_AA,
            )

        self._draw_accent_points(canvas, landmarks)

    def capture_face_crop_b64(self, margin: float = 0.4, with_overlay: bool = False) -> Optional[str]:
        """Capture a cropped view around the closest detected face."""
        frame = self._last_frame
        face = self._last_best_face
        if frame is None or face is None:
            if with_overlay:
                return self.capture_snapshot_with_overlay_b64()
            return self.capture_snapshot_b64()

        h, w = frame.shape[:2]
        fx, fy, fw, fh = face

        work_frame = frame.copy()
        if with_overlay and self._smooth_landmarks is not None:
            self._draw_biometric_overlay(work_frame, face, self._smooth_landmarks)

        mx = int(fw * margin)
        my = int(fh * margin)
        x1 = max(0, fx - mx)
        y1 = max(0, fy - my)
        x2 = min(w, fx + fw + mx)
        y2 = min(h, fy + fh + my)

        crop = work_frame[y1:y2, x1:x2]
        if crop.size == 0:
            if with_overlay:
                return self.capture_snapshot_with_overlay_b64()
            return self.capture_snapshot_b64()

        try:
            _, buf = cv2.imencode('.jpg', crop, [cv2.IMWRITE_JPEG_QUALITY, 80])
            return base64.b64encode(buf).decode('utf-8')
        except Exception as e:
            logger.warning(f"Face crop encode failed: {e}")
            return None

    @property
    def backend(self) -> str:
        """Return the active detection backend identifier."""
        return self._backend

    def stop(self):
        """Stop detection and release resources."""
        self._running = False
        if self._cap is not None:
            self._cap.release()
            logger.info(f"Camera released (backend was {self._backend})")
        if self._face_mesh is not None:
            self._face_mesh.close()
            self._face_mesh = None
            logger.debug("MediaPipe Face Mesh released")