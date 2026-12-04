"""
Face-recognition engine — image → fixed-length face embedding.

Produces a repeatable embedding vector for a face, which IdentityStore then
matches deterministically. Pluggable: picks the best installed backend, in order:

  1. insightface     — ArcFace, 512-d, cosine. Highest accuracy; needs a one-time
                       model download (buffalo_l).
  2. face_recognition — dlib ResNet, 128-d, euclidean. Ships inside the pip
                       package (no download); good for cooperative, lit subjects.
  3. hash (fallback) — a deterministic down-sampled-pixel vector. Not real face
                       recognition; it exists only so the store and tests run with
                       zero heavy deps, and logs a loud warning.

Each backend returns an L2-normalised float32 numpy vector (cosine) or the raw
vector (euclidean) and declares its metric + thresholds for the store's matcher.
embed() accepts a base64 JPEG or a BGR numpy frame.
"""

from __future__ import annotations

import base64
import logging
from dataclasses import dataclass
from typing import List, Optional, Union

logger = logging.getLogger("rasa.face_engine")

ImageLike = Union[str, "object"]   # base64 JPEG str OR BGR numpy ndarray


@dataclass
class EngineProfile:
    backend: str
    metric: str            # "cosine" | "euclidean"
    dim: int
    threshold: float       # accept threshold in the metric's native units
    margin: float          # ambiguity margin (top must beat runner-up by this)
    production_grade: bool


def _age_band(age: float) -> str:
    """Map an estimated age (years) to the dossier's coarse band vocabulary."""
    age = float(age)
    if age < 13:
        return "child"
    if age < 20:
        return "teen"
    if age < 35:
        return "young_adult"
    if age < 60:
        return "adult"
    return "senior"


class _BaseBackend:
    profile: EngineProfile

    def embed_bgr(self, frame) -> Optional["object"]:
        raise NotImplementedError

    def embed_attrs_bgr(self, frame):
        """Return ``(embedding_vec, attrs)``. Default: embed only, no attributes.
        Backends that also yield demographics (insightface) override this so the
        soft age/gender profile is recovered ON-DEVICE instead of from a frame
        uploaded to the LLM."""
        return self.embed_bgr(frame), {}


#  InsightFace (ArcFace) — best accuracy
class _InsightFaceBackend(_BaseBackend):
    def __init__(self, det_size: int = 640):
        import numpy as np  # noqa
        from insightface.app import FaceAnalysis
        self._np = np
        self._app = FaceAnalysis(name="buffalo_l")
        self._app.prepare(ctx_id=0, det_size=(det_size, det_size))
        self.profile = EngineProfile("insightface", "cosine", 512, 0.35, 0.05, True)

    def embed_bgr(self, frame):
        faces = self._app.get(frame)
        if not faces:
            return None
        return self._vec(self._largest(faces))

    def embed_attrs_bgr(self, frame):
        """buffalo_l already runs its genderage head in ``get()``, so age/sex come
        for free here — we just stop discarding them."""
        faces = self._app.get(frame)
        if not faces:
            return None, {}
        f = self._largest(faces)
        return self._vec(f), self._attrs(f)

    @staticmethod
    def _largest(faces):
        return max(faces, key=lambda x: (x.bbox[2] - x.bbox[0]) * (x.bbox[3] - x.bbox[1]))

    def _vec(self, f):
        emb = f.normed_embedding if getattr(f, "normed_embedding", None) is not None else f.embedding
        v = self._np.asarray(emb, dtype="float32")
        n = float(self._np.linalg.norm(v)) or 1.0
        return v / n

    @staticmethod
    def _attrs(f) -> dict:
        attrs: dict = {}
        age = getattr(f, "age", None)
        if age is not None:
            attrs["estimated_age_group"] = _age_band(age)
        sex = getattr(f, "sex", None)            # 'M' / 'F' on modern insightface
        if sex is None:
            g = getattr(f, "gender", None)       # legacy: 1 = male, 0 = female
            if g is not None:
                sex = "M" if int(g) == 1 else "F"
        if sex:
            attrs["estimated_gender"] = "male" if str(sex).upper().startswith("M") else "female"
        return attrs


