"""
Dashboard HTTP API — the backend the console in index.html talks to.

Routes (all under /api/*): login, conversations, people, products, analytics,
attendance, access codes and guest requests. The analytics routes pass through to
AnalyticsEngine in core/analytics.py and degrade to a well-formed empty report
when it's unavailable.

Auth: /api/login validates the admin password (hashed, constant-time compare,
per-IP rate limit) and sets an HttpOnly, SameSite=Strict cookie. With require_auth
on (the default), every admin endpoint is gated behind that cookie via
_require_admin. The only public routes are the campaign popup, the guest token
flow and lead capture, each rate-limited. require_auth=False opens everything and
is logged loudly — use it only on an isolated host.
"""

from __future__ import annotations

import os
import re
import json
import time
import hmac
import asyncio
import hashlib
import logging
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger("rasa.dashboard_api")

# Canonicalise an Iran mobile from a raw form value (for applicant SMS). Falls
# back to a no-op so this module imports even if the SMS client is unavailable.
try:
    from .sms_client import canonical_iran_mobile  # type: ignore
except Exception:
    try:
        from sms_client import canonical_iran_mobile  # type: ignore
    except Exception:
        def canonical_iran_mobile(raw: str):  # type: ignore
            return None

# Dossier fields the dashboard may write. Imported from the identity store, with
# an inline fallback copy.
try:
    from .identity_store import ALLOWED_DOSSIER_FIELDS  # type: ignore
except Exception:
    try:
        from identity_store import ALLOWED_DOSSIER_FIELDS  # type: ignore
    except Exception:
        ALLOWED_DOSSIER_FIELDS = {
            "name", "role", "department", "pronouns", "language_pref",
            "relationship", "greeting", "dos_donts", "topics_of_interest",
        }

# Persian polarity lexicons used by the inline sentiment pass over transcripts.
_POSITIVE_FA = ["خوب", "عالی", "ممنون", "مرسی", "تشکر", "جالب", "راضی",
                "دوست دارم", "خوش", "بهترین", "فوق‌العاده", "لذت", "کمک"]
_NEGATIVE_FA = ["بد", "گران", "گرون", "مشکل", "ضعیف", "ناراضی", "خراب",
                "دیر", "نمی‌خوام", "متاسف", "بدتر", "افتضاح", "شکایت"]

# Import the analytics engine defensively so the dashboard still boots (with empty
# analytics) if the module path differs.
AnalyticsEngine = None
_analytics_empty_report = None
for _imp in ("core.analytics", "analytics", ".analytics"):
    try:
        if _imp.startswith("."):
            from .analytics import AnalyticsEngine, empty_report as _analytics_empty_report  # type: ignore
        elif _imp == "core.analytics":
            from core.analytics import AnalyticsEngine, empty_report as _analytics_empty_report  # type: ignore
        else:
            from analytics import AnalyticsEngine, empty_report as _analytics_empty_report  # type: ignore
        break
    except Exception:
        AnalyticsEngine = None
        _analytics_empty_report = None


def _empty_analytics() -> Dict[str, Any]:
    """Well-formed empty report. Prefer the engine's canonical ``empty_report``
    (single source of truth for the shape); fall back to an inline copy that
    mirrors the rich BI payload exactly so the frontend renders cleanly."""
    if _analytics_empty_report is not None:
        return _analytics_empty_report()
    return {
        "generated_at": 0,
        "totals": {"conversations": 0, "messages": 0, "user_messages": 0,
                   "leads": 0, "hot_leads": 0, "warm_leads": 0, "people": 0},
        "deltas": {
            "conversations": {"pct": 0, "dir": "flat"},
            "user_messages": {"pct": 0, "dir": "flat"},
            "leads": {"pct": 0, "dir": "flat"},
            "hot_leads": {"pct": 0, "dir": "flat"},
        },
        "trend_7d": [],
        "leads": [],
        "topics": [],
        "moods": [],
        "sentiment": [
            {"label": "Positive / مثبت", "polarity": "positive", "count": 0, "pct": 0},
            {"label": "Neutral / خنثی", "polarity": "neutral", "count": 0, "pct": 0},
            {"label": "Negative / منفی", "polarity": "negative", "count": 0, "pct": 0},
        ],
        "recommendations": [],
        "recent_activity": [],
    }


try:
    from aiohttp import web
    _AIOHTTP = True
except Exception:  # aiohttp not installed
    web = None
    _AIOHTTP = False


def _sha256_hex(s: str) -> str:
    return hashlib.sha256((s or "").encode("utf-8")).hexdigest()


def _client_ip(request) -> str:
    """Best-effort client IP for rate-limiting. Honours a single hop of
    X-Forwarded-For (when behind a trusted reverse proxy), else the peer addr."""
    xff = request.headers.get("X-Forwarded-For", "")
    if xff:
        return xff.split(",")[0].strip()
    peer = request.remote or ""
    return peer or "unknown"


class _RateLimiter:
    """Tiny in-process fixed-window limiter, keyed by (bucket, identity). Blunts
    brute-force and SMS toll-fraud from a single source; not an edge WAF."""

    def __init__(self):
        self._hits: Dict[str, List[float]] = {}
        self._last_sweep = 0.0

    def allow(self, key: str, limit: int, window_s: float) -> bool:
        now = time.time()
        # Opportunistic GC so the dict can't grow unbounded over a long uptime.
        if now - self._last_sweep > 300:
            self._last_sweep = now
            for k in [k for k, v in self._hits.items() if not v or now - v[-1] > 3600]:
                self._hits.pop(k, None)
        window = self._hits.setdefault(key, [])
        cutoff = now - window_s
        # Drop timestamps outside the window in place.
        i = 0
        for ts in window:
            if ts > cutoff:
                break
            i += 1
        if i:
            del window[:i]
        if len(window) >= limit:
            return False
        window.append(now)
        return True


