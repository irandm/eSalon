"""
Vision service — local perception for identity-aware turns.

Owns the camera and emits structured scene state plus candidate frames:
  - drives the avatar's gaze via the same face_update payload the renderer uses;
  - runs a cascading detector (YOLO-face -> YOLO-person -> Haar);
  - assigns stable track IDs (centroid/IoU), so identity binds to a track;
  - keeps a rolling frame buffer for the best still and an utterance-window montage;
  - scores per-track mouth-openness variance as an active-speaker hint;
  - cuts face crops for recognition.

Heavy deps (cv2, numpy, ultralytics, mediapipe) are imported lazily, and the
service degrades gracefully when a backend or the camera is unavailable.
"""

from __future__ import annotations

import asyncio
import base64
import logging
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger("rasa.vision")

_BACKEND_YOLO_FACE = "yolo-face"
_BACKEND_YOLO_PERSON = "yolo-person"
_BACKEND_HAAR = "haar-cascade"


@dataclass
class TrackView:
    track_id: int
    box: Tuple[int, int, int, int]
    size_norm: float
    center_offset: float
    lip_motion: float
    bound_person_id: Optional[str] = None
    frontal: float = 0.0
    position: str = "center"        # left | center | right (camera view)


@dataclass
class SceneState:
    count: int = 0
    people: List[TrackView] = field(default_factory=list)
    nominated_speaker_track: Optional[int] = None
    ts: float = field(default_factory=time.time)

    def to_prompt_text(self) -> str:
        if self.count == 0:
            return "صحنه: کسی جلوی دوربین دیده نمی‌شود."
        POS = {"left": "سمت چپ تصویر", "center": "وسط", "right": "سمت راست تصویر"}
        lines = [f"صحنه: {self.count} نفر در قاب هستند."]
        for p in self.people:
            pos = POS.get(p.position, "وسط")
            near = "نزدیک" if p.size_norm > 0.22 else "دورتر"
            facing = "رو به دوربین" if (p.frontal >= 0.55 or p.center_offset < 0.18) else "رو برگردانده"
            lip = "در حال صحبت" if p.lip_motion > 0.0008 else "ساکت"
            who = " (فرد شناخته‌شده)" if p.bound_person_id else ""
            if self.nominated_speaker_track is not None:
                tag = " ← گوینده‌ی فعال" if p.track_id == self.nominated_speaker_track else " (تماشاگر)"
            else:
                tag = ""
            lines.append(f"- track {p.track_id}: {pos}، {near}، {facing}، {lip}{who}{tag}")
        if self.nominated_speaker_track is not None:
            lines.append(
                f"گوینده‌ی فعال این نوبت track {self.nominated_speaker_track} است؛ "
                "پاسخت را به او بده (بقیه تماشاگرند).")
        return "\n".join(lines)


class _Track:
    __slots__ = ("tid", "box", "cx", "cy", "last_ts", "lip_series",
                 "bound_person_id", "frontal")

    def __init__(self, tid, box, cx, cy, ts):
        self.tid = tid
        self.box = box
        self.cx = cx
        self.cy = cy
        self.last_ts = ts
        self.lip_series: deque = deque(maxlen=64)   # (ts, openness) pairs
        self.bound_person_id: Optional[str] = None
        self.frontal: float = 0.0                   # EMA frontal-ness, 0..1