#  face_recognition (dlib ResNet) — recommended default, no model download
class _DlibBackend(_BaseBackend):
    def __init__(self, upsample: int = 1, model: str = "small"):
        import numpy as np  # noqa
        import face_recognition  # noqa
        self._np = np
        self._fr = face_recognition
        self._upsample = upsample
        self._model = model  # 'small' (5 pts, fast) or 'large'
        # dlib's canonical same-person euclidean cut-off is ~0.6.
        self.profile = EngineProfile("face_recognition", "euclidean", 128, 0.6, 0.05, True)

    def embed_bgr(self, frame):
        np = self._np
        # face_recognition/dlib needs a C-contiguous 8-bit RGB array. A reversed
        # view (frame[:, :, ::-1]) has a negative stride and dlib rejects it with
        # "Unsupported image type" — so make an explicit contiguous copy.
        rgb = np.ascontiguousarray(frame[:, :, ::-1], dtype=np.uint8)
        h, w = rgb.shape[:2]

        # 1) Normal detection. Works when there is facial *context* around the
        #    face (e.g. a full camera frame).
        boxes = self._fr.face_locations(
            rgb, number_of_times_to_upsample=self._upsample, model="hog")

        # 2) The vision service hands us a TIGHT face crop (from YOLO), and HOG
        #    often can't (re)detect a face that fills the frame with no margin.
        #    Pad with replicated edge pixels and retry so the detector has room.
        if not boxes:
            pad = max(20, int(0.35 * max(h, w)))
            padded = np.ascontiguousarray(
                np.pad(rgb, ((pad, pad), (pad, pad), (0, 0)), mode="edge"))
            b2 = self._fr.face_locations(
                padded, number_of_times_to_upsample=self._upsample, model="hog")
            if b2:
                rgb, boxes = padded, b2

        # 3) Still nothing: the input is ALREADY a face crop, so encode the whole
        #    image directly by handing dlib an explicit full-image box. The shape
        #    predictor still aligns on the landmarks inside it. This is what makes
        #    enrollment work on tight crops (the cause of "0 records after
        #    installing the real backend").
        if not boxes:
            boxes = [(0, rgb.shape[1], rgb.shape[0], 0)]  # (top, right, bottom, left)

        # Largest box.
        boxes.sort(key=lambda b: (b[2] - b[0]) * (b[1] - b[3]), reverse=True)
        encs = self._fr.face_encodings(
            rgb, known_face_locations=boxes[:1], model=self._model)
        if not encs:
            return None
        return self._np.asarray(encs[0], dtype="float32")


#  Hash fallback — deterministic, dependency-free, DEV/TEST ONLY
class _HashBackend(_BaseBackend):
    """Down-samples the (face) image to a small grayscale grid and flattens it
    to a normalised vector. Same image ⇒ identical vector (good for testing the
    store), different images ⇒ different vector. It does NOT generalise across
    pose/lighting, so it is unsuitable for real recognition."""

    def __init__(self, grid: int = 16):
        import numpy as np  # noqa
        self._np = np
        self._grid = grid
        dim = grid * grid
        # High cosine threshold: only near-identical crops should match.
        self.profile = EngineProfile("hash", "cosine", dim, 0.92, 0.02, False)
        logger.warning(
            "Face engine running on the HASH fallback — this is NOT real face "
            "recognition. Install 'face_recognition' (recommended) or "
            "'insightface' for production use."
        )

    def embed_bgr(self, frame):
        np = self._np
        try:
            import cv2
            g = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            g = cv2.resize(g, (self._grid, self._grid), interpolation=cv2.INTER_AREA)
        except Exception:
            arr = np.asarray(frame)
            if arr.ndim == 3:
                arr = arr.mean(axis=2)
            # crude resize via slicing
            h, w = arr.shape[:2]
            ys = (np.linspace(0, h - 1, self._grid)).astype(int)
            xs = (np.linspace(0, w - 1, self._grid)).astype(int)
            g = arr[np.ix_(ys, xs)]
        v = g.astype("float32").flatten()
        v = v - v.mean()
        n = float(np.linalg.norm(v)) or 1.0
        return v / n


