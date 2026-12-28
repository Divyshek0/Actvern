"""Run one Actvern workspace in the foreground with a terminal-paired browser."""
import argparse
import asyncio
from contextlib import contextmanager
import getpass
import re
import secrets
import socket
import sys
import threading
import time
import warnings

from fastapi import Header, HTTPException
import httpx
from sqlalchemy import select
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import FileResponse, JSONResponse
import uvicorn

from app.main import create_app
from app.store import workspaces
from scripts.local_profile import LocalError, ROOT, profile, profile_path

HOST = "127.0.0.1"
WEB = ROOT / "frontend/dist"


def dashboard_assets():
    def regular(path):
        return (path.resolve() == path and path.is_file() and path.stat().st_nlink == 1)

    if not regular(WEB / "index.html"):
        raise LocalError("Build the dashboard with npm run build in frontend.")
    html = (WEB / "index.html").read_text(encoding="utf-8")
    paths = set(re.findall(r'(?:src|href)="(/assets/[\w.-]+\.(?:js|css))"', html))
    if ('name="actvern-local"' not in html or not any(p.endswith(".js") for p in paths)
            or not all(regular(WEB / p[1:]) for p in paths)):
        raise LocalError("Rebuild the current dashboard with npm run build in frontend.")
    return paths


async def operator(app, root, fresh):
    """Use the existing audited bootstrap API before opening the listener."""
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                 base_url="http://" + HOST, trust_env=False) as client:
        with app.state.store.engine.connect() as con:
            ids = con.execute(select(workspaces.c.id)).scalars().all()
        headers = {"Authorization": "Bearer " + root}
        if fresh and not ids:
            result = await client.post("/api/workspaces", headers=headers, json={"name": "Local lab"})
        elif not fresh and len(ids) == 1:
            result = await client.post(f"/api/workspaces/{ids[0]}/recover", headers=headers)
        else:
            raise LocalError("Expected a single local workspace. Check the profile offline.")
        return result.raise_for_status().json()["admin_token"]


class Session:
    def __init__(self, app, origin, admin, saved, assets):
        self.app = app
        self.origin = origin
        self.assets = assets
        self.code = secrets.token_hex(8)
        self.deadline = time.monotonic() + 120
        self.stop = threading.Event()
        self.paired = threading.Event()
        self.attempts = 5
        lock = threading.Lock()

        @app.get("/local", include_in_schema=False)
        def dashboard():
            return FileResponse(WEB / "index.html")

        @app.post("/api/local/pair")
        def pair(authorization: str = Header(default="")):
            with lock:
                if self.paired.is_set() or self.stop.is_set() or time.monotonic() >= self.deadline or not self.attempts:
                    raise HTTPException(403, "Invalid, expired or used code. Check the launcher.")
                self.attempts -= 1
                if not secrets.compare_digest(authorization.encode(), ("Bearer " + self.code).encode()):
                    raise HTTPException(403, "Incorrect code. Restart the launcher after five failures.")
                self.paired.set()
                return {"admin": admin, "saved": saved}

        @app.post("/api/local/stop")
        def stop(authorization: str = Header(default="")):
            if not secrets.compare_digest(authorization.encode(), ("Bearer " + admin).encode()):
                raise HTTPException(403, "Operator required")
            self.stop.set()
            return {"stopping": True}

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope["path"]
        headers = Headers(scope=scope)
        origins = headers.getlist("origin")
        # Only non-browser agent POSTs may omit Origin. The gateway verifies
        # the scoped bearer independently. No cookie or ambient authentication.
        agent_call = (scope["method"] == "POST" and path in {
            "/api/actions", "/api/actions/lookup", "/api/chat"
        } and headers.get("authorization", "").startswith("Bearer ")
            and headers.getlist("content-type") == ["application/json"]
            and "referer" not in headers and "cookie" not in headers
            and not any(name.startswith("sec-fetch-") for name in headers))
        if (headers.getlist("host") != [self.origin.removeprefix("http://")]
                or origins not in ([], [self.origin])
                or (scope["method"] not in {"GET", "HEAD"} and not origins and not agent_call)
                or len(headers.getlist("authorization")) > 1
                or headers.getlist("sec-fetch-site") not in ([], ["none"], ["same-origin"])):
            return await JSONResponse({"detail": "Invalid origin"}, 403)(scope, receive, send)
        public = path in ("/local", "/health", "/api/config", "/api/local/pair") or path in self.assets
        if (self.stop.is_set() or "//" in path or "\\" in path or ".." in path.split("/")
                or (not public and (not self.paired.is_set() or not path.startswith("/api/")
                                    or path.startswith(("/api/workspaces", "/api/oidc"))))):
            return await JSONResponse({"detail": "Unavailable"}, 403)(scope, receive, send)

        async def secure(message):
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["Content-Security-Policy"] = (
                    "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; "
                    "base-uri 'none'; object-src 'none'; form-action 'none'")
            await send(message)
        await self.app(scope, receive, secure)