class VisionService:
    def __init__(self, config):
        # Perception knobs (camera, buffer, montage, tracking) live on the
        # vision section; detector knobs (YOLO paths, confidences, iou) live on
        # the face_detector section. Accept either the full RasaConfig or a
        # bare VisionConfig so both callers work.
        self.cfg = getattr(config, "vision", config)
        self.det = getattr(config, "face_detector", self.cfg)
        self._cap = None
        self._running = False
        self._camera_ready = False

        self._backend = _BACKEND_HAAR
        self._yolo = None
        self._haar = None
        self._face_mesh = None

        self._last_frame = None             # np.ndarray (BGR)
        self._last_faces: List[Tuple[int, int, int, int]] = []
        self.face_count = 0

        # Guards the mutable perception state (_last_frame, _last_faces,
        # face_count, _tracks, _buffer) shared between the background detect
        # loop and the turn-handler reads. Held briefly: writers mutate under it;
        # readers only snapshot under it, then do heavy cv2 work outside.
        self._state_lock = threading.Lock()

        # Stable tracks.
        self._tracks: Dict[int, _Track] = {}
        self._next_tid = 1

        # Rolling buffer of (ts, frame, {tid: box}) for best-frame / montage.
        self._buffer: deque = deque(maxlen=64)
        self._last_buffer_push = 0.0

        # Gaze smoothing (unchanged behaviour for the avatar eyes).
        self._gx = 0.0
        self._gy = 0.0
        self._eng = 0.0
        self._alpha = 0.35

        self._init_detector()
        self._init_face_mesh()

    # model / backend init
    def _init_detector(self):
        if self._try_yolo("yolo_face_model_path", _BACKEND_YOLO_FACE):
            return
        if self._try_yolo("yolo_person_model_path", _BACKEND_YOLO_PERSON):
            return
        self._init_haar()

    def _try_yolo(self, path_attr: str, backend: str) -> bool:
        path = getattr(self.det, path_attr, "")
        if not path or not Path(path).exists():
            return False
        try:
            from ultralytics import YOLO
            self._yolo = YOLO(path)
            self._backend = backend
            logger.info("Vision backend: %s (%s)", backend, path)
            return True
        except Exception as exc:
            logger.warning("YOLO load failed for %s: %s", backend, exc)
            return False

    def _init_haar(self):
        try:
            import cv2
            cascade = (
                Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
            )
            self._haar = cv2.CascadeClassifier(str(cascade))
            self._backend = _BACKEND_HAAR
            logger.info("Vision backend: Haar cascade (fallback)")
        except Exception as exc:
            logger.warning("Haar init failed: %s", exc)

    def _init_face_mesh(self):
        if not getattr(self.cfg, "lip_motion_enabled", True):
            return
        try:
            import mediapipe as mp
            max_faces = int(getattr(self.cfg, "max_faces", 6))
            self._face_mesh = mp.solutions.face_mesh.FaceMesh(
                static_image_mode=False, max_num_faces=max(1, max_faces),
                refine_landmarks=False,
                min_detection_confidence=0.4, min_tracking_confidence=0.4,
            )
            logger.info("MediaPipe FaceMesh loaded (lip-motion active-speaker)")
        except Exception:
            logger.info("mediapipe unavailable — active-speaker uses geometry only")

    # camera
    def _open_camera(self) -> bool:
        import cv2
        idx = int(getattr(self.cfg, "gaze_camera_index", 0))
        cap = cv2.VideoCapture(idx)
        if not cap.isOpened():
            cap.release()
            for alt in range(4):
                if alt == idx:
                    continue
                cap = cv2.VideoCapture(alt)
                if cap.isOpened():
                    break
                cap.release()
            else:
                logger.warning("No camera available — vision disabled")
                return False
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.cfg.frame_width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.cfg.frame_height)
        self._cap = cap
        self._camera_ready = True
        return True

    async def start(self, on_faces: Callable[[Dict], Awaitable[None]]):
        if not self._open_camera():
            return
        self._running = True
        loop = asyncio.get_event_loop()
        period = 1.0 / max(1.0, self.cfg.detect_fps)
        logger.info("Vision loop started (backend=%s)", self._backend)
        while self._running:
            payload = await loop.run_in_executor(None, self._process_frame)
            if payload is not None:
                await on_faces(payload)
            await asyncio.sleep(period)

    def stop(self):
        self._running = False
        if self._cap is not None:
            try:
                self._cap.release()
            except Exception:
                pass

    # per-frame processing
    def _process_frame(self) -> Optional[Dict]:
        if self._cap is None or not self._cap.isOpened():
            return None
        ret, frame = self._cap.read()
        if not ret:
            return None
        faces = self._detect(frame)             # heavy inference — outside lock
        with self._state_lock:
            self._last_frame = frame
            self._last_faces = faces
            self.face_count = len(faces)
            self._update_tracks(frame, faces)
            self._maybe_buffer(frame)
        return self._gaze_payload(frame, faces)

    def _detect(self, frame) -> List[Tuple[int, int, int, int]]:
        try:
            if self._backend == _BACKEND_YOLO_FACE:
                return self._detect_yolo_face(frame)
            if self._backend == _BACKEND_YOLO_PERSON:
                return self._detect_yolo_person(frame)
            return self._detect_haar(frame)
        except Exception as exc:
            logger.debug("Detection error: %s", exc)
            return []

    def _detect_yolo_face(self, frame):
        res = self._yolo.predict(
            frame, conf=getattr(self.det, "face_confidence", 0.4),
            iou=getattr(self.det, "iou_threshold", 0.45),
            verbose=False, imgsz=320,
        )
        out = []
        for r in res:
            if r.boxes is None:
                continue
            for b in r.boxes:
                x1, y1, x2, y2 = b.xyxy[0].cpu().numpy().astype(int)
                w, h = x2 - x1, y2 - y1
                if w > 15 and h > 15:
                    out.append((int(x1), int(y1), int(w), int(h)))
        return out

    def _detect_yolo_person(self, frame):
        res = self._yolo.predict(
            frame, conf=getattr(self.det, "person_confidence", 0.45),
            iou=getattr(self.det, "iou_threshold", 0.45),
            classes=[0], verbose=False, imgsz=320,
        )
        fh, fw = frame.shape[:2]
        out = []
        for r in res:
            if r.boxes is None:
                continue
            for b in r.boxes:
                x1, y1, x2, y2 = b.xyxy[0].cpu().numpy().astype(int)
                pw, ph = x2 - x1, y2 - y1
                if pw < 20 or ph < 30:
                    continue
                fw_ = int(pw * 0.6)
                fh_ = int(ph * 0.35)
                fx = max(0, min(x1 + (pw - fw_) // 2, fw - fw_))
                fy = max(0, min(y1, fh - fh_))
                out.append((fx, fy, fw_, fh_))
        return out

    def _detect_haar(self, frame):
        if self._haar is None:
            return []
        import cv2
        gray = cv2.equalizeHist(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY))
        dets = self._haar.detectMultiScale(gray, 1.15, 5, minSize=(40, 40))
        return [tuple(int(v) for v in d) for d in dets]

    # tracking
    def _update_tracks(self, frame, faces):
        h, w = frame.shape[:2]
        now = time.time()
        match_px = self.cfg.track_match_dist * w

        centroids = [(x + fw / 2, y + fh / 2, (x, y, fw, fh)) for (x, y, fw, fh) in faces]
        used = set()
        # Greedy nearest-centroid association.
        for tid, tr in list(self._tracks.items()):
            best, bd = None, match_px
            for i, (cx, cy, box) in enumerate(centroids):
                if i in used:
                    continue
                d = ((cx - tr.cx) ** 2 + (cy - tr.cy) ** 2) ** 0.5
                if d < bd:
                    best, bd = i, d
            if best is not None:
                cx, cy, box = centroids[best]
                tr.box, tr.cx, tr.cy, tr.last_ts = box, cx, cy, now
                used.add(best)
        for i, (cx, cy, box) in enumerate(centroids):
            if i in used:
                continue
            tid = self._next_tid
            self._next_tid += 1
            self._tracks[tid] = _Track(tid, box, cx, cy, now)

        # Forget stale tracks.
        for tid in [t for t, tr in self._tracks.items()
                    if now - tr.last_ts > self.cfg.track_forget_seconds]:
            self._tracks.pop(tid, None)

        # Per-track mouth-openness sample (active-speaker cue).
        if self._face_mesh is not None and self._tracks:
            self._sample_lip_motion(frame)

    def _sample_lip_motion(self, frame):
        try:
            import cv2
            h, w = frame.shape[:2]
            now = time.time()
            res = self._face_mesh.process(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
            if not res.multi_face_landmarks:
                return
            for lm in res.multi_face_landmarks:
                pts = lm.landmark
                up, lo = pts[13], pts[14]               # inner lips
                top, bot = pts[10], pts[152]            # face top / chin
                face_h = abs((bot.y - top.y) * h) or 1.0
                openness = abs((lo.y - up.y) * h) / face_h
                mcx = (up.x + lo.x) * 0.5 * w
                mcy = (up.y + lo.y) * 0.5 * h
                tr = self._nearest_track(mcx, mcy, w)
                if tr is None:
                    continue
                tr.lip_series.append((now, float(openness)))
                # Frontal-ness: nose-tip symmetry between the face-oval edges.
                nose, left, right = pts[1], pts[234], pts[454]
                dL, dR = abs(nose.x - left.x), abs(right.x - nose.x)
                if max(dL, dR) > 1e-6:
                    sym = min(dL, dR) / max(dL, dR)     # 1.0 = perfectly frontal
                    tr.frontal = tr.frontal * 0.6 + sym * 0.4
        except Exception as exc:
            logger.debug("Lip sample error: %s", exc)

    def _nearest_track(self, cx, cy, w) -> Optional[_Track]:
        best, bd = None, self.cfg.track_match_dist * w
        for tr in self._tracks.values():
            d = ((cx - tr.cx) ** 2 + (cy - tr.cy) ** 2) ** 0.5
            if d < bd:
                best, bd = tr, d
        return best

    @staticmethod
    def _lip_variance(tr: _Track) -> float:
        if len(tr.lip_series) < 3:
            return 0.0
        s = [o for (_ts, o) in tr.lip_series]
        m = sum(s) / len(s)
        return sum((v - m) ** 2 for v in s) / len(s)

    @staticmethod
    def _lip_window_stats(tr: _Track, t0: float, t1: float) -> Tuple[float, float, int]:
        """Lip-motion statistics correlated with the VAD-active window [t0, t1],
        returned as ``(variance, range, n_samples)``.

        - ``variance`` feeds the active-speaker ranking (back-compatible scale).
        - ``range`` is the peak-to-peak mouth-openness swing. It scales LINEARLY
          with how far the mouth opens, so it separates a soft-but-genuine speaker
          (mouth visibly opens/closes) from a still face / recording (only
          landmark jitter) far better than variance, which squares small motions
          toward zero. This is the signal the liveness gate trusts.
        - ``n_samples`` lets callers fail-open when sampling was too sparse to
          trust a "still face" verdict (FaceMesh starves under CPU load).

        Robust to sparse sampling: if too few samples land in the strict window we
        widen it symmetrically by a small pad to recover adjacent samples."""
        def _stats(samples) -> Tuple[float, float, int]:
            n = len(samples)
            if n < 2:
                return 0.0, 0.0, n
            m = sum(samples) / n
            var = sum((v - m) ** 2 for v in samples) / n
            rng = max(samples) - min(samples)
            return var, rng, n

        s = [o for (ts, o) in tr.lip_series if t0 <= ts <= t1]
        if len(s) >= 2:
            return _stats(s)
        # Sparse window — widen symmetrically to recover adjacent samples so a
        # short, soft utterance still yields a lip signal.
        pad = 0.6
        s = [o for (ts, o) in tr.lip_series if (t0 - pad) <= ts <= (t1 + pad)]
        return _stats(s)

    # rolling buffer
    def _maybe_buffer(self, frame):
        now = time.time()
        if now - self._last_buffer_push < 1.0 / max(1.0, self.cfg.buffer_sample_fps):
            return
        self._last_buffer_push = now
        try:
            self._buffer.append((now, frame.copy(),
                                 {t: tr.box for t, tr in self._tracks.items()}))
        except Exception:
            pass
        # Trim by age.
        cutoff = now - self.cfg.buffer_seconds
        while self._buffer and self._buffer[0][0] < cutoff:
            self._buffer.popleft()

    # gaze payload (unchanged renderer contract)
    def _gaze_payload(self, frame, faces) -> Dict:
        h, w = frame.shape[:2]
        # Prefer the locked speaker's track (stable subject → no face-swap jumps);
        # fall back to the largest/nearest face when no focus is set.
        box = None
        tid = getattr(self, "_gaze_focus_tid", None)
        if tid is not None and tid in self._tracks:
            box = self._tracks[tid].box
        elif faces:
            box = max(faces, key=lambda f: f[2] * f[3])
        if box is not None:
            x, y, fw, fh = box
            cxn, cyn, wn = (x + fw / 2) / w, (y + fh / 2) / h, fw / w
            a = self._alpha
            self._gx = self._gx * (1 - a) + (-(cxn - 0.5) * 2) * a
            self._gy = self._gy * (1 - a) + ((cyn - 0.5) * 2) * a
            self._eng = self._eng * (1 - a) + min(wn * 3, 1.0) * a
            new = (time.time() - getattr(self, "_last_seen", 0)) > 3.0
            self._last_seen = time.time()
            return {"type": "face_update", "count": len(faces),
                    "gazeX": round(self._gx, 3), "gazeY": round(self._gy, 3),
                    "engagement": round(self._eng, 3), "is_new": new}
        self._gx *= 0.9
        self._gy *= 0.9
        self._eng *= 0.85
        return {"type": "face_update", "count": 0,
                "gazeX": round(self._gx, 3), "gazeY": round(self._gy, 3),
                "engagement": round(self._eng, 3), "is_new": False}

    # public: scene state & frames for the LLM turn
    def get_scene_state(self) -> SceneState:
        with self._state_lock:
            frame = self._last_frame
            if frame is None or not self._tracks:
                return SceneState(count=self.face_count)
            h, w = frame.shape[:2]
            # Snapshot each track's immutable view fields (incl. lip variance,
            # which lists the lip_series deque) while no writer can mutate them.
            snap = [(tr.tid, tr.box, tr.cx, tr.cy, tr.bound_person_id,
                     self._lip_variance(tr), tr.frontal) for tr in self._tracks.values()]
        people: List[TrackView] = []
        for tid, box, cx, cy, bound, lipv, frontal in snap:
            x, y, fw, fh = box
            cxn = (x + fw / 2) / w
            position = "left" if cxn < 0.38 else "right" if cxn > 0.62 else "center"
            people.append(TrackView(
                track_id=tid, box=box, size_norm=fw / w,
                center_offset=abs(cxn - 0.5), lip_motion=lipv,
                bound_person_id=bound, frontal=frontal, position=position))
        nominee = self._nominate_speaker(people)
        return SceneState(count=len(people), people=people,
                          nominated_speaker_track=nominee)

    @staticmethod
    def _nominate_speaker(people: List[TrackView]) -> Optional[int]:
        if not people:
            return None
        # Prefer lip motion if any track shows it; else geometry.
        moving = [p for p in people if p.lip_motion > 0.0008]
        pool = moving or people
        scored = sorted(
            pool,
            key=lambda p: (p.lip_motion * 1000 + p.size_norm * 2
                           - p.center_offset * 1.5),
            reverse=True,
        )
        return scored[0].track_id

    def bind_track(self, track_id: int, person_id: Optional[str]):
        with self._state_lock:
            tr = self._tracks.get(track_id)
            if tr is not None:
                tr.bound_person_id = person_id

    def track_person(self, track_id: int) -> Optional[str]:
        with self._state_lock:
            tr = self._tracks.get(track_id)
            return tr.bound_person_id if tr else None

    # public: image extraction
    def _encode(self, frame) -> Optional[str]:
        try:
            import cv2
            ok, buf = cv2.imencode(".jpg", frame,
                                   [cv2.IMWRITE_JPEG_QUALITY, self.cfg.jpeg_quality])
            return base64.b64encode(buf).decode("utf-8") if ok else None
        except Exception as exc:
            logger.warning("Encode failed: %s", exc)
            return None

    def _downscale_snapshot(self, frame):
        """Shrink a full frame to fit within the configured snapshot bound
        (preserving aspect ratio) so the bytes sent to the LLM stay small on
        slow networks. Never upscales; returns the frame unchanged on error."""
        try:
            import cv2
            max_w = getattr(self.cfg, "snapshot_max_width", 0) or 0
            max_h = getattr(self.cfg, "snapshot_max_height", 0) or 0
            if max_w <= 0 and max_h <= 0:
                return frame
            h, w = frame.shape[:2]
            scale = min((max_w / w) if max_w else 1.0,
                        (max_h / h) if max_h else 1.0, 1.0)
            if scale >= 1.0:
                return frame
            return cv2.resize(frame, (max(1, int(w * scale)), max(1, int(h * scale))),
                              interpolation=cv2.INTER_AREA)
        except Exception:
            return frame

    def capture_snapshot_b64(self) -> Optional[str]:
        with self._state_lock:
            frame = self._last_frame
        return self._encode(self._downscale_snapshot(frame)) if frame is not None else None

    # Back-compat alias used by older paths.
    def capture_snapshot_with_overlay_b64(self) -> Optional[str]:
        return self.capture_snapshot_b64()

    def capture_best_still_b64(self, centered_crop: bool = False,
                               track_id: Optional[int] = None) -> Optional[str]:
        """Sharpest recent frame (for 'take my picture' / 'what do I look like').

        When ``centered_crop`` is set, crop to the requested ``track_id`` (the
        active speaker) so the saved photo is of the person who asked — NOT the
        largest face in frame, which in a group can be a bystander. Only when no
        track is given do we fall back to the largest face."""
        try:
            import cv2
            import numpy as np
        except Exception:
            return self.capture_snapshot_b64()
        best, best_score = None, -1.0
        with self._state_lock:
            candidates = [(t, f) for (t, f, _b) in self._buffer]
            last = self._last_frame
            last_faces = list(self._last_faces)
            track_box = None
            if track_id is not None:
                tr = self._tracks.get(track_id)
                track_box = tr.box if tr is not None else None
        if last is not None:
            candidates.append((time.time(), last))
        for _ts, f in candidates:
            try:
                g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)
                score = float(cv2.Laplacian(g, cv2.CV_64F).var())
            except Exception:
                continue
            if score > best_score:
                best, best_score = f, score
        if best is None:
            return self.capture_snapshot_b64()
        if centered_crop:
            # Prefer the speaker's track box; fall back to the largest face only
            # when no specific speaker was requested.
            box = track_box if track_box is not None else (
                max(last_faces, key=lambda b: b[2] * b[3]) if last_faces else None)
            if box is not None:
                best = self._crop_to_box(best, box, margin=0.6, cv2=cv2)
        return self._encode(best)

    def set_gaze_focus(self, track_id):
        """Aim the avatar's gaze at a specific track (the locked speaker).
        None → fall back to the largest/nearest face."""
        self._gaze_focus_tid = track_id

    def gaze_target(self, track_id: Optional[int] = None):
        """Normalized, signed face-centre for avatar head/eye tracking.
        Returns (x, y) with (0, 0) = frame centre, +x = face to the right, +y =
        lower in frame, each clamped to [-1, 1]. Uses the given track when present,
        else the largest (nearest) face. None when no face is visible."""
        with self._state_lock:
            frame = self._last_frame
            if frame is None or not self._tracks:
                return None
            h, w = frame.shape[:2]
            tr = self._tracks.get(track_id) if track_id is not None else None
            if tr is None:
                tr = max(self._tracks.values(),
                         key=lambda t: t.box[2] * t.box[3], default=None)
            if tr is None:
                return None
            x, y, bw, bh = tr.box
            cx = (x + bw / 2) / w
            cy = (y + bh / 2) / h
        nx = max(-1.0, min(1.0, (cx - 0.5) * 2.0))
        ny = max(-1.0, min(1.0, (cy - 0.5) * 2.0))
        return nx, ny

    def crop_b64(self, track_id: Optional[int] = None, margin: float = 0.5) -> Optional[str]:
        """Face crop for recognition.

        When an explicit ``track_id`` is given, crop ONLY that track — if its
        track is gone, return ``None`` rather than substituting another face.
        Falling back to "the largest face" here is the multi-speaker
        misattribution bug: it would pin the speaker's words/identity onto a
        bystander. The largest-face convenience fallback applies ONLY to the
        unaddressed ``track_id is None`` call (nearest-face snapshot)."""
        try:
            import cv2
        except Exception:
            return None
        with self._state_lock:
            frame = self._last_frame
            if frame is None:
                return None
            box = None
            if track_id is not None:
                tr = self._tracks.get(track_id)
                if tr is None:
                    return None                  # speaker track gone → no guess
                box = tr.box
            elif self._last_faces:
                box = max(self._last_faces, key=lambda b: b[2] * b[3])
        if box is None:
            return self._encode(frame)
        return self._encode(self._crop_to_box(frame, box, margin, cv2))

    @staticmethod
    def _crop_to_box(frame, box, margin, cv2):
        h, w = frame.shape[:2]
        x, y, bw, bh = box
        mx, my = int(bw * margin), int(bh * margin)
        x0, y0 = max(0, x - mx), max(0, y - my)
        x1, y1 = min(w, x + bw + mx), min(h, y + bh + my)
        crop = frame[y0:y1, x0:x1]
        return crop if crop.size else frame

    def active_speaker_montage_b64(self) -> Optional[str]:
        """Tile N stills spanning the utterance window into one labeled image so
        the model can read lip motion / who-was-speaking from a single input."""
        try:
            import cv2
            import numpy as np
        except Exception:
            return None
        with self._state_lock:
            samples = list(self._buffer)
        if len(samples) < 2:
            return self.capture_snapshot_b64()
        n = max(2, self.cfg.montage_tiles)
        step = max(1, len(samples) // n)
        chosen = samples[::step][:n]
        tile = self.cfg.montage_tile_px
        tiles = []
        for i, (_ts, f, _b) in enumerate(chosen):
            try:
                im = cv2.resize(f, (tile, tile))
            except Exception:
                continue
            cv2.putText(im, str(i + 1), (8, 26), cv2.FONT_HERSHEY_SIMPLEX,
                        0.8, (0, 255, 255), 2, cv2.LINE_AA)
            tiles.append(im)
        if not tiles:
            return self.capture_snapshot_b64()
        cols = min(len(tiles), n)
        canvas = np.zeros((tile, cols * tile, 3), dtype=np.uint8)
        for i, im in enumerate(tiles[:cols]):
            canvas[:, i * tile:(i + 1) * tile] = im
        ok, buf = cv2.imencode(".jpg", canvas,
                               [cv2.IMWRITE_JPEG_QUALITY, self.cfg.jpeg_quality])
        return base64.b64encode(buf).decode("utf-8") if ok else None

    @property
    def backend(self) -> str:
        return self._backend

    @property
    def lip_sensing_available(self) -> bool:
        """True when per-track lip-motion sensing is active (MediaPipe FaceMesh
        loaded). When False, the active-speaker decision is geometry-only, and the
        attribution guard uses a conservative dominance fallback instead of
        requiring lip confirmation."""
        return self._face_mesh is not None

    def active_speaker_during(self, t0: float, t1: float):
        """Active speaker = track whose lips moved most during [t0, t1], AFTER
        filtering bystanders by proximity + frontal gaze. Returns
        (track_id|None, rows) where rows is per-track detail for logging/prompt."""
        cfg = self.cfg
        near_min    = float(getattr(cfg, "speaker_near_min", 0.16))
        center_max  = float(getattr(cfg, "speaker_center_max", 0.34))
        frontal_min = float(getattr(cfg, "speaker_frontal_min", 0.55))
        lip_min     = float(getattr(cfg, "speaker_lip_min", 0.0006))
        with self._state_lock:
            frame = self._last_frame
            if frame is None or not self._tracks:
                return None, []
            w = frame.shape[1]
            any_frontal = any(tr.frontal > 0 for tr in self._tracks.values())
            rows = []
            for tr in self._tracks.values():
                x, y, bw, bh = tr.box
                size_norm = bw / w
                center_off = abs((x + bw / 2) / w - 0.5)
                lip_e, lip_rng, lip_n = self._lip_window_stats(tr, t0, t1)
                # Gate: close enough, roughly centered, and (if we have the cue)
                # facing the camera. any_frontal guards graceful degradation when
                # FaceMesh produced nothing this window.
                eligible = (size_norm >= near_min and center_off <= center_max
                            and (not any_frontal or tr.frontal >= frontal_min))
                rows.append({"track_id": tr.tid, "size_norm": round(size_norm, 3),
                             "center_off": round(center_off, 3),
                             "frontal": round(tr.frontal, 2),
                             "lip_energy": round(lip_e, 6),
                             "lip_range": round(lip_rng, 5),
                             "lip_samples": lip_n,
                             "person_id": tr.bound_person_id, "eligible": eligible})
        speaking = [r for r in rows if r["eligible"] and r["lip_energy"] >= lip_min]
        if not speaking:
            return None, rows          # no clear visible speaker → caller falls back
        speaking.sort(key=lambda r: (r["lip_energy"] * 1000 + r["size_norm"] * 2
                                     - r["center_off"] * 1.5), reverse=True)
        return speaking[0]["track_id"], rows