class DashboardAPI:
    """Small aiohttp server exposing the dashboard's /api/* contract."""

    def __init__(
        self,
        *,
        identity_store,
        archive_store,
        embed_image: Optional[Callable[[str], Optional[List[float]]]] = None,
        llm_client=None,
        sms_client=None,
        admin_password: str = "rasaboom-admin",
        admin_user: str = "admin",
        host: str = "0.0.0.0",
        port: int = 8000,
        static_file: Optional[str] = None,
        static_dir: Optional[str] = None,
        analytics=None,
        analytics_config=None,
        analytics_cache: Optional[str] = None,
        require_auth: bool = True,
        allowed_origins: Optional[List[str]] = None,
    ):
        self.identity = identity_store
        self.archive = archive_store
        self._embed_image = embed_image
        self._llm_client = llm_client          # copilot
        self._sms = sms_client                 # service requests
        self._admin_user = admin_user
        self._pw_hash = _sha256_hex(admin_password)
        self._secret = os.urandom(16).hex()
        # require_auth gates every admin endpoint; allowed_origins is the CORS
        # allow-list (cross-origin denied by default; the bundled UI is same-origin).
        self._require_auth = bool(require_auth)
        self._allowed_origins = {o.rstrip("/") for o in (allowed_origins or []) if o}
        self._ratelimit = _RateLimiter()
        # A public bind reachable with the default password is the most dangerous
        # misconfiguration, so escalate the warning to an error there.
        public_bind = (host or "").strip() not in ("127.0.0.1", "localhost", "::1")
        if _sha256_hex("rasaboom-admin") == self._pw_hash:
            (logger.error if public_bind else logger.warning)(
                "SECURITY: dashboard is using the DEFAULT admin password%s. "
                "Set RASA_ADMIN_PASSWORD to a strong secret before deploying.",
                f" while bound to a non-loopback interface ({host}:{port})"
                if public_bind else "")
        if not self._require_auth:
            logger.warning("SECURITY: dashboard admin auth is DISABLED (require_auth=False). "
                           "Every /api admin endpoint is open to anyone who can reach the port.")
        self.host = host
        self.port = port
        self._static_file = static_file      # path to index.html (optional)
        self._static_dir = static_dir        # dir of assets (optional)
        self._runner = None
        self._site = None

        # The /api/analytics* handlers compute the report inline from the live
        # stores. An external engine is honoured only when explicitly injected
        # (analytics=); an auto-built legacy one must not shadow the inline path.
        self._external_analytics = analytics is not None
        self.analytics = analytics
        if self.analytics is None and AnalyticsEngine is not None:
            try:
                self.analytics = AnalyticsEngine(
                    archive_store,
                    identity_store,
                    cache_path=analytics_cache,
                    config=analytics_config,
                )
            except Exception as exc:
                logger.warning("AnalyticsEngine init failed (%s); analytics disabled.", exc)
                self.analytics = None

    # lifecycle
    async def start(self):
        if not _AIOHTTP:
            logger.warning(
                "aiohttp not installed — dashboard HTTP API disabled. "
                "Run `pip install aiohttp` to enable /api/login, /api/conversations, "
                "/api/people and /api/analytics (the dashboard will use demo "
                "localStorage data until then)."
            )
            return

        @web.middleware
        async def cors_mw(request, handler):
            return await self._cors_mw(request, handler)

        app = web.Application(middlewares=[cors_mw])
        app.router.add_route("OPTIONS", "/{tail:.*}", self._preflight)
        app.router.add_post("/api/login", self._login)
        app.router.add_get("/api/conversations", self._conversations)
        app.router.add_get("/api/conversations/{cid}", self._conversation)
        app.router.add_get("/api/people", self._people)
        app.router.add_post("/api/people", self._add_person)
        # product campaigns + lead capture
        app.router.add_get("/api/products", self._get_products)
        app.router.add_post("/api/products", self._create_product)
        app.router.add_post("/api/products/activate", self._activate_product)
        app.router.add_get("/api/leads", self._get_leads)
        app.router.add_post("/api/products/pitch-capture", self._capture_lead)
        # PUBLIC: minimal campaign projection (name + form fields) for the on-stage
        # popup, which runs on the un-authenticated avatar page.
        app.router.add_get("/api/products/public", self._public_product)
        # attendance (daily roster of defined users)
        app.router.add_get("/api/attendance", self._attendance_today)         # ?date=YYYY-MM-DD (default today)
        app.router.add_get("/api/attendance/history", self._attendance_history)  # ?days=N (default 7)
        app.router.add_post("/api/attendance/mark", self._attendance_mark)    # optional manual/external override
        # service-request access codes (admin) + token-gated submission
        app.router.add_get("/api/codes", self._codes_list)
        app.router.add_post("/api/codes", self._codes_upsert)            # create or update (+image_base64)
        app.router.add_post("/api/codes/delete", self._codes_delete)     # {code_id}
        app.router.add_get("/api/sms-requests", self._sms_request_log)
        app.router.add_get("/codes/{fname}", self._code_image)           # /codes/<code_id>.jpg
        # Public (token-gated, NOT admin): guest validates a token then submits.
        app.router.add_get("/api/request/validate", self._request_validate)
        app.router.add_post("/api/request/submit", self._request_submit)
        # analytics + CEO copilot
        app.router.add_get("/api/analytics", self._analytics)
        app.router.add_post("/api/analytics/refresh", self._analytics_refresh)
        app.router.add_post("/api/analytics/copilot", self._copilot)
        app.router.add_get("/profiles/{fname}", self._profile_image)
        if self._static_file and os.path.exists(self._static_file):
            landing = os.path.join(self._static_dir or "", "esalon", "index.html")
            yalda = os.path.join(self._static_dir or "", "esalon", "yalda.html")

            def page_handler(path):
                async def serve_page(request):
                    return web.FileResponse(path)
                return serve_page

            use_landing = (
                bool(self._static_dir)
                and os.path.isfile(landing)
                and os.getenv("ESALON_HOME", "landing").strip().lower() != "avatar"
            )
            app.router.add_get("/", page_handler(landing) if use_landing else self._index)
            app.router.add_get("/avatar.html", self._index)
            app.router.add_get("/avatar", self._index)
            if self._static_dir and os.path.isfile(yalda):
                app.router.add_get("/yalda", page_handler(yalda))
                app.router.add_get("/yalda/", page_handler(yalda))
                app.router.add_get("/یلدا", page_handler(yalda))
            if self._static_dir and os.path.isdir(self._static_dir):
                app.router.add_static("/", self._static_dir, show_index=False)

        self._runner = web.AppRunner(app)
        await self._runner.setup()
        self._site = web.TCPSite(self._runner, self.host, self.port)
        await self._site.start()
        logger.info("Dashboard HTTP API on http://%s:%d (static=%s)",
                    self.host, self.port, bool(self._static_file))

    async def stop(self):
        try:
            if self._site:
                await self._site.stop()
            if self._runner:
                await self._runner.cleanup()
        except Exception as exc:
            logger.debug("Dashboard API stop error: %s", exc)

    # CORS / security headers / preflight
    def _cors_origin(self, request) -> Optional[str]:
        """The value to echo in Access-Control-Allow-Origin, or None to refuse.
        Only same-origin or allow-listed origins are honoured; an arbitrary Origin
        is never reflected while credentials are allowed."""
        origin = request.headers.get("Origin")
        if not origin:
            return None                      # same-origin request: no CORS needed
        o = origin.rstrip("/")
        if o in self._allowed_origins:
            return origin
        # Same-origin check: Origin host:port == the Host we were reached on.
        host = request.headers.get("Host", "")
        if host and o.split("://", 1)[-1] == host:
            return origin
        return None

    def _apply_security_headers(self, resp, request):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "SAMEORIGIN"
        resp.headers["Referrer-Policy"] = "no-referrer"
        allow = self._cors_origin(request)
        if allow:
            resp.headers["Access-Control-Allow-Origin"] = allow
            resp.headers["Access-Control-Allow-Credentials"] = "true"
            resp.headers["Vary"] = "Origin"
            resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
            resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        return resp

    async def _cors_mw(self, request, handler):
        try:
            resp = await handler(request)
        except web.HTTPException as exc:
            resp = exc
        return self._apply_security_headers(resp, request)

    async def _preflight(self, request):
        return self._apply_security_headers(web.Response(status=204), request)

    # auth
    def _token(self) -> str:
        return hmac.new(self._secret.encode(), b"admin", hashlib.sha256).hexdigest()

    def _is_authed(self, request) -> bool:
        # Constant-time compare so a present-but-wrong cookie can't be timed.
        return hmac.compare_digest(request.cookies.get("rasa_admin", ""), self._token())

    def _require_admin(self, request) -> bool:
        """Gate admin endpoints behind the login cookie. Can be disabled for a
        fully-trusted, isolated host via ``require_auth=False`` (logged loudly)."""
        if not self._require_auth:
            return True
        return self._is_authed(request)

    async def _login(self, request):
        # Throttle password guessing: 10 attempts / 5 min per client IP.
        if not self._ratelimit.allow(f"login:{_client_ip(request)}", 10, 300):
            return web.json_response({"ok": False, "error": "rate_limited"}, status=429)
        try:
            data = await request.json()
        except Exception:
            data = {}
        user = (data.get("user") or "").strip()
        pw = data.get("password") or ""
        # Constant-time on both factors to avoid leaking validity via timing.
        ok = (hmac.compare_digest(user, self._admin_user)
              and hmac.compare_digest(_sha256_hex(pw), self._pw_hash))
        resp = web.json_response({"ok": bool(ok)})
        if ok:
            # Mark the cookie Secure when the login arrived over TLS; left off for
            # plain-HTTP LAN kiosks so it still works without forcing TLS.
            resp.set_cookie("rasa_admin", self._token(), httponly=True,
                            samesite="Strict", secure=bool(request.secure),
                            max_age=8 * 3600, path="/")
        return resp

    # archives
    async def _conversations(self, request):
        if not self._require_admin(request):
            return web.json_response({"error": "unauthorized"}, status=401)
        q = request.query.get("q")
        convs = self.archive.list_conversations(q)
        for cv in convs:
            pid = cv.get("person_id")
            if pid:
                try:
                    if self.identity.best_reference_path(pid):
                        cv["profile_image"] = f"{pid}.jpg"
                except Exception:
                    pass
        return web.json_response({"conversations": convs})

    async def _conversation(self, request):
        if not self._require_admin(request):
            return web.json_response({"error": "unauthorized"}, status=401)
        cid = request.match_info.get("cid", "")
        cv = self.archive.get_conversation(cid)
        if not cv:
            return web.json_response({"error": "not_found"}, status=404)

        pid = cv.get("person_id")
        if pid:
            try:
                if self.identity.best_reference_path(pid):
                    cv["profile_image"] = f"{pid}.jpg"
            except Exception:
                pass

        return web.json_response({"conversation": cv, "messages": cv.get("messages", [])})

    # directory
    async def _people(self, request):
        if not self._require_admin(request):
            return web.json_response({"error": "unauthorized"}, status=401)
        q = request.query.get("q")
        people = self.identity.people_for_dashboard(q)
        return web.json_response({"people": people})

    async def _add_person(self, request):
        """Create or update a person. With person_id, edits the existing dossier
        (and optionally re-embeds an uploaded photo); without it, creates a record.
        Supports the manual target_visitor tier (VIPs with no biometrics yet)."""
        if not self._require_admin(request):
            return web.json_response({"error": "unauthorized"}, status=401)
        try:
            data = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "invalid_json"}, status=400)

        # Resolve a fresh embedding from any uploaded photo (shared by both paths).
        embedding = None
        img = data.get("image_base64") or ""
        if img and self._embed_image:
            raw_b64 = img.split(",", 1)[1] if "," in img else img
            try:
                embedding = self._embed_image(raw_b64)
            except Exception as exc:
                logger.warning("person-embed raised: %s", exc)
            if embedding:
                logger.info("person-embed ok: dim=%d", len(embedding))
            else:
                logger.warning("person-embed produced no vector — no face found in the "
                               "uploaded photo, or wrong format. Saved WITHOUT an "
                               "embedding; startup backfill will retry it from disk.")

        pid = data.get("person_id")
        if pid:
            # update an existing dossier
            with self.identity._lock:
                rec = self.identity._records.get(pid)
                if not rec:
                    return web.json_response({"ok": False, "error": "not_found"}, status=404)
                for field in ALLOWED_DOSSIER_FIELDS:
                    if field in data and data[field] not in (None,):
                        setattr(rec, field, data[field])
                if img:
                    # Save the uploaded photo as the profile picture even when no
                    # face was found; high quality + newest timestamp wins
                    # best_reference_path.
                    raw_b64 = img.split(",", 1)[1] if "," in img else img
                    self.identity._append_reference(rec, raw_b64, quality=0.95,
                                                    embedding=embedding)
                rec.updated_at = time.time()
                self.identity._save()
            return web.json_response({"ok": True, "person_id": pid})

        # create a new record
        if not (data.get("name") or "").strip():
            return web.json_response({"ok": False, "error": "name_required"}, status=400)
        new_pid = self.identity.add_person_manual(data, embedding=embedding)
        if not new_pid:
            return web.json_response({"ok": False, "error": "create_failed"}, status=500)
        return web.json_response({"ok": True, "person_id": new_pid})

    # product campaigns
    async def _get_products(self, request):
        if not self._require_admin(request):
            return web.json_response({"error": "unauthorized"}, status=401)
        return web.json_response({"products": self.identity.list_products()})

    async def _create_product(self, request):
        if not self._require_admin(request):
            return web.json_response({"error": "unauthorized"}, status=401)
        try:
            data = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "invalid_json"}, status=400)

        name = (data.get("name") or "").strip()
        pitch_constraints = (data.get("pitch_constraints") or "").strip()
        form_fields = data.get("form_fields") or ["name", "phone"]
        sms_template = (data.get("sms_template") or "").strip()
        notify_number = (data.get("notify_number") or "").strip()
        if not name or not pitch_constraints:
            return web.json_response({"ok": False, "error": "missing_required_fields"},
                                     status=400)
        pid = self.identity.add_product(name, pitch_constraints, form_fields,
                                        sms_template=sms_template, notify_number=notify_number)
        return web.json_response({"ok": True, "product_id": pid})

    async def _public_product(self, request):
        """Public, minimal projection of a campaign for the popup: just the name
        and form fields. Never exposes leads, pitch constraints, or the SMS
        template."""
        pid = request.query.get("product_id") or ""
        prod = self.identity.get_product(pid) if pid else self.identity.get_active_product()
        if not prod:
            return web.json_response({"ok": False, "error": "not_found"}, status=404)
        return web.json_response({"ok": True, "product": {
            "id": prod.get("id"),
            "name": prod.get("name", ""),
            "form_fields": prod.get("form_fields") or ["name", "phone"],
        }})

    async def _activate_product(self, request):
        if not self._require_admin(request):
            return web.json_response({"error": "unauthorized"}, status=401)
        try:
            data = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "invalid_json"}, status=400)
        # Passing null / omitting product_id deactivates every campaign.
        pid = data.get("product_id")
        self.identity.set_active_product(pid)
        return web.json_response({"ok": True})

    # leads
    async def _get_leads(self, request):
        if not self._require_admin(request):
            return web.json_response({"error": "unauthorized"}, status=401)
        leads = self.identity.list_leads()
        products = {p["id"]: p for p in self.identity.list_products()}
        for lead in leads:
            prod = products.get(lead.get("product_id")) or {}
            lead["product_name"] = prod.get("name", "Unknown Campaign")
            # Surface the bound visitor's name when we have a record for them.
            name = ""
            pid = lead.get("person_id")
            if pid:
                try:
                    rec = self.identity.get(pid)
                    name = rec.name if rec else ""
                except Exception:
                    pass
            lead["person_name"] = name or (lead.get("contact_info", {}) or {}).get("name", "")
        return web.json_response({"leads": leads})

    async def _capture_lead(self, request):
        # Public: the kiosk page posts here when a visitor fills the registration
        # popup. Rate-limited per IP (8/min) since it can trigger an SMS.
        if not self._ratelimit.allow(f"capture:{_client_ip(request)}", 8, 60):
            return web.json_response({"ok": False, "error": "rate_limited"}, status=429)
        try:
            data = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "invalid_json"}, status=400)

        contact_info = data.get("contact_info") or {}
        product_id = data.get("product_id")
        person_id = data.get("person_id")
        if not contact_info or not product_id:
            return web.json_response({"ok": False, "error": "missing_parameters"}, status=400)
        # Only capture against a campaign that actually exists (avoid arbitrary
        # product_id values seeding junk leads / SMS).
        if not self.identity.get_product(product_id):
            return web.json_response({"ok": False, "error": "unknown_campaign"}, status=404)
        lead_id = self.identity.add_lead(contact_info, product_id, person_id)
        # Notify the operator (best-effort; never fails the capture).
        operator_notified = await self._notify_lead_to_operator(product_id, contact_info)
        # Optional applicant-facing confirmation SMS (best-effort).
        sms_sent = await self._send_applicant_sms(product_id, contact_info)
        return web.json_response({"ok": True, "lead_id": lead_id,
                                  "operator_notified": operator_notified,
                                  "sms_sent": sms_sent})

    async def _notify_lead_to_operator(self, product_id: str,
                                       contact_info: Dict[str, Any]) -> bool:
        """SMS the operator that a new campaign lead was captured. Destination is
        the campaign's notify_number if set, otherwise sms.default_notify_number.
        Returns True only when the gateway accepted the message."""
        if self._sms is None:
            return False
        product = self.identity.get_product(product_id) or {}
        dest = (product.get("notify_number") or "").strip() or self._default_notify_number()
        if not dest:
            logger.info("New lead for campaign %s but no operator notify number "
                        "(set the campaign's notify_number or sms.default_notify_number)",
                        product_id)
            return False
        name = str(contact_info.get("name") or contact_info.get("نام") or "").strip()
        mobile = self._find_mobile(contact_info)
        campaign = str(product.get("name") or "")
        # Debounce a double submit (per campaign + mobile) so the operator isn't
        # double-notified.
        if mobile and not self._ratelimit.allow(f"lead_notify:{product_id}:{mobile}", 1, 60):
            logger.info("Suppressed duplicate operator lead-notify (%s / %s)", product_id, mobile)
            return False
        parts = [f"ثبت‌نام جدید کمپین | {campaign}"]
        if name:
            parts.append(f"نام: {name}")
        if mobile:
            parts.append(f"موبایل: {mobile}")
        text = " | ".join(parts)
        try:
            loop = asyncio.get_event_loop()
            result = await loop.run_in_executor(
                None, lambda: self._sms.send_sms([dest], text))
            return bool(result.get("ok"))
        except Exception as exc:                       # noqa: BLE001 — best-effort
            logger.warning("operator lead-notify SMS failed: %s", exc)
            return False

    @staticmethod
    def _find_mobile(contact_info: Dict[str, Any]) -> str:
        """Pull the applicant's mobile from the contact sheet: a phone-like key
        first, then by scanning values for a valid Iran mobile."""
        for key in ("phone", "mobile", "tel", "phone_number", "تلفن", "موبایل"):
            c = canonical_iran_mobile(str(contact_info.get(key, "")))
            if c:
                return c
        for v in (contact_info or {}).values():
            c = canonical_iran_mobile(str(v))
            if c:
                return c
        return ""

    def _applicant_template(self) -> str:
        """Registrant confirmation text: the campaign's sms_template wins, else the
        configured default."""
        cfg = getattr(self._sms, "cfg", None)
        tpl = (getattr(cfg, "lead_applicant_template", "") or "").strip() if cfg else ""
        return tpl or "ثبت‌نام شما با موفقیت ثبت شد. به‌زودی همکاران ما با شما تماس می‌گیرند."

    async def _send_applicant_sms(self, product_id: str, contact_info: Dict[str, Any]) -> bool:
        """Send the confirmation SMS to the registrant (when we have their mobile).
        The campaign's sms_template customises the text, else a default is sent.
        Separate from the operator notification. Returns True on gateway accept."""
        if self._sms is None:
            return False
        mobile = self._find_mobile(contact_info)
        if not mobile:
            logger.info("Campaign %s: no registrant mobile — skipping confirmation SMS",
                        product_id)
            return False
        # Per-recipient cooldown so a replayed capture can't spam one phone.
        if not self._ratelimit.allow(f"applicant_sms:{product_id}:{mobile}", 1, 60):
            logger.info("Suppressed duplicate registrant SMS to %s for campaign %s",
                        mobile, product_id)
            return False
        product = self.identity.get_product(product_id) or {}
        name = str(contact_info.get("name") or contact_info.get("نام") or "").strip()
        campaign = str(product.get("name") or "")
        template = (product.get("sms_template") or "").strip() or self._applicant_template()
        # Fill placeholders; collapse any whitespace left by an empty {name}/{campaign}.
        text = " ".join(template.replace("{name}", name)
                                .replace("{campaign}", campaign).split())
        try:
            loop = asyncio.get_event_loop()
            result = await loop.run_in_executor(
                None, lambda: self._sms.send_sms([mobile], text))
            return bool(result.get("ok"))
        except Exception as exc:                       # noqa: BLE001 — best-effort
            logger.warning("Registrant SMS send failed for campaign %s: %s", product_id, exc)
            return False

    # attendance
    async def _attendance_today(self, request):
        """Today's (or ?date=YYYY-MM-DD) roster of defined users with a present
        flag, sighting time, source and a present/total summary."""
        if not self._require_admin(request):
            return web.json_response({"error": "unauthorized"}, status=401)
        day = request.query.get("date") or None
        data = self.identity.attendance_roster(day)
        return web.json_response(data)

    async def _attendance_history(self, request):
        """A people × days matrix (default last 7, clamped 1..31) for the log."""
        if not self._require_admin(request):
            return web.json_response({"error": "unauthorized"}, status=401)
        try:
            days = max(1, min(31, int(request.query.get("days", 7))))
        except (TypeError, ValueError):
            days = 7
        return web.json_response(self.identity.attendance_history(days))

    async def _attendance_mark(self, request):
        """OPTIONAL: lets a dedicated external-camera service (or a manual CEO
        action) push a sighting. Body: {"person_id": "...", "source": "camera"}.
        A no-op for non-defined / inactive records (returns ok:false)."""
        if not self._require_admin(request):
            return web.json_response({"error": "unauthorized"}, status=401)
        try:
            d = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "invalid_json"}, status=400)
        pid = d.get("person_id")
        if not pid:
            return web.json_response({"ok": False, "error": "missing_person_id"}, status=400)
        ok = self.identity.mark_attendance(pid, source=(d.get("source") or "manual"))
        return web.json_response({"ok": bool(ok)})

    # service-request access codes (admin CRUD)
    @staticmethod
    def _strip_data_uri(b64: Optional[str]) -> Optional[str]:
        if not b64:
            return None
        return b64.split(",", 1)[1] if "," in b64 else b64

    async def _codes_list(self, request):
        if not self._require_admin(request):
            return web.json_response({"error": "unauthorized"}, status=401)
        return web.json_response({"codes": self.identity.list_access_codes()})

    async def _codes_upsert(self, request):
        """Create OR update an access code. With ``code_id`` it edits; otherwise it
        creates. A duplicate/empty token → 409/400 so the UI can surface it."""
        if not self._require_admin(request):
            return web.json_response({"error": "unauthorized"}, status=401)
        try:
            data = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "invalid_json"}, status=400)

        image_b64 = self._strip_data_uri(data.get("image_base64"))
        code_id = data.get("code_id")
        if code_id:
            ok = self.identity.update_access_code(code_id, data, image_b64=image_b64)
            if not ok:
                return web.json_response({"ok": False, "error": "not_found_or_token_taken"},
                                         status=409)
            return web.json_response({"ok": True, "code_id": code_id})

        if not (data.get("token") or "").strip():
            return web.json_response({"ok": False, "error": "token_required"}, status=400)
        new_id = self.identity.add_access_code(data, image_b64=image_b64)
        if not new_id:
            return web.json_response({"ok": False, "error": "token_taken"}, status=409)
        return web.json_response({"ok": True, "code_id": new_id})

    async def _codes_delete(self, request):
        if not self._require_admin(request):
            return web.json_response({"error": "unauthorized"}, status=401)
        try:
            data = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "invalid_json"}, status=400)
        code_id = data.get("code_id")
        if not code_id:
            return web.json_response({"ok": False, "error": "missing_code_id"}, status=400)
        ok = self.identity.delete_access_code(code_id)
        return web.json_response({"ok": bool(ok)})

    async def _sms_request_log(self, request):
        if not self._require_admin(request):
            return web.json_response({"error": "unauthorized"}, status=401)
        return web.json_response({"requests": self.identity.list_sms_requests()})

    async def _code_image(self, request):
        """Serve an access code's image (/codes/<code_id>.jpg). Public so the guest
        submission page can render it; 404 shows a placeholder."""
        fname = request.match_info.get("fname", "")
        cid = os.path.splitext(os.path.basename(fname))[0]
        path = None
        try:
            path = self.identity.best_code_image_path(cid)
        except Exception as exc:
            logger.debug("code image lookup failed for %s: %s", cid, exc)
        if not path or not os.path.exists(path):
            return web.json_response({"error": "not_found"}, status=404)
        return web.FileResponse(path)

    # public (token-gated) guest request submission
    async def _request_validate(self, request):
        """Validate a guest token and return the code's public-safe context
        (title / details / image); never notes or the destination number."""
        # Throttle token guessing: 20 attempts / minute per IP.
        ip = _client_ip(request)
        if not self._ratelimit.allow(f"validate:{ip}", 20, 60):
            return web.json_response({"ok": False, "error": "rate_limited"}, status=429)
        token = request.query.get("token") or ""
        code = self.identity.get_code_by_token(token)
        if not code:
            return web.json_response({"ok": False, "error": "invalid_token"}, status=404)
        return web.json_response({"ok": True, "code": code})

    def _default_notify_number(self) -> str:
        cfg = getattr(self._sms, "cfg", None)
        return (getattr(cfg, "default_notify_number", "") or "") if cfg else ""

    async def _request_submit(self, request):
        """A guest submits a request with a valid token. Always registered, then
        the notification SMS is attempted; the stored status reflects the send."""
        try:
            data = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "invalid_json"}, status=400)

        # Per-IP cap: 10 submissions / minute.
        if not self._ratelimit.allow(f"submit:{_client_ip(request)}", 10, 60):
            return web.json_response({"ok": False, "error": "rate_limited"}, status=429)

        token = (data.get("token") or "").strip()
        message = (data.get("message") or "").strip()
        guest_mobile = (data.get("guest_mobile") or "").strip()
        if not token or not message:
            return web.json_response({"ok": False, "error": "missing_parameters"}, status=400)
        message = message[:400]

        code = self.identity._resolve_code(token)      # full record (active only)
        if not code:
            return web.json_response({"ok": False, "error": "invalid_token"}, status=404)

        # Lightweight per-token debounce against accidental double-submits / abuse.
        guard = getattr(self, "_submit_guard", None)
        if guard is None:
            guard = self._submit_guard = {}
        now = time.time()
        if now - guard.get(token, 0.0) < 5.0:
            return web.json_response({"ok": False, "error": "rate_limited"}, status=429)
        guard[token] = now

        title = code.get("title") or token
        dest = (code.get("notify_number") or "").strip() or self._default_notify_number()
        text = f"درخواست جدید | {title}: {message}"
        if guest_mobile:
            text += f" | شماره مهمان: {guest_mobile}"

        # Send off the event loop; tolerate a missing client / no destination.
        if self._sms is not None and dest:
            loop = asyncio.get_event_loop()
            result = await loop.run_in_executor(
                None, lambda: self._sms.send_sms([dest], text))
        elif not dest:
            result = {"ok": False, "message_ids": [], "error": "no_destination"}
        else:
            result = {"ok": False, "message_ids": [], "error": "sms_not_configured"}

        status = "sent" if result.get("ok") else "failed"
        req_id = self.identity.record_sms_request(
            token=token, code_id=code.get("code_id", ""), message=message,
            guest_mobile=guest_mobile, status=status, provider_result=result)
        return web.json_response({"ok": bool(result.get("ok")), "request_id": req_id,
                                  "status": status})

    # analytics
    async def _analytics(self, request):
        """Return the executive BI report, computed inline from the live stores. An
        injected external AnalyticsEngine takes precedence; otherwise a freshly
        computed report is served."""
        if not self._require_admin(request):
            return web.json_response({"error": "unauthorized"}, status=401)
        loop = asyncio.get_event_loop()
        if self._external_analytics and self.analytics is not None:
            try:
                report = await loop.run_in_executor(None, self.analytics.get_cached)
                return web.json_response(report)
            except Exception as exc:
                logger.warning("external analytics read failed (%s); using inline.", exc)
        try:
            report = await loop.run_in_executor(None, self._compute_analytics)
        except Exception as exc:
            logger.warning("inline analytics failed: %s", exc)
            report = _empty_analytics()
        return web.json_response(report)

    async def _analytics_refresh(self, request):
        """Re-scan the stores on demand and return the fresh BI report. The scan is
        synchronous, so it runs in a worker thread."""
        if not self._require_admin(request):
            return web.json_response({"error": "unauthorized"}, status=401)
        loop = asyncio.get_event_loop()
        if self._external_analytics and self.analytics is not None:
            try:
                report = await loop.run_in_executor(None, self.analytics.refresh)
                return web.json_response(report)
            except Exception as exc:
                logger.warning("external analytics refresh failed (%s); using inline.", exc)
        try:
            report = await loop.run_in_executor(None, self._compute_analytics)
        except Exception as exc:
            logger.warning("inline analytics refresh failed: %s", exc)
            report = _empty_analytics()
        return web.json_response(report)

    # inline analytics engine (real aggregation over the live stores)
    @staticmethod
    def _delta(cur: float, prev: float) -> Dict[str, Any]:
        """Week-over-week change as {pct, dir}. Guards the prev==0 case."""
        if prev <= 0:
            pct = 100.0 if cur > 0 else 0.0
        else:
            pct = round((cur - prev) / prev * 100.0, 1)
        return {"pct": pct, "dir": "up" if cur > prev else "down" if cur < prev else "flat"}

    def _compute_analytics(self) -> Dict[str, Any]:
        import datetime
        now = time.time()
        DAY = 86400.0
        cur_start = now - 7 * DAY
        prev_start = now - 14 * DAY

        try:
            convs = self.archive.iter_conversations()
        except Exception as exc:
            logger.warning("analytics: iter_conversations failed: %s", exc)
            convs = []

        def day_index(ts: float) -> Optional[int]:
            """0..6 bucket where 6 == today, 0 == six days ago; None if older."""
            idx = 6 - int((now - ts) // DAY)
            return idx if 0 <= idx <= 6 else None

        labels = [datetime.datetime.fromtimestamp(now - (6 - i) * DAY).strftime("%a")
                  for i in range(7)]
        buckets = [{"conversations": set(), "messages": 0, "leads": 0} for _ in range(7)]

        total_messages = user_messages = 0
        pos = neg = neu = 0
        cur_user = prev_user = 0
        cur_conv_ids: set = set()
        prev_conv_ids: set = set()

        for cv in convs:
            cid = cv.get("conversation_id")
            for m in cv.get("messages", []):
                total_messages += 1
                ts = float(m.get("ts", 0) or 0)
                role = m.get("role")
                txt = m.get("text") or ""
                if role == "user":
                    user_messages += 1
                    p = any(w in txt for w in _POSITIVE_FA)
                    n = any(w in txt for w in _NEGATIVE_FA)
                    if p and not n:
                        pos += 1
                    elif n and not p:
                        neg += 1
                    else:
                        neu += 1
                    if ts >= cur_start:
                        cur_user += 1
                    elif ts >= prev_start:
                        prev_user += 1
                idx = day_index(ts)
                if idx is not None:
                    buckets[idx]["messages"] += 1
                    if cid:
                        buckets[idx]["conversations"].add(cid)
                if cid:
                    if ts >= cur_start:
                        cur_conv_ids.add(cid)
                    elif ts >= prev_start:
                        prev_conv_ids.add(cid)

        # leads + products
        leads = self.identity.list_leads()
        products = {p["id"]: p for p in self.identity.list_products()}
        active_product = self.identity.get_active_product()

        hot = warm = cold = 0
        cur_leads = prev_leads = 0
        cur_hot = prev_hot = 0
        service_counts: Dict[str, int] = {}
        enriched_leads: List[Dict[str, Any]] = []
        for ld in leads:
            st = ld.get("status")
            ts = float(ld.get("timestamp", 0) or 0)
            if st == "hot":
                hot += 1
            elif st == "warm":
                warm += 1
            else:
                cold += 1
            if ts >= cur_start:
                cur_leads += 1
                if st == "hot":
                    cur_hot += 1
            elif ts >= prev_start:
                prev_leads += 1
                if st == "hot":
                    prev_hot += 1
            idx = day_index(ts)
            if idx is not None:
                buckets[idx]["leads"] += 1
            prod = products.get(ld.get("product_id")) or {}
            pname = prod.get("name", "Unknown Campaign")
            service_counts[pname] = service_counts.get(pname, 0) + 1
            ci = ld.get("contact_info", {}) or {}
            name = ci.get("name") or ""
            if not name and ld.get("person_id"):
                try:
                    rec = self.identity.get(ld["person_id"])
                    name = rec.name if rec else ""
                except Exception:
                    name = ""
            enriched_leads.append({
                "lead_id": ld.get("lead_id"),
                "person_id": ld.get("person_id", ""),
                "name": name,
                "contact_info": ci,
                "product_id": ld.get("product_id"),
                "product_name": pname,
                "intent_score": ld.get("intent_score", 0),
                "status": st,
                "timestamp": ts,
            })

        total_conversations = len(convs)
        total_leads = len(leads)
        try:
            people_total = self.identity.snapshot().get("total", 0)
        except Exception:
            people_total = 0

        # sentiment percentages
        sent_total = pos + neg + neu
        def pct(n: int) -> int:
            return round(n / sent_total * 100) if sent_total else 0
        sentiment = [
            {"label": "Positive / مثبت", "polarity": "positive", "count": pos, "pct": pct(pos)},
            {"label": "Neutral / خنثی", "polarity": "neutral", "count": neu, "pct": pct(neu)},
            {"label": "Negative / منفی", "polarity": "negative", "count": neg, "pct": pct(neg)},
        ]

        # top requested services
        topics = sorted(
            ({"label": k, "count": v,
              "pct": round(v / total_leads * 100) if total_leads else 0}
             for k, v in service_counts.items()),
            key=lambda x: x["count"], reverse=True)

        # conversion: leads per conversation
        conv_pct = round(total_leads / total_conversations * 100, 1) if total_conversations else 0.0

        trend_7d = [{
            "day": labels[i], "label": labels[i],
            "conversations": len(buckets[i]["conversations"]),
            "messages": buckets[i]["messages"],
            "leads": buckets[i]["leads"],
        } for i in range(7)]

        recommendations = self._derive_recommendations(
            hot, warm, conv_pct, sentiment, topics, active_product)

        recent_activity = [{
            "type": "lead",
            "name": l["name"] or (l["contact_info"] or {}).get("phone", "Lead"),
            "detail": f"{l['product_name']} · {l['status'].upper()} ({l['intent_score']})",
            "ts": l["timestamp"],
        } for l in enriched_leads[:8]]

        return {
            "generated_at": now,
            "totals": {
                "conversations": total_conversations,
                "messages": total_messages,
                "user_messages": user_messages,
                "leads": total_leads,
                "hot_leads": hot,
                "warm_leads": warm,
                "cold_leads": cold,
                "people": people_total,
            },
            "deltas": {
                "conversations": self._delta(len(cur_conv_ids), len(prev_conv_ids)),
                "user_messages": self._delta(cur_user, prev_user),
                "leads": self._delta(cur_leads, prev_leads),
                "hot_leads": self._delta(cur_hot, prev_hot),
            },
            "conversion": {"pct": conv_pct,
                           "dir": "up" if conv_pct >= 20 else "flat"},
            "active_campaign": ({"id": active_product["id"], "name": active_product["name"]}
                                if active_product else None),
            "trend_7d": trend_7d,
            "leads": enriched_leads,
            "topics": topics,
            "moods": [],
            "sentiment": sentiment,
            "recommendations": recommendations,
            "recent_activity": recent_activity,
        }

    @staticmethod
    def _derive_recommendations(hot, warm, conv_pct, sentiment, topics, active_product):
        # Persian, executive-facing strategic recommendations (with Persian digits).
        def fa(n):
            return str(n).translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))
        recs: List[str] = []
        if hot:
            recs.append(f"{fa(hot)} سرنخ داغ در انتظار پیگیری است — ظرف ۴۸ ساعت تماس بگیرید.")
        if topics:
            recs.append(f"«{topics[0]['label']}» پرتقاضاترین خدمت است "
                        f"({fa(topics[0]['pct'])}٪ از سرنخ‌ها) — در ارائه‌ها روی آن مانور دهید.")
        neg = next((s for s in sentiment if s["polarity"] == "negative"), {"pct": 0})
        if neg.get("pct", 0) >= 20:
            recs.append(f"نارضایتی مشتریان بالا رفته است ({fa(neg['pct'])}٪) — "
                        "متن گفتگوهای اخیر را برای یافتن نقاط اصطکاک بررسی کنید.")
        if not active_product:
            recs.append("هیچ کمپینی فعال نیست — یکی را فعال کنید تا رسا در هر نوبت آن را معرفی کند.")
        if conv_pct and conv_pct < 15:
            recs.append(f"نرخ تبدیل سرنخ پایین است ({fa(conv_pct)}٪) — "
                        "دعوت‌به‌اقدام در ارائه را قوی‌تر کنید.")
        return recs

    # CEO copilot (LLM over the live data context)
    async def _copilot(self, request):
        """Answer a CEO question grounded in live metrics + active campaigns +
        recent transcripts via the injected LLM. Degrades to a clearly-marked
        notice (never a fabricated answer) when no LLM client is wired."""
        if not self._require_admin(request):
            return web.json_response({"error": "unauthorized"}, status=401)
        try:
            data = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "invalid_json"}, status=400)
        query = (data.get("query") or data.get("message") or "").strip()
        if not query:
            return web.json_response({"ok": False, "error": "empty_query"}, status=400)

        loop = asyncio.get_event_loop()
        report = await loop.run_in_executor(None, self._compute_analytics)
        products = self.identity.list_products()
        try:
            convs = self.archive.list_conversations(None, limit=15)
        except Exception:
            convs = []
        context = self._build_copilot_context(report, products, convs)

        answer = await loop.run_in_executor(None, lambda: self._llm_answer(query, context))
        if not answer:
            if self._llm_client is None:
                msg = ("_مدل هوش بازار متصل نیست؛ در حال حاضر نمی‌توانم پاسخ زنده تولید کنم. "
                       "(یک `llm_client` به `DashboardAPI` متصل کنید.)_")
            else:
                msg = "_نتوانستم پاسخ معتبری تولید کنم. لطفاً دوباره و کمی شفاف‌تر بپرسید._"
            return web.json_response({"ok": True, "answer": msg, "llm": False})
        return web.json_response({"ok": True, "answer": answer, "llm": True})

    @staticmethod
    def _build_copilot_context(report: Dict[str, Any], products: List[Dict[str, Any]],
                               convs: List[Dict[str, Any]]) -> str:
        t = report.get("totals", {})
        sent = {s["polarity"]: s["pct"] for s in report.get("sentiment", [])}
        topics = report.get("topics", [])
        ac = report.get("active_campaign")
        lines = [
            "== System Metrics ==",
            f"Conversations: {t.get('conversations',0)} | User messages: {t.get('user_messages',0)} "
            f"| People on file: {t.get('people',0)}",
            f"Leads: {t.get('leads',0)} (hot {t.get('hot_leads',0)}, warm {t.get('warm_leads',0)}, "
            f"cold {t.get('cold_leads',0)}) | Conversion: {report.get('conversion',{}).get('pct',0)}%",
            f"Sentiment: positive {sent.get('positive',0)}%, neutral {sent.get('neutral',0)}%, "
            f"negative {sent.get('negative',0)}%",
            f"Top services: " + (", ".join(f"{x['label']} ({x['count']})" for x in topics[:5]) or "n/a"),
            f"Active campaign: " + (ac["name"] if ac else "none"),
            "",
            "== Product Campaigns ==",
        ]
        for p in products[:10]:
            lines.append(f"- {p.get('name','?')} | active={p.get('is_active', False)} "
                         f"| pitch: {(p.get('pitch_constraints') or '')[:120]}")
        lines.append("")
        lines.append("== Recent Conversations (latest 15) ==")
        for cv in convs[:15]:
            who = cv.get("person_name") or "Unidentified visitor"
            lines.append(f"- {who} ({cv.get('turn_count',0)} turns): "
                         f"{(cv.get('summary') or '').strip()[:140]}")
        return "\n".join(lines)

    def _llm_answer(self, query: str, context: str) -> Optional[str]:
        """Call the injected LLM for a <=3-sentence strategic answer. Tolerant of
        the client's exact surface: prefers a public ``complete_text``; otherwise
        reuses the pooled ``_complete`` JSON helper; returns None when unavailable."""
        client = self._llm_client
        if client is None:
            return None
        system = (
            "You are the CEO's market-intelligence copilot for Rasaboom. Using ONLY the "
            "provided live data context, answer the CEO's question with a concise, strategic "
            "summary of AT MOST 3 sentences IN PERSIAN (فارسی). Be specific and quantitative "
            "(numbers may stay in digits). "
            "Output ONLY a single minified JSON object of the EXACT form "
            '{"answer":"<Persian text>"} — no preamble, no explanation, no markdown code '
            "fences, and nothing before or after the JSON.")
        user = f"[LIVE DATA CONTEXT]\n{context}\n\n[CEO QUESTION]\n{query}"
        try:
            if hasattr(client, "complete_text"):
                out = client.complete_text(system=system, user=user)  # type: ignore[attr-defined]
                return self._extract_answer(out) or ((out or "").strip() or None)
            if hasattr(client, "_complete"):
                messages = [{"role": "system", "content": system},
                            {"role": "user", "content": user}]
                # Persian is token-dense, so budget generously to avoid mid-word cuts.
                raw, _lat = client._complete(messages, max_tokens=1200, temperature=0.3)
                return self._extract_answer(raw)
        except Exception as exc:
            logger.warning("copilot LLM call failed: %s", exc)
            return None
        return None

    @staticmethod
    def _extract_answer(raw: Optional[str]) -> Optional[str]:
        """Pull the answer text out of whatever the model returned: clean JSON,
        fenced JSON, JSON behind a prose preamble, or a truncated/loosely-escaped
        object. Returns None if nothing usable, so the caller can fall back."""
        if not raw:
            return None
        s = str(raw).strip()
        # strip a leading/trailing markdown code fence
        s = re.sub(r"^```[a-zA-Z]*\s*", "", s)
        s = re.sub(r"\s*```$", "", s).strip()
        # 1) the whole thing is clean JSON
        try:
            obj = json.loads(s)
            if isinstance(obj, dict) and str(obj.get("answer", "")).strip():
                return str(obj["answer"]).strip()
        except Exception:
            pass
        # 2) a {...} object that mentions "answer" embedded in surrounding prose
        m = re.search(r'\{[^{}]*"answer"[^{}]*\}', s, re.S)
        if m:
            try:
                obj = json.loads(m.group(0))
                if isinstance(obj, dict) and str(obj.get("answer", "")).strip():
                    return str(obj["answer"]).strip()
            except Exception:
                pass
        # 3) regex the answer value directly (tolerates bad escaping / truncation)
        m = re.search(r'"answer"\s*:\s*"(.*?)"\s*[,}]', s, re.S)
        if m and m.group(1).strip():
            return m.group(1).strip()
        m = re.search(r'"answer"\s*:\s*"(.+)', s, re.S)          # truncated, never closed
        if m:
            tail = m.group(1).strip().rstrip("`").rstrip('"').strip()
            if tail:
                return tail
        # 4) last resort: drop a "... json ...:" preamble and any fences/braces
        s2 = re.sub(r'(?is)^.*?json[^:\n]*:\s*', "", s).strip().strip("`").strip()
        if s2 and not s2.lstrip().startswith("{"):
            return s2
        return None

    # profile images
    async def _profile_image(self, request):
        """Serve a person's profile photo (/profiles/<person_id>.jpg), resolved to
        their best stored reference image; 404 shows initials. Admin-gated, since
        these are stored face photos — unlike /codes/ images, which the public
        guest page needs."""
        if not self._require_admin(request):
            return web.json_response({"error": "unauthorized"}, status=401)
        fname = request.match_info.get("fname", "")
        pid = os.path.splitext(os.path.basename(fname))[0]
        path = None
        try:
            path = self.identity.best_reference_path(pid)
        except Exception as exc:
            logger.debug("profile image lookup failed for %s: %s", pid, exc)
        if not path or not os.path.exists(path):
            return web.json_response({"error": "not_found"}, status=404)
        return web.FileResponse(path)

    # static (optional)
    async def _index(self, request):
        return web.FileResponse(self._static_file)
