"""In-process Omnarr 1.1.0 stand-in for the routes this integration calls."""

from __future__ import annotations

import asyncio

from aiohttp import web


class FakeOmnarr:
    """Just enough of Omnarr to exercise auth, search, and requests."""

    def __init__(self, *, prefix: str = "", username: str = "ha-bridge", password: str = "secret") -> None:
        self.prefix = prefix.rstrip("/")
        self.username = username
        self.password = password
        self.login_calls = 0
        self.calls: list[dict] = []
        self.login_status: int | None = None
        self.session_revoked = False
        self.token: str | None = None
        self.health_body = {"ok": True, "version": "1.1.0"}
        self.requests_body: dict = {"requests": [], "pending": 0, "screens": []}
        self.wanted_body: dict = {"items": [], "retry_days": 7}
        self.activity_body: dict = {}
        self.search_body: dict = {"total": 0, "offset": 0, "items": [], "facets": {}}
        self.post_body: dict = {"ok": True, "id": 1}
        self.cover_bytes = b"\xff\xd8\xff\xd9"
        self.cover_type = "image/jpeg"
        self.cover_status = 200
        self.rate_limit_paths: set[str] = set()
        self.hold_login = False
        self.login_started = asyncio.Event()
        self.release_login = asyncio.Event()
        self.base = ""
        self._runner: web.AppRunner | None = None

    async def start(self) -> FakeOmnarr:
        app = web.Application()
        app.router.add_route("*", "/{tail:.*}", self._handle)
        self._runner = web.AppRunner(app)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        self.base = f"http://127.0.0.1:{port}{self.prefix}"
        return self

    async def stop(self) -> None:
        if not self.release_login.is_set():
            self.release_login.set()
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None

    def _authorized(self, request: web.Request) -> bool:
        if self.session_revoked or not self.token:
            return False
        return request.cookies.get("omnarr_session") == self.token

    async def _handle(self, request: web.Request) -> web.Response:
        path = request.path
        if self.prefix:
            if path != self.prefix and not path.startswith(self.prefix + "/"):
                return web.json_response({"detail": "not found"}, status=404)
            api_path = path[len(self.prefix) :] or "/"
        else:
            api_path = path

        body = None
        if request.method in {"POST", "PUT", "PATCH"} and request.can_read_body:
            try:
                body = await request.json()
            except Exception:
                body = None
        self.calls.append(
            {
                "method": request.method,
                "path": path,
                "api": api_path,
                "cookie": request.headers.get("Cookie"),
                "query": dict(request.query),
                "json": body,
            }
        )

        if api_path in self.rate_limit_paths:
            return web.json_response({"detail": "Too many attempts; wait 5 minutes"}, status=429)
        if api_path == "/api/health":
            return web.json_response(self.health_body)
        if api_path == "/api/auth/login":
            return await self._login(body)
        if not self._authorized(request):
            return web.json_response({"error": "login required"}, status=401)
        if api_path == "/api/search":
            return web.json_response(self.search_body)
        if api_path == "/api/requests":
            return web.json_response(self.requests_body)
        if api_path == "/api/wanted" and request.method == "GET":
            return web.json_response(self.wanted_body)
        if api_path == "/api/activity":
            return web.json_response(self.activity_body)
        if api_path.startswith("/api/cover/"):
            if self.cover_status != 200:
                return web.Response(status=self.cover_status, headers={"Location": "http://127.0.0.1/secret"})
            return web.Response(body=self.cover_bytes, content_type=self.cover_type)
        if request.method == "POST" and api_path in {
            "/api/request/screen",
            "/api/request/game",
            "/api/request/book/download",
            "/api/wanted",
        }:
            return web.json_response(self.post_body)
        return web.json_response({"detail": "not found"}, status=404)

    async def _login(self, body: dict | None) -> web.Response:
        self.login_calls += 1
        if self.hold_login:
            self.hold_login = False
            self.login_started.set()
            await self.release_login.wait()
        if self.login_status:
            return web.json_response({"detail": "login failed"}, status=self.login_status)
        if (body or {}).get("username") != self.username or (body or {}).get("password") != self.password:
            return web.json_response({"detail": "Wrong username or password"}, status=401)
        self.token = f"sess-{self.login_calls}"
        self.session_revoked = False
        response = web.json_response({"ok": True})
        response.set_cookie(
            "omnarr_session",
            self.token,
            max_age=90 * 86400,
            httponly=True,
            samesite="Lax",
            path=f"{self.prefix}/" if self.prefix else "/",
        )
        return response
