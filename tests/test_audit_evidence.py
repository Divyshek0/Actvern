import copy
import json
import os
import tempfile
import unittest
import uuid
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import make_url
from app.audit_evidence import EvidenceSigner,verify_evidence
from app.main import create_app
from app.store import make_engine

BOOT="test-evidence-bootstrap-credential-32"

class AuditEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        pg=os.environ.get("ACTVERN_TEST_POSTGRES_URL")
        self.pg_engine=None
        if pg:
            self.pg_engine=make_engine(pg);self.schema="actvern_evidence_"+uuid.uuid4().hex
            with self.pg_engine.begin() as conn:conn.execute(text("CREATE SCHEMA "+self.schema))
            db=make_url(pg).update_query_dict({"options":"-csearch_path="+self.schema}).render_as_string(hide_password=False)
        else:db=str(Path(self.tmp.name)/"test.sqlite3")
        self.client=TestClient(create_app(db,BOOT))
        self.client.__enter__()
        self.root={"Authorization":"Bearer "+BOOT}
        self.workspace,self.admin,self.agent=self.make_workspace("Evidence A")
        self.other,self.other_admin,self.other_agent=self.make_workspace("Evidence B")
    def tearDown(self):
        self.client.__exit__(None,None,None)
        if self.pg_engine:
            with self.pg_engine.begin() as conn:conn.execute(text("DROP SCHEMA "+self.schema+" CASCADE"))
            self.pg_engine.dispose()
        self.tmp.cleanup()
    def make_workspace(self,name):
        ws=self.client.post("/api/workspaces",headers=self.root,json={"name":name}).json()
        admin={"Authorization":"Bearer "+ws["admin_token"]}
        agent=self.client.post("/api/agents",headers=admin,json={"name":"Evidence agent","grants":["system.time"]}).json()
        return ws["id"],admin,{"Authorization":"Bearer "+agent["token"]}
    def action(self,key,agent):
        return self.client.post("/api/actions",headers=agent,json={"request_key":key,"action":"system.time"}).json()["id"]

    def test_signature_pinned_and_scoped(self):
        request=self.action("evidence-001",self.agent)
        foreign=self.action("evidence-002",self.other_agent)
        key=self.client.get("/api/audit/evidence/key",headers=self.admin).json()
        r=self.client.get("/api/audit/evidence",headers=self.admin,params={"event":"tool.executed"})
        self.assertEqual(r.status_code,200)
        bundle=r.json();manifest=bundle["manifest"]
        self.assertTrue(verify_evidence(bundle,key["fingerprint"]))
        self.assertEqual(manifest["workspace_id"],self.workspace)
        self.assertEqual([r["request_id"] for r in manifest["events"]],[request])
        self.assertNotIn(foreign,json.dumps(bundle))
        self.assertNotIn(BOOT,json.dumps(bundle))
        self.assertNotIn(self.admin["Authorization"][7:],json.dumps(bundle))
        for actor in (self.root,self.agent):
            self.assertEqual(self.client.get("/api/audit/evidence",headers=actor).status_code,401)
            self.assertEqual(self.client.get("/api/audit/evidence/key",headers=actor).status_code,401)

        altered=copy.deepcopy(bundle);altered["manifest"]["events"][0]["event"]="forged"
        self.assertFalse(verify_evidence(altered,key["fingerprint"]))
        altered=copy.deepcopy(bundle);altered["manifest"]["workspace_id"]=self.other
        self.assertFalse(verify_evidence(altered,key["fingerprint"]))
        forged=EvidenceSigner("different-bootstrap-credential-123456").sign(manifest)
        self.assertFalse(verify_evidence(forged,key["fingerprint"]))
        self.assertEqual(EvidenceSigner(BOOT).identity,key)

    def test_paginated_signed_evidence_and_cli(self):
        for i in range(3):self.action("evidence-page-"+str(i),self.agent)
        key=self.client.get("/api/audit/evidence/key",headers=self.admin).json()["fingerprint"]
        bundle=self.client.get("/api/audit/evidence",headers=self.admin,params={"event":"tool.executed","limit":2}).json()
        manifest=bundle["manifest"]
        self.assertTrue(verify_evidence(bundle,key))
        self.assertEqual(manifest["event_count"],2)
        self.assertIsNotNone(manifest["next_before"])
        page=self.client.get("/api/audit/evidence",headers=self.admin,params={"event":"tool.executed","limit":2,
                    "snapshot":manifest["snapshot"],"before":manifest["next_before"]}).json()
        self.assertTrue(verify_evidence(page,key));self.assertEqual(page["manifest"]["event_count"],1)
        self.assertIsNone(page["manifest"]["next_before"])
        file=Path(self.tmp.name)/"bundle.json";file.write_text(json.dumps(bundle),encoding="utf-8")
        cmd=[sys.executable,"-m","scripts.verify_evidence",str(file),"--expected-fingerprint"]
        self.assertEqual(subprocess.run(cmd+[key],capture_output=True).returncode,0)
        self.assertNotEqual(subprocess.run(cmd+["0"*64],capture_output=True).returncode,0)
        # Ambiguous duplicate keys are rejected rather than trusting parser order.
        file.write_text('{"signature":"forged",'+json.dumps(bundle)[1:],encoding="utf-8")
        self.assertNotEqual(subprocess.run(cmd+[key],capture_output=True).returncode,0)
