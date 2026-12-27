"""Regression tests for local perimeter, failure handling and recovery."""
import asyncio
import sqlite3
import tempfile
import unittest
from pathlib import Path
from contextlib import closing
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError
from sqlalchemy import text

from app.main import create_app
from app.request_guard import MAX_BODY_BYTES, RequestGuard
from scripts.backup_local import backup
from scripts.restore_local import restore

BOOT = "test-bootstrap-credential-at-least-32"

class ReliabilityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "active.sqlite3"
        self.app = create_app(str(self.db), BOOT)
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.root = {"Authorization": "Bearer " + BOOT}
    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.temp.cleanup()

    def test_host_and_cross_origin_fail_closed(self):
        for headers in ({"Host":"evil.example"}, {"Host":"localhost.evil.example"},
                        {"Origin":"https://evil.example"}, {"Origin":"null"},
                        {"Origin":"https://testserver"}, {"Origin":"http://testserver:1234"}):
            r = self.client.post("/api/workspaces", headers={**self.root, **headers}, json={"name":"Bad"})
            self.assertIn(r.status_code, (400,403))
        self.assertEqual(self.client.get("/api/workspaces",headers=self.root).json(),[])
        self.assertEqual(self.client.get("/health",headers={"Origin":"http://testserver"}).status_code,200)
        self.assertEqual(self.client.get("/health",headers={"Host":"[::1]:8000"}).status_code,200)

    def test_oversize_and_validation_redaction(self):
        r = self.client.post("/api/workspaces", headers=self.root, content=b"x"*(MAX_BODY_BYTES+1))
        self.assertEqual(r.status_code,413)
        secret = "sensitive-input-never-echo"
        r = self.client.post("/api/workspaces",headers=self.root,json={"name":"OK","unknown":secret})
        self.assertEqual(r.status_code,422)
        self.assertNotIn(secret,r.text)
        self.assertEqual(self.client.get("/api/workspaces",headers=self.root).json(),[])

    def test_chunked_oversize_never_reaches_application(self):
        async def scenario():
            seen = []
            async def inner(*args):
                self.fail("Application must not see oversized input")
            guard = RequestGuard(inner, ["localhost"])
            messages = iter([{"type":"http.request","body":b"x"*MAX_BODY_BYTES,"more_body":True},
                             {"type":"http.request","body":b"x","more_body":False}])
            async def receive(): return next(messages)
            async def send(message): seen.append(message)
            await guard({"type":"http","scheme":"http","headers":[(b"host",b"localhost")]},receive,send)
            self.assertEqual(seen[0]["status"],413)
        asyncio.run(scenario())

    def test_health_and_safe_database_failure(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.headers["cache-control"],"no-store")
        self.assertEqual(response.headers["x-frame-options"],"DENY")
        self.assertEqual(response.headers["x-content-type-options"],"nosniff")
        with patch.object(self.app.state.store.engine,"connect",
                          side_effect=OperationalError("private-sql",{},Exception("private-db-secret"))):
            for path in ("/health","/api/workspaces"):
                r = self.client.get(path,headers=self.root)
                self.assertEqual(r.status_code,503)
                self.assertNotIn("private-",r.text)
                self.assertEqual(r.headers["retry-after"],"5")
        self.assertEqual(self.client.get("/health").status_code,200)

    def test_approval_requires_explicit_boolean(self):
        ws = self.client.post("/api/workspaces",headers=self.root,json={"name":"A"}).json()
        admin = {"Authorization":"Bearer "+ws["admin_token"]}
        agent = self.client.post("/api/agents",headers=admin,json={"name":"A","grants":["customer.update"]}).json()
        action = self.client.post("/api/actions",headers={"Authorization":"Bearer "+agent["token"]},
                                  json={"request_key":"explicit-approve","action":"customer.update",
                                        "customer_id":"demo-001","next_status":"inactive"}).json()
        for value in ("true",1,"yes"):
            self.assertEqual(self.client.post("/api/approvals/"+action["id"],headers=admin,json={"approve":value}).status_code,422)
        self.assertEqual(self.client.post("/api/approvals/"+action["id"],headers=admin,json={"approve":True}).json()["status"],"executed")

    def test_recover_to_new_database_preserves_records(self):
        ws = self.client.post("/api/workspaces",headers=self.root,json={"name":"Before backup"}).json()
        admin={"Authorization":"Bearer "+ws["admin_token"]}
        agent=self.client.post("/api/agents",headers=admin,json={"name":"Old agent","grants":["customer.update"]}).json()
        agent_headers={"Authorization":"Bearer "+agent["token"]}
        pending=self.client.post("/api/actions",headers=agent_headers,json={"request_key":"recover-pending","action":"customer.update","customer_id":"demo-001","next_status":"inactive"}).json()
        self.assertEqual(pending["status"],"pending")
        with self.app.state.store.engine.begin() as con:
            con.execute(text("CREATE TABLE alembic_version(version_num VARCHAR(32) NOT NULL)"))
            con.execute(text("INSERT INTO alembic_version VALUES ('0004_runtime_controls')"))
        source = Path(self.temp.name)/"snapshot.sqlite3"
        destination = Path(self.temp.name)/"recovered.sqlite3"
        backup(self.db,source)
        self.client.post("/api/workspaces",headers=self.root,json={"name":"After backup"})
        restore(source,destination)
        with TestClient(create_app(str(destination),BOOT,initialize=False)) as recovered:
            self.assertEqual([w["id"] for w in recovered.get("/api/workspaces",headers=self.root).json()],[ws["id"]])
            self.assertEqual(recovered.get("/api/requests",headers=admin).status_code,401)
            self.assertEqual(recovered.get("/api/actions/"+pending["id"],headers=agent_headers).status_code,401)
            fresh=recovered.post("/api/workspaces/"+ws["id"]+"/recover",headers=self.root).json()
            fresh_admin={"Authorization":"Bearer "+fresh["admin_token"]}
            self.assertEqual(recovered.get("/api/requests",headers=fresh_admin).json()[0]["status"],"denied")
            self.assertTrue(recovered.get("/api/runtime",headers=fresh_admin).json()["paused"])
            self.assertTrue(any(e["event"]=="workspace.snapshot_recovered" for e in recovered.get("/api/audit",headers=fresh_admin).json()))
        self.assertEqual(len(self.client.get("/api/workspaces",headers=self.root).json()),2)
        with self.assertRaises(FileExistsError):restore(source,destination)
        with self.assertRaises(FileExistsError):restore(source,self.db)
        invalid = Path(self.temp.name)/"invalid.sqlite3"
        with closing(sqlite3.connect(invalid)) as con:
            con.execute("CREATE TABLE unrelated (id INTEGER)")
        with self.assertRaises(ValueError):restore(invalid,Path(self.temp.name)/"should-not-exist.sqlite3")
