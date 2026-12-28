"""Live loopback tests. Every profile and operator decision is a disposable fixture."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import secrets
import socket
import sys
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import httpx
import uvicorn

from scripts.local_app import dashboard_assets, launch, running
from scripts.local_profile import LocalError, profile, profile_path
from sdk.actvern_client import ActvernClient


def auth(token):
    return {"Authorization": "Bearer " + token}


def connect(session):
    return httpx.Client(base_url=session.origin, trust_env=False, headers={"Origin": session.origin})


def pair(client, session):
    response = client.post("/api/local/pair", headers=auth(session.code))
    return auth(response.raise_for_status().json()["admin"])


class LocalTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name).resolve() / "profile"
        self.secret = secrets.token_urlsafe(32)

    def saved(self, initialize=False):
        return running(self.folder, initialize=initialize, secret=self.secret)

    def test_disposable_and_explicit_configuration(self):
        with patch.dict(os.environ, {"ACP_DATABASE_URL": "invalid://unused",
                                   "ACTVERN_MODEL_NAME": "disabled", "ACTVERN_MODEL_API_KEY": "unused",
                                   "ACTVERN_OIDC_ISSUER": "invalid"}), running() as session, connect(session) as client:
            path = Path(session.app.state.store.engine.url.database)
            self.assertTrue(path.is_file())
            self.assertEqual(client.get("/api/config").json(), {"model_enabled": False, "oidc": None})
            self.assertEqual(client.get("/health").json()["mode"], "synthetic-demo")
            self.assertEqual(client.get("/api/workspace").status_code, 403)
            admin = pair(client, session)
            self.assertFalse(client.get("/api/workspace", headers=admin).json().get("files_enabled"))
            self.assertEqual(client.post("/api/local/stop").status_code, 403)
            self.assertFalse(session.stop.is_set())
            self.assertEqual(client.post("/api/local/stop", headers=admin).status_code, 200)
            self.assertTrue(session.stop.is_set())
        self.assertFalse(path.parent.exists())
        with self.assertRaises(httpx.ConnectError):
            with connect(session) as client:
                client.get("/health")

    def test_restart_and_gateway(self):
        with self.saved(True) as session, connect(session) as client:
            admin = pair(client, session)
            key = client.get("/api/audit/evidence/key", headers=admin).raise_for_status().json()
            token = client.post("/api/agents", headers=admin, json={
                "name": "test", "grants": ["customer.update","customer.delete"]}).raise_for_status().json()["token"]
            with ActvernClient(token, session.origin) as sdk:
                self.assertEqual(sdk.request("customer.delete", customer_id="demo-001")["status"], "denied")
                handle = sdk.prepare("customer.update", customer_id="demo-001", next_status="inactive")
                pending = sdk.submit(handle)
                self.assertEqual(pending["status"], "pending")
            self.assertEqual(client.post("/api/local/stop", headers=auth(token)).status_code, 403)
            self.assertEqual(client.post("/api/workspaces", headers=auth(self.secret)).status_code, 403)
        for path in self.folder.iterdir():
            data = path.read_bytes()
            for value in (self.secret, token, admin["Authorization"][7:], session.code):
                self.assertNotIn(value.encode(), data)
        with self.saved() as session, connect(session) as client:
            current = pair(client, session)
            self.assertEqual(client.get("/api/workspace", headers=admin).status_code, 401)
            self.assertEqual(client.get("/api/audit/evidence/key", headers=current).json(), key)
            with ActvernClient(token, session.origin) as sdk:
                self.assertEqual(sdk.reconcile(handle)["status"], "pending")
                endpoint = "/api/approvals/" + pending["id"]
                response = client.post(endpoint, headers=current, json={"approve": True})
                self.assertEqual(response.raise_for_status().json()["status"], "executed")
                self.assertEqual(sdk.submit(handle)["id"], pending["id"])
            events = client.get("/api/audit", headers=current).json()
            self.assertEqual(sum(e["event"] == "approval.granted" for e in events), 1)
            self.assertIn("workspace.admin_recovered", [e["event"] for e in events])

    def test_saved_guardrails(self):
        with self.saved(True):
            with self.assertRaisesRegex(LocalError, "lock"), self.saved():
                self.fail()
        with self.assertRaises(FileExistsError), self.saved(True):
            self.fail()
        with self.assertRaises(LocalError), running(self.folder, secret=secrets.token_urlsafe(32)):
            self.fail()
        with sqlite3.connect(self.folder / "local.db") as db:
            db.execute("UPDATE alembic_version SET version_num='unknown'")
        db.close()
        with self.assertRaisesRegex(RuntimeError, "schema version"), self.saved():
            self.fail()

    def test_pair_once_under_contention(self):
        with running() as session, connect(session) as client:
            def attempt(_):
                return client.post("/api/local/pair", headers=auth(session.code)).status_code
            with ThreadPoolExecutor(max_workers=5) as pool:
                self.assertEqual(sorted(pool.map(attempt, range(5))), [200,403,403,403,403])

    def test_expired(self):
        with running() as session, connect(session) as client:
            session.deadline = 0
            self.assertEqual(client.post("/api/local/pair", headers=auth(session.code)).status_code, 403)
            self.assertFalse(session.paired.is_set())

    def test_loopback_host_origin_and_routes(self):
        with running() as session, connect(session) as client:
            port = int(session.origin.rsplit(":", 1)[1])
            with socket.create_connection(("127.0.0.1", port), timeout=3) as sock:
                sock.sendall(f"GET /health HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nHost: evil.invalid\r\n\r\n".encode())
                self.assertIn(sock.recv(256).split()[1], (b"400", b"403"))
            for host in ("localhost", "127.0.0.1", "127.0.0.1:1", f"evil.invalid:{port}",
                         f"127.0.0.1:{port}@evil.invalid", f"127.0.0.1.:{port}"):
                self.assertEqual(client.get("/health", headers={"Host": host,
                                 "X-Forwarded-Host": session.origin[7:]}).status_code, 403)
            with httpx.Client(base_url=session.origin, trust_env=False) as raw:
                for extra in ([], [("Origin", "null")], [("Origin", "https://127.0.0.1")],
                              [("Origin", "http://127.0.0.1:1")], [("Origin", session.origin)]*2,
                              [("Origin", session.origin), ("Sec-Fetch-Site", "cross-site")],
                              [("Origin", session.origin), ("Authorization", "Bearer other")]):
                    response = raw.post("/api/local/pair", headers=list(auth(session.code).items()) + extra)
                    self.assertEqual(response.status_code, 403)
                    self.assertNotIn("access-control-allow-origin", response.headers)
            self.assertEqual(session.attempts, 5)
            admin = pair(client, session)
            for path in ("/", "/docs", "/demo", "/openapi.json", "/assets/example.map",
                         "/assets/%2e%2e/local.db", "/api/workspaces/x/recover", "/api//workspaces",
                         "/api/oidc/exchange", "/api/%2e%2e/local"):
                self.assertEqual(client.get(path, headers=admin).status_code, 403, path)
            self.assertEqual(client.get("/api/nonexistent").status_code, 404)
            self.assertEqual(client.post("/api/local/stop", headers={**admin, "Origin": "null"}).status_code, 403)
            self.assertFalse(session.stop.is_set())

    def test_limit_wrong_codes_and_oversize(self):
        with running() as session, connect(session) as client:
            result = client.post("/api/local/pair", headers=auth(session.code), content=b"x"*65537)
            self.assertEqual(result.status_code, 413)
            for _ in range(5):
                self.assertEqual(client.post("/api/local/pair", headers=auth("wrong")).status_code, 403)
            self.assertEqual(client.post("/api/local/pair", headers=auth(session.code)).status_code, 403)
            self.assertFalse(session.paired.is_set())

    def test_incomplete_migration_does_not_resume(self):
        with patch("scripts.local_profile.command.upgrade", side_effect=RuntimeError("fixture")):
            with self.assertRaises(RuntimeError), self.saved(True):
                self.fail()
        with self.assertRaisesRegex(LocalError, "incomplete"), self.saved():
            self.fail()
        self.assertFalse((self.folder / "local.db").exists())

    def test_startup_and_interrupt_release(self):
        with patch("scripts.local_app.httpx.Client.get", side_effect=OSError("probe")):
            with self.assertRaises(OSError), self.saved(True):
                self.fail()
        with self.assertRaises(KeyboardInterrupt), self.saved() as session:
            raise KeyboardInterrupt
        with self.saved() as session, connect(session) as client:
            self.assertEqual(client.get("/health").status_code, 200)

    def test_foreign_profile_and_unknown_files(self):
        self.folder.mkdir(mode=0o700)
        foreign = self.folder / "foreign"
        foreign.write_bytes(b"untouched")
        with self.assertRaises(LocalError), self.saved():
            self.fail()
        self.assertEqual(foreign.read_bytes(), b"untouched")
        with self.assertRaises(LocalError), profile(Path("relative"), initialize=True, secret=self.secret):
            self.fail()

    def test_asset_preflight(self):
        self.folder.mkdir()
        with patch("scripts.local_app.WEB", self.folder):
            with self.assertRaises(LocalError):
                dashboard_assets()
            (self.folder / "index.html").write_text('<meta name="actvern-local"><script src="/assets/test.js"></script>')
            with self.assertRaises(LocalError):
                dashboard_assets()

    def test_platform_paths_without_opening_them(self):
        for platform, variable in (("win32", "LOCALAPPDATA"), ("linux", "XDG_DATA_HOME")):
            with patch.object(sys, "platform", platform), patch.dict(os.environ, {variable: str(self.folder)}):
                self.assertEqual(profile_path(), self.folder / "Actvern-Local-v1")
        with patch.object(sys, "platform", "darwin"), patch.object(Path, "home", return_value=self.folder):
            self.assertEqual(profile_path(), self.folder / "Library/Application Support/Actvern-Local-v1")

    def test_origin_required_for_operator_and_agent_exception(self):
        with running() as session, connect(session) as ui, httpx.Client(
                base_url=session.origin, trust_env=False) as raw:
            admin = pair(ui, session)
            registration = {"name": "fixture", "grants": ["customer.update", "system.time"]}
            agent = ui.post("/api/agents", headers=admin, json=registration).raise_for_status().json()
            token = agent["token"]
            with ActvernClient(token, session.origin) as sdk:
                pending = sdk.request("customer.update", customer_id="demo-001", next_status="inactive")
                endpoint = "/api/approvals/" + pending["id"]
                action = sdk.prepare("system.time")
                for extra in ([], [("Origin", "null")], [("Origin", session.origin)]*2,
                              [("Origin", "http://example.invalid")], [("Referer", session.origin + "/local")]):
                    for path, body in (("/api/local/stop", {}), ("/api/agents", registration),
                                       (endpoint, {"approve": True})):
                        res = raw.post(path, headers=list(admin.items()) + extra, json=body)
                        self.assertEqual(res.status_code, 403, path)
                    if extra:
                        res = raw.post("/api/actions", headers=list(auth(token).items()) + extra, json=action.payload)
                        self.assertEqual(res.status_code, 403)
                for extra in ({"Cookie": "test=1"}, {"Sec-Fetch-Mode": "cors"}, {"Content-Type": "text/plain"}):
                    res = raw.post("/api/actions", headers={**auth(token), **extra}, json=action.payload)
                    self.assertEqual(res.status_code, 403)
                self.assertEqual(raw.post("/api/actions", json=action.payload).status_code, 403)
                self.assertEqual(raw.post("/api/actions", headers=auth("invalid"), json=action.payload).status_code, 401)
                self.assertIsNone(sdk.reconcile(action))
                self.assertEqual(sdk.submit(action)["status"], "executed")
                self.assertEqual(sdk.status(pending["id"])["status"], "pending")
                self.assertFalse(session.stop.is_set())
                self.assertEqual(len(ui.get("/api/agents", headers=admin).json()), 1)
                self.assertEqual(ui.post(endpoint, headers=admin, json={"approve": False}).json()["status"], "denied")
                with self.assertRaises(httpx.HTTPStatusError) as caught:
                    sdk.chat("synthetic")
                self.assertEqual(caught.exception.response.status_code, 503)

    def test_actual_listener_and_cli_guard(self):
        actual = uvicorn.Server.serve
        addresses = []

        async def inspect(server, sockets):
            addresses.extend(sock.getsockname() for sock in sockets)
            await actual(server, sockets=sockets)

        with patch.object(uvicorn.Server, "serve", inspect), running() as session:
            self.assertEqual(addresses, [("127.0.0.1", int(session.origin.rsplit(":", 1)[1]))])
        with patch("scripts.local_app.dashboard_assets", return_value=set()), patch.object(
                sys.stdout, "isatty", return_value=False), patch("scripts.local_app.running") as start:
            with self.assertRaisesRegex(LocalError, "interactive"):
                launch(None)
            start.assert_not_called()

    def test_saved_pause_blocks_pending_after_reopen(self):
        with self.saved(True) as session, connect(session) as ui:
            admin = pair(ui, session)
            registration = {"name": "test", "grants": ["customer.update", "file.create"]}
            agent = ui.post("/api/agents", headers=admin, json=registration).raise_for_status().json()
            with ActvernClient(agent["token"], session.origin) as sdk:
                self.assertEqual(sdk.request("file.create", tool_args={
                    "name": "fixture.txt", "content": "test"})["status"], "denied")
                pending = sdk.request("customer.update", customer_id="demo-001", next_status="inactive")
                self.assertEqual(pending["status"], "pending")
            runtime = ui.get("/api/runtime", headers=admin).json()
            ui.put("/api/runtime", headers=admin, json={"expected_version": runtime["version"],
                   "paused": True, "chat_limit": 2, "action_limit": 10}).raise_for_status()
        with self.saved() as session, connect(session) as ui:
            admin = pair(ui, session)
            self.assertTrue(ui.get("/api/runtime", headers=admin).json()["paused"])
            response = ui.post("/api/approvals/" + pending["id"], headers=admin, json={"approve": True})
            self.assertEqual(response.raise_for_status().json()["status"], "denied")
            events = ui.get("/api/audit", headers=admin).json()
            self.assertFalse(any(e["event"] == "tool.executed" for e in events))

    def test_profile_hardlink_and_missing_table(self):
        with self.saved(True):
            pass
        db = self.folder / "local.db"
        with sqlite3.connect(db) as con:
            con.execute("DROP TABLE audit_events")
        con.close()
        with self.assertRaisesRegex(LocalError, "Incomplete local schema"), self.saved():
            self.fail()
        (self.folder.parent / "alias.db").hardlink_to(db)
        with self.assertRaisesRegex(LocalError, "Unexpected profile entry"), self.saved():
            self.fail()
