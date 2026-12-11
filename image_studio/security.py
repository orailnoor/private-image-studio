"""Authentication, Host/Origin checks and response headers."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import html
import time
from urllib.parse import urlsplit

from aiohttp import web

SESSION_COOKIE = "studio_session"
UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}
PUBLIC = {"/healthz", "/login"}
CSP = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
       "connect-src 'self'; font-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")


def login_page(error: str = "") -> str:
    err = f'<p class="e" role="alert">{html.escape(error)}</p>' if error else ""
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Sign in · Private Image Studio</title><style>
body{{margin:0;min-height:100vh;display:grid;place-items:center;background:#0f1115;color:#e8eaed;font:15px system-ui,sans-serif}}
form{{width:min(340px,90vw);background:#181b22;border:1px solid #2a2f3a;border-radius:14px;padding:26px}}
h1{{font-size:18px;margin:0 0 16px}} label{{display:block;font-size:13px;color:#9aa3b2;margin-bottom:6px}}
input{{width:100%;box-sizing:border-box;padding:10px 12px;border-radius:8px;border:1px solid #2a2f3a;background:#0f1115;color:inherit;font:inherit}}
input:focus-visible,button:focus-visible{{outline:2px solid #7c8cff;outline-offset:2px}}
button{{margin-top:14px;width:100%;padding:11px;border:0;border-radius:8px;background:#6366f1;color:#fff;font:600 15px system-ui;cursor:pointer}}
.e{{color:#ff8a8a;font-size:13px;margin:0 0 12px}}
</style></head><body><form method="post" action="/login"><h1>Private Image Studio</h1>{err}
<label for="t">Password</label><input id="t" name="token" type="password" autocomplete="current-password" autofocus required>
<button type="submit">Sign in</button></form></body></html>"""


class Limiter:
    """Allow a few wrong passwords per client, then lock that client out for a while."""

    def __init__(self, max_fail=8, window=300.0):
        self.max_fail, self.window, self.hits = max_fail, window, {}

    def locked(self, key, now):
        ts = [t for t in self.hits.get(key, ()) if now - t < self.window]
        if ts:
            self.hits[key] = ts
        else:
            self.hits.pop(key, None)
        return len(ts) >= self.max_fail

    def fail(self, key, now):
        if len(self.hits) > 2000:
            self.hits.clear()
        self.hits.setdefault(key, []).append(now)

    def clear(self, key):
        self.hits.pop(key, None)


class Security:
    def __init__(self, cfg):
        self.cfg = cfg
        self.token = cfg.token or ""
        self.expected = (hmac.new(self.token.encode(), b"private-image-studio-session-v1", hashlib.sha256).hexdigest()
                         if self.token else "")
        self.limiter = Limiter()
        self.hosts = {"127.0.0.1", "localhost", "::1", *cfg.allow_hosts}

    # ---- checks
    def authed(self, request) -> bool:
        if not self.token:
            return True
        auth = request.headers.get("Authorization", "")
        if auth.startswith("Bearer ") and hmac.compare_digest(auth[7:].strip().encode(), self.token.encode()):
            return True
        cookie = request.cookies.get(SESSION_COOKIE, "")
        return bool(cookie) and hmac.compare_digest(cookie.encode(), self.expected.encode())

    def _origin_ok(self, request) -> bool:
        origin = request.headers.get("Origin")
        if origin:
            parts = urlsplit(origin)
            return parts.netloc.lower() == request.host.lower() or (parts.hostname or "").lower() in self.cfg.allow_hosts
        return request.headers.get("Sec-Fetch-Site", "") != "cross-site"

    async def _guard(self, request, handler):
        if self.cfg.loopback:
            host = (urlsplit("//" + request.host).hostname or "").lower()
            if host not in self.hosts:       # blocks DNS-rebinding against a localhost-only server
                raise web.HTTPMisdirectedRequest(text="Unexpected Host header")
        if request.method in UNSAFE and not self._origin_ok(request):
            raise web.HTTPForbidden(text="Cross-site request blocked")
        if request.path in PUBLIC or self.authed(request):
            return await handler(request)
        if request.method == "GET" and request.path == "/":
            return web.Response(status=401, text=login_page(), content_type="text/html")
        return web.json_response({"error": "Authentication required"}, status=401)

    @staticmethod
    def _decorate(request, resp):
        h = resp.headers
        h["X-Content-Type-Options"] = "nosniff"
        h["X-Frame-Options"] = "DENY"
        h["Referrer-Policy"] = "no-referrer"
        h["Cross-Origin-Resource-Policy"] = "same-origin"
        h["Content-Security-Policy"] = CSP
        if request.path.startswith("/api/") or request.path in ("/login", "/logout"):
            h["Cache-Control"] = "no-store"
        elif request.path.startswith("/static/"):
            h.setdefault("Cache-Control", "no-cache")         # revalidate (cheap 304 via ETag) so updates show up

    @property
    def middleware(self):
        @web.middleware
        async def mw(request, handler):
            try:
                resp = await self._guard(request, handler)
            except web.HTTPException as e:
                self._decorate(request, e)
                raise
            self._decorate(request, resp)
            return resp
        return mw

    # ---- handlers
    async def login(self, request):
        if not self.token:
            raise web.HTTPSeeOther("/")
        key, now = request.remote or "?", time.monotonic()
        if self.limiter.locked(key, now):
            return web.Response(status=429, text=login_page("Too many wrong attempts. Try again in a few minutes."),
                                content_type="text/html")
        form = await request.post()
        if hmac.compare_digest(str(form.get("token", "")).encode(), self.token.encode()):
            self.limiter.clear(key)
            resp = web.HTTPSeeOther("/")
            resp.set_cookie(SESSION_COOKIE, self.expected, max_age=30 * 86400, httponly=True,
                            samesite="Strict", secure=request.secure, path="/")
            raise resp
        self.limiter.fail(key, now)
        await asyncio.sleep(0.4)
        return web.Response(status=401, text=login_page("Wrong password"), content_type="text/html")

    async def logout(self, request):
        resp = web.json_response({"ok": True})
        resp.del_cookie(SESSION_COOKIE, path="/")
        return resp
