import json
from pathlib import Path
import tempfile
import sqlite3
from contextlib import closing
from sqlalchemy.exc import OperationalError
from scripts.backup_local import backup
import unittest
from unittest.mock import Mock, patch
from sqlalchemy import text
from fastapi.testclient import TestClient

from app.main import create_app
from scripts.trust_lab import bearer, migrate, run
from scripts.restore_local import restore
from scripts.fake_connector import ConnectorDrill, FakeConnector


class LabTests(unittest.TestCase):
    def test_walkthrough_and_safe_failures(self):
        report = run()
        self.assertTrue(report["passed"],report)
        self.assertEqual(report["timeout_recovery"]["dispatch_count"],1)
        for target in ("migrate","restore"):
            with patch("scripts.trust_lab."+target,side_effect=RuntimeError("private-canary")):
                report = run()
                self.assertFalse(report["passed"])
                self.assertIn("remedy",report["checks"][-1])
                self.assertNotIn("private-canary",json.dumps(report))

    def test_interrupted_migration_refuses_start_and_preserves_snapshot(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder)/"active.db"
            snapshot = db.with_name("snapshot.db")
            migrate(db)
            backup(db,snapshot)
            with closing(sqlite3.connect(db)) as con:
                con.execute("UPDATE alembic_version SET version_num='0004_runtime_controls'")
                con.commit()
            # Revision 0005 already added this column. A partial retry must fail.
            with self.assertRaises(OperationalError):
                migrate(db)
            root = "synthetic-migration-bootstrap-only-000"
            with self.assertRaisesRegex(RuntimeError,"migration"):
                create_app(str(db),root)
            with self.assertRaises(ValueError):
                restore(db,db.with_name("invalid.db"))
            self.assertFalse(db.with_name("invalid.db").exists())
            with TestClient(create_app(str(snapshot),root,initialize=False)) as client:
                self.assertEqual(client.get("/health").status_code,200)
            self.assertTrue(run(snapshot=snapshot)["passed"])

    def test_fake_validation_and_failed_reconciliation(self):
        row = dict(id="demo",action="customer.update",customer_id="demo-001",
                   next_status="inactive",decision="approval_required",status="executed")
        connector = FakeConnector()
        lookup = Mock()
        drill = ConnectorDrill(lookup,connector)
        for invalid in ({"id":"other"},{"action":"customer.delete"},{"status":"denied"},
                        {"next_status":"bad"},{"decision":"allow"},{"tool_args":{"private":1}}):
            lookup.return_value = {**row,**invalid}
            self.assertEqual(drill.dispatch("demo"),"blocked")
        self.assertEqual(connector.calls,0)
        lookup.return_value = row
        self.assertEqual(drill.dispatch("demo"),"uncertain")
        connector.effects.clear()
        self.assertEqual(drill.reconcile("demo"),"uncertain")
        lookup.return_value = {**row,"next_status":"active"}
        self.assertEqual(drill.dispatch("demo"),"blocked")
        self.assertEqual(connector.calls,1)

    def test_canaries_and_incompatible_saved_data(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        db = Path(temp.name)/"lab.db"
        migrate(db)
        root = "private-canary-bootstrap-synthetic-00001"
        model = Mock()
        model.complete.return_value = {"content":"OK"}
        app = create_app(str(db),root,initialize=False,model_adapter=model)
        with TestClient(app) as client:
            ws = client.post("/api/workspaces",headers=bearer(root),json={"name":"A"}).json()
            admin = bearer(ws["admin_token"])
            agent = client.post("/api/agents",headers=admin,json={"name":"A","grants":["math.calculate"]}).json()
            auth = bearer(agent["token"])
            client.post("/api/chat",headers=auth,json={"prompt":"canary-prompt"}).raise_for_status()
            payload = {"request_key":"canary-key","action":"math.calculate",
                       "tool_args":{"operation":"add","left":82376192,"right":5}}
            row = client.post("/api/actions",headers=auth,json=payload).raise_for_status().json()
            client.put("/api/policies/cases/"+row["id"],headers=admin,json={"expected":"allow"}).raise_for_status()
            bad = client.post("/api/actions",headers=auth,json={**payload,"canary-field":"canary-value"})
            self.assertEqual(bad.status_code,422)
            surfaces = [bad.text]+[client.get("/api/audit"+suffix,headers=admin).raise_for_status().text
                                    for suffix in ("","/search","/evidence")]
            for value in (root,ws["admin_token"],agent["token"],"canary-","82376192","82376197"):
                for surface in surfaces:
                    self.assertNotIn(value,surface)
            with app.state.store.engine.begin() as con:
                con.execute(text("UPDATE workspace_policies SET rules=:rules"),{"rules":'{"customer.update":"allow"}'})
        with self.assertRaisesRegex(RuntimeError,"Incompatible workspace policy"):
            create_app(str(db),root,initialize=False)
        engine = app.state.store.engine
        try:
            with engine.begin() as con:
                con.execute(text("UPDATE workspace_policies SET rules='{}'"))
                con.execute(text("UPDATE requests SET tool_args='{}'"))
        finally:
            engine.dispose()
        with self.assertRaisesRegex(RuntimeError,"Incompatible saved case"):
            create_app(str(db),root,initialize=False)
        report = run(snapshot=db)
        self.assertFalse(report["passed"])
        self.assertNotIn(str(db),json.dumps(report))
        destination = db.with_name("new.db")
        with self.assertRaisesRegex(RuntimeError,"Incompatible saved case"):
            restore(db,destination)
        self.assertFalse(destination.exists())