#  Public engine
class FaceRecognitionEngine:
    """Chooses and wraps the best available backend. Thread-safe for embedding
    (the underlying models are used read-only per call)."""

    def __init__(self, prefer: str = "auto", det_size: int = 640):
        self._np = None
        self._backend: Optional[_BaseBackend] = None
        self._warned_embed_error = False
        self._build(prefer, det_size)

    def _build(self, prefer: str, det_size: int):
        import numpy as np
        self._np = np
        order = []
        if prefer and prefer != "auto":
            order = [prefer]
        else:
            order = ["insightface", "face_recognition", "hash"]
        for name in order:
            try:
                if name == "insightface":
                    self._backend = _InsightFaceBackend(det_size=det_size)
                elif name == "face_recognition":
                    self._backend = _DlibBackend()
                elif name == "hash":
                    self._backend = _HashBackend()
                else:
                    continue
                logger.info("Face engine backend: %s (metric=%s dim=%d thr=%.3f)",
                            self.profile.backend, self.profile.metric,
                            self.profile.dim, self.profile.threshold)
                return
            except Exception as exc:
                logger.info("Face backend '%s' unavailable: %s", name, exc)
        # Last resort.
        self._backend = _HashBackend()

    @property
    def profile(self) -> EngineProfile:
        return self._backend.profile

    @property
    def production_grade(self) -> bool:
        return self._backend.profile.production_grade

    # decoding
    def _to_bgr(self, image: ImageLike):
        np = self._np
        if image is None:
            return None
        # Already a numpy BGR frame?
        if hasattr(image, "shape"):
            return image
        if isinstance(image, str):
            try:
                import cv2
                raw = np.frombuffer(base64.b64decode(image), dtype=np.uint8)
                return cv2.imdecode(raw, cv2.IMREAD_COLOR)
            except Exception as exc:
                logger.debug("b64 decode failed: %s", exc)
                return None
        return None

    def embed(self, image: ImageLike) -> Optional[List[float]]:
        """Return the face embedding for the largest face in ``image`` as a
        plain ``list[float]`` (JSON-friendly for the store), or ``None`` if no
        face was found / no backend could run."""
        frame = self._to_bgr(image)
        if frame is None:
            return None
        try:
            vec = self._backend.embed_bgr(frame)
        except Exception as exc:
            # A raised exception (vs. a clean "no face") usually means a
            # systemic problem — wrong image dtype, a broken model install, etc.
            # Surface it ONCE at warning level so it isn't silently swallowed on
            # every frame (which is what hid the tight-crop bug), then stay quiet.
            if not self._warned_embed_error:
                self._warned_embed_error = True
                logger.warning("Face embedding raised (%s: %s) — recognition "
                               "will be degraded until resolved.",
                               type(exc).__name__, exc)
            else:
                logger.debug("embed failed: %s", exc)
            return None
        if vec is None:
            return None
        return [float(x) for x in vec.tolist()]

    def embed_attrs(self, image: ImageLike):
        """Like ``embed``, but also returns coarse demographic attributes
        (``estimated_age_group`` / ``estimated_gender``) when the backend can
        produce them. Returns ``(embedding | None, attrs_dict)``; ``attrs`` is
        ``{}`` for backends without a demographics head (dlib / hash)."""
        frame = self._to_bgr(image)
        if frame is None:
            return None, {}
        try:
            vec, attrs = self._backend.embed_attrs_bgr(frame)
        except Exception as exc:
            if not self._warned_embed_error:
                self._warned_embed_error = True
                logger.warning("Face embedding raised (%s: %s) — recognition "
                               "will be degraded until resolved.",
                               type(exc).__name__, exc)
            else:
                logger.debug("embed_attrs failed: %s", exc)
            return None, {}
        if vec is None:
            return None, (attrs or {})
        return [float(x) for x in vec.tolist()], (attrs or {})

    def embed_many(self, images: List[ImageLike]) -> List[Optional[List[float]]]:
        return [self.embed(im) for im in images]


def build_engine(identity_cfg=None) -> FaceRecognitionEngine:
    """Construct an engine from the identity config (``embedding_backend`` /
    ``det_size``), falling back to auto-detection."""
    prefer = getattr(identity_cfg, "embedding_backend", "auto") if identity_cfg else "auto"
    det = int(getattr(identity_cfg, "embedding_det_size", 640)) if identity_cfg else 640
    return FaceRecognitionEngine(prefer=prefer, det_size=det)
