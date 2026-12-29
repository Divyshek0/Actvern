"""Durable filesystem boundary, using two independent gateway connection pools."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from threading import Barrier, Event
from unittest.mock import patch
import os
import secrets
import tempfile
import time
import unittest
import uuid

from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import Connection, make_url
from sqlalchemy.exc import OperationalError

from app.file_demo import FileDemo
from app.main import create_app
from app.store import make_engine
from scripts.file_demo import bootstrap, local_sdk


class FileClaims(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        db = str(folder / "claims.db")
        pg = os.environ.get("ACTVERN_TEST_POSTGRES_URL")
        if pg:
            engine = make_engine(pg)
            schema = "claims_" + uuid.uuid4().hex
            with engine.begin() as con:
                con.execute(text("CREATE SCHEMA " + schema))

            def cleanup():
                with engine.begin() as con:
                    con.execute(text("DROP SCHEMA " + schema + " CASCADE"))
                engine.dispose()

            self.addCleanup(cleanup)
            db = make_url(pg).update_query_dict({"options": "-csearch_path=" + schema}).render_as_string(hide_password=False)
        root = secrets.token_urlsafe(32)
        ws, self.admin, token = bootstrap(db, root)
        self.auth = {"Authorization": "Bearer " + token}
        files = FileDemo.provision(ws, folder)
        self.path = files.root / "fixture.txt"
        self.now = int(time.time())
        self.db, self.root = db, root
        self.servers = self.enterContext(ExitStack())
        self.clients = [self.servers.enter_context(TestClient(create_app(db, root, files=files, clock=lambda: self.now)))
                        for _ in range(2)]
        self.sdk = [self.enterContext(local_sdk(api, token)) for api in self.clients]
        self.handle = self.sdk[0].prepare("file.create", tool_args={"name": self.path.name, "content": "test"})

    def approve(self, rid, index=0):
        return self.clients[index].post("/api/approvals/" + rid, headers=self.admin, json={"approve": True})

    def pause(self, paused=True):
        api = self.clients[1]
        version = api.get("/api/runtime", headers=self.admin).raise_for_status().json()["version"]
        api.put("/api/runtime", headers=self.admin, json={"paused": paused, "expected_version": version,
                "action_limit": 100, "chat_limit": 10}).raise_for_status()

    def events(self, rid):
        rows = self.clients[1].get("/api/audit", headers=self.admin).raise_for_status().json()
        return [e["event"] for e in reversed(rows) if e["request_id"] == rid]

    def test_live_owner_peer_and_local_drain(self):
        rid = self.sdk[0].submit(self.handle)["id"]
        url = "/api/recovery/" + rid
        entered, release = Event(), Event()
        original = FileDemo.run

        def block(files, action, args):
            entered.set()
            if not release.wait(12):
                raise AssertionError("stalled handler")
            return original(files, action, args)

        owner, peer = self.clients
        with patch.object(FileDemo, "run", block), ThreadPoolExecutor(1) as pool:
            job = pool.submit(self.approve, rid)
            try:
                self.assertTrue(entered.wait(5))
                live = owner.get(url, headers=self.admin).raise_for_status().json()
                self.assertEqual(live["activity"], "in_flight")
                remote = peer.get(url, headers=self.admin).raise_for_status().json()
                self.assertEqual(remote["activity"], "unconfirmed")
                self.assertEqual(live["attempt"], remote["attempt"])
                self.assertEqual(live["owner"], remote["owner"])
                self.pause()
                for api, count in ((owner, 1), (peer, 0)):
                    drain = api.get("/api/recovery/drain", headers=self.admin).raise_for_status().json()
                    self.assertTrue(drain["paused"])
                    self.assertEqual(drain["active_here"], count)
                    self.assertEqual(drain["worker"] == live["owner"], bool(count))
                body = {"expected_seq": live["seq"], "reason": "reviewed_unresolved"}
                self.assertEqual(owner.post(url, headers=self.admin, json=body).status_code, 409)
                # A peer may record only an inconclusive observation. It cannot fence the owner.
                self.assertEqual(peer.post(url, headers=self.admin, json=body).status_code, 200)
            finally:
                release.set()
            self.assertEqual(job.result().json()["status"], "executed")
        self.assertEqual(self.path.read_bytes(), b"test")
        self.assertEqual(self.events(rid)[-2:], ["recovery.observed", "tool.executed"])
        self.assertEqual(peer.post(url, headers=self.admin, json=body).status_code, 409)
        self.assertEqual(owner.get("/api/recovery/drain", headers=self.admin).json()["active_here"], 0)

    def test_recovery_privacy_scope_and_concurrent_annotations(self):
        rid = self.sdk[0].submit(self.handle)["id"]
        url = "/api/recovery/" + rid
        api = self.clients[0]
        with patch.object(FileDemo, "run", side_effect=TimeoutError("sensitive-fixture")):
            original = self.approve(rid).json()
        before = self.events(rid)
        detail = api.get(url, headers=self.admin).raise_for_status().json()
        self.assertEqual(detail["activity"], "returned")
        self.assertTrue(detail["attempt"])
        self.assertFalse(detail["can_retire"])
        body = {"expected_seq": detail["seq"], "reason": "reviewed_unresolved"}
        _, other_admin, _ = bootstrap(self.db, self.root)
        for headers, status in ((self.auth, 401), (other_admin, 404)):
            self.assertEqual(api.get(url, headers=headers).status_code, status)
            self.assertEqual(api.post(url, headers=headers, json=body).status_code, status)
        for extra in ({"notes": "sensitive-fixture"}, {"reason": "executed"}, {"expected_seq": True}):
            rejected = api.post(url, headers=self.admin, json=body | extra)
            self.assertEqual(rejected.status_code, 422)
            self.assertNotIn("sensitive-fixture", rejected.text)
        self.assertEqual(self.events(rid), before)
        with patch.object(FileDemo, "run", side_effect=AssertionError("redispatch")), ThreadPoolExecutor(2) as pool:
            def observe(client):
                return client.post(url, headers=self.admin, json=body).status_code
            self.assertEqual(sorted(pool.map(observe, self.clients)), [200, 409])
            self.assertEqual(observe(api), 409)
            self.assertEqual(self.sdk[0].submit(self.handle), original)
        self.assertEqual(self.events(rid), before + ["recovery.observed"])
        updated = api.get(url, headers=self.admin).json()
        self.assertEqual(updated["observations"][0]["reason"], body["reason"])
        for data in (updated, api.get("/api/audit/evidence", headers=self.admin).json()):
            for value in ("fixture.txt", "sensitive-fixture", self.handle.request_key, self.auth["Authorization"][7:]):
                self.assertNotIn(value, str(data))

    def test_legacy_unknown_has_no_inferred_owner(self):
        from app.main import audit

        def legacy(con, workspace, rid, event, actor, details, at):
            audit(con, workspace, rid, event, actor,
                  {k: v for k, v in details.items() if k not in {"attempt", "owner"}}, at)

        rid = self.sdk[0].submit(self.handle)["id"]
        with patch("app.main.audit", legacy), patch.object(FileDemo, "run", side_effect=TimeoutError()):
            self.assertEqual(self.approve(rid).json()["status"], "outcome_unknown")
        self.pause()
        with TestClient(create_app(self.db, self.root)) as reviewer:
            result = reviewer.get("/api/recovery/"+rid, headers=self.admin).raise_for_status().json()
            self.assertIsNone(result["attempt"])
            self.assertEqual(result["activity"], "unconfirmed")
            self.assertFalse(result["can_retire"])

    def test_offline_retirement_is_only_an_attestation(self):
        rid = self.sdk[0].submit(self.handle)["id"]
        url = "/api/recovery/" + rid
        with patch.object(FileDemo, "run", side_effect=TimeoutError()):
            self.approve(rid)
        live = self.clients[0]
        before = live.get(url, headers=self.admin).raise_for_status().json()
        body = {"expected_seq": before["seq"], "reason": "provision_retired",
                "runtime_version": before["drain"]["version"], "offline_confirmed": True}
        self.assertEqual(live.post(url, headers=self.admin, json=body).status_code, 409)
        self.pause()
        body["runtime_version"] += 1
        self.assertEqual(live.post(url, headers=self.admin, json=body).status_code, 409)
        self.servers.close()
        with TestClient(create_app(self.db, self.root)) as offline:
            self.assertTrue(offline.get(url, headers=self.admin).json()["can_retire"])
            for extra in ({"runtime_version": 1}, {"offline_confirmed": False}):
                self.assertEqual(offline.post(url, headers=self.admin, json=body | extra).status_code, 409)
            response = offline.post(url, headers=self.admin, json=body).raise_for_status().json()
            self.assertEqual(response["status"], "outcome_unknown")
            self.assertEqual(response["observations"][0]["reason"], "provision_retired")
            self.assertFalse(response["can_retire"])
            self.assertFalse(self.path.exists())

    def test_observe_claim_and_pause_during_io(self):
        original = FileDemo.run
        for action, held in (("file.create", True), ("file.list", False), ("file.read", False), ("file.read", True)):
            with self.subTest(action=action, held=held):
                if action == "file.read" and held:
                    self.clients[0].put("/api/policies", headers=self.admin, json={
                        "expected_version": 1, "rules": {action: "approval_required"}}).raise_for_status()
                handle = self.handle if action == "file.create" else self.sdk[0].prepare(
                    action, tool_args={"name": self.path.name} if action == "file.read" else None)
                rid = self.sdk[0].submit(handle)["id"] if held else None
                entered, release = Event(), Event()

                def block(files, name, args):
                    entered.set()
                    if not release.wait(12):
                        raise AssertionError("handler blocked on the database")
                    return original(files, name, args)

                with patch.object(FileDemo, "run", block), ThreadPoolExecutor(2) as pool:
                    run = pool.submit(self.approve, rid) if held else pool.submit(self.sdk[0].submit, handle)
                    try:
                        self.assertTrue(entered.wait(5))
                        record = pool.submit(self.sdk[1].reconcile, handle).result(timeout=4)
                        self.assertEqual(record["status"], "outcome_unknown")
                        self.assertIsNone(record["result"])
                        self.assertEqual(self.sdk[1].submit(handle), record)
                        self.assertEqual(self.sdk[1].status(record["id"]), record)
                        self.assertEqual(self.approve(record["id"], 1).status_code, 409)
                        if action == "file.create":
                            self.assertFalse(self.path.exists())
                        pool.submit(self.pause).result(timeout=4)
                        self.assertFalse(run.done())
                    finally:
                        release.set()
                    result = run.result().json() if held else run.result()
                self.assertEqual(result["status"], "executed")
                self.assertEqual(self.events(result["id"]), ["policy.evaluated"] +
                                 (["approval.granted"] if held else []) + ["tool.claimed", "tool.executed"])
                self.pause(False)

    def test_same_key_and_approval_races(self):
        barrier = Barrier(2)
        original = FileDemo.run
        calls = []

        def count(files, action, args):
            calls.append(action)
            return original(files, action, args)

        def submit(i):
            barrier.wait(10)
            return self.sdk[i].submit(handle)["id"]

        def approve(i):
            barrier.wait(10)
            return self.approve(ids[0], i).status_code

        with patch.object(FileDemo, "run", count), ThreadPoolExecutor(2) as pool:
            for handle in (self.sdk[0].prepare("file.list"), self.handle):
                ids = list(pool.map(submit, range(2)))
                self.assertEqual(ids[0], ids[1])
            self.assertEqual(sorted(pool.map(approve, range(2))), [200, 409])
        self.assertEqual(calls, ["file.list", "file.create"])
        self.assertEqual(self.path.read_bytes(), b"test")
        self.assertEqual(self.events(ids[0]).count("tool.claimed"), 1)
        runtime = self.clients[0].get("/api/runtime", headers=self.admin).json()
        self.assertEqual(runtime["actions_used"], 2)

    def test_before_claim(self):
        with patch.object(FileDemo, "run", side_effect=AssertionError("unauthorized dispatch")):
            for change in ("pause", "expiry", "policy", "revoke"):
                held = self.sdk[0].request("file.create", tool_args=self.handle.payload["tool_args"])
                api = self.clients[1]
                if change == "pause":
                    self.pause()
                elif change == "expiry":
                    self.now += 301
                elif change == "policy":
                    api.put("/api/policies", headers=self.admin, json={
                        "expected_version": 1, "rules": {"file.read": "deny"}}).raise_for_status()
                else:
                    api.post("/api/agents/" + held["agent_id"] + "/revoke", headers=self.admin).raise_for_status()
                self.assertEqual(self.approve(held["id"]).json()["status"], "denied")
                self.assertEqual(self.events(held["id"]), ["policy.evaluated", "approval.denied"])
                if change == "pause":
                    self.pause(False)
        self.assertFalse(self.path.exists())

    def test_expiry_while_recording_claim_rolls_back(self):
        from app.main import audit

        rid = self.sdk[0].submit(self.handle)["id"]

        def advance(*args):
            audit(*args)
            if args[3] == "tool.claimed":
                self.now += 301

        with patch("app.main.audit", advance), patch.object(FileDemo, "run") as handler:
            self.assertEqual(self.approve(rid).status_code, 409)
            handler.assert_not_called()
        self.assertEqual(self.events(rid), ["policy.evaluated"])
        self.assertEqual(self.approve(rid).json()["status"], "denied")
        self.assertFalse(self.path.exists())

    def test_commit_faults(self):
        original_commit = Connection.commit
        original_run = FileDemo.run
        for action in ("file.list", "file.create"):
            for stage, lost in ((1, False), (1, True), (2, False), (2, True)):
                with self.subTest(action=action, stage=stage, lost=lost):
                    path = self.path.with_name(f"case{stage}{int(lost)}.txt")
                    create = action == "file.create"
                    handle = self.sdk[0].prepare(action, tool_args={"name": path.name, "content": "test"} if create else None)
                    rid = self.sdk[0].submit(handle)["id"] if create else None
                    calls, commits = [], []

                    def inject(con):
                        commits.append(1)
                        if len(commits) != stage:
                            return original_commit(con)
                        if lost:
                            original_commit(con)
                        raise OperationalError("fault", {}, Exception("synthetic"))

                    def count(files, name, args):
                        calls.append(name)
                        return original_run(files, name, args)

                    with patch.object(Connection, "commit", inject), patch.object(FileDemo, "run", count):
                        if create:
                            response = self.approve(rid)
                        else:
                            response = self.clients[0].post("/api/actions", json=handle.payload,
                                                           headers=self.auth)
                        self.assertEqual(response.status_code, 503)
                    self.assertEqual(calls, [action] if stage == 2 else [])
                    self.assertEqual(self.clients[0].get("/api/recovery/drain", headers=self.admin)
                                     .raise_for_status().json()["active_here"], 0)
                    self.assertEqual(path.exists(), create and stage == 2)
                    record = self.sdk[1].reconcile(handle)
                    if stage == 1 and not lost:
                        self.assertEqual(record["status"] if record else None, "pending" if create else None)
                        continue
                    expected = "executed" if stage == 2 and lost else "outcome_unknown"
                    self.assertEqual(record["status"], expected)
                    with patch.object(FileDemo, "run", side_effect=AssertionError("redispatch")):
                        self.assertEqual(self.sdk[1].submit(handle), record)
                        self.assertEqual(self.approve(record["id"], 1).status_code, 409)