@contextmanager
def running(folder=None, *, initialize=False, secret=None, assets=()):
    with profile(folder, initialize=initialize, secret=secret) as (db, root, ready), socket.socket() as sock:
        if sys.platform == "win32":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
        app = create_app(str(db), root, initialize=False, allowed_hosts=(HOST,))
        try:
            admin = asyncio.run(operator(app, root, folder is None or initialize))
            ready()
            session = Session(app, f"http://{HOST}:{port}", admin, folder is not None, assets)
            server = uvicorn.Server(uvicorn.Config(
                session, host=HOST, port=port, workers=1, access_log=False, log_level="warning",
                proxy_headers=False, ws="none", lifespan="on", limit_concurrency=32,
                timeout_graceful_shutdown=15, log_config=None if sys.stderr is None else uvicorn.config.LOGGING_CONFIG))
            def serve():
                # Keep socket cleanup independent of the process-wide asyncio policy.
                try:
                    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as loop:
                        loop.run(server.serve(sockets=[sock]))
                finally:
                    session.stop.set()
            thread = threading.Thread(target=serve)
            thread.start()
            try:
                for _ in range(200):
                    if server.started:
                        break
                    if not thread.is_alive():
                        raise LocalError("Server startup failed.")
                    time.sleep(.05)
                else:
                    raise LocalError("Server startup timed out.")
                with httpx.Client(trust_env=False) as client:
                    client.get(session.origin + "/health").raise_for_status()
                yield session
                if not thread.is_alive():
                    raise LocalError("Local service exited unexpectedly.")
            finally:
                server.should_exit = True
                thread.join()
        finally:
            app.state.store.close()


def launch(args):
    assets = dashboard_assets()
    if not sys.stdout.isatty() or not sys.stdin.isatty():
        raise LocalError("Use a private interactive terminal without redirection.")
    folder = secret = None
    if args.init or args.resume:
        folder = profile_path()
        print("Local profile", folder)
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            secret = getpass.getpass("Existing dedicated operator secret (hidden): ")
    with running(folder, initialize=args.init, secret=secret, assets=assets) as session:
        print("Saved profile" if folder else "Temporary workspace. Stopping discards its database.")
        print("Open", session.origin + "/local")
        print("Single-use pairing code (2 min)", session.code, flush=True)
        print("Keep this terminal open. Press Ctrl+C to stop.", flush=True)
        while not session.paired.is_set() and not session.stop.is_set():
            if time.monotonic() >= session.deadline:
                raise LocalError("Pairing expired. Restart to try again.")
            session.paired.wait(.25)
        # Periodic wakeups keep Ctrl+C responsive on older Windows Python.
        end = time.monotonic() + 86400
        while time.monotonic() < end and not session.stop.wait(.25):
            pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    choices = parser.add_mutually_exclusive_group()
    choices.add_argument("--init", action="store_true", help="Create a dedicated saved profile")
    choices.add_argument("--resume", action="store_true", help="Reopen the saved profile")
    try:
        launch(parser.parse_args())
    except KeyboardInterrupt:
        pass
    except LocalError as exc:
        parser.error(str(exc))
    except Exception:
        parser.error("Local startup or cleanup failed. Check profile, permissions, schema and dashboard build.")
    print("Actvern stopped.")


if __name__ == "__main__":
    main()
