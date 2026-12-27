import os
import uuid
import tempfile
import unittest
from pathlib import Path
from fastapi.testclient import TestClient
from app.main import create_app
from sqlalchemy import text
from sqlalchemy.engine import make_url
from app.store import make_engine

BOOT="test-agent-integration-bootstrap-credential"
class DiscoveryAuditTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        pg=os.environ.get("ACTVERN_TEST_POSTGRES_URL")
        self.pg_engine=None
        if pg:
            self.pg_engine=make_engine(pg)
            self.schema="actvern_discovery_"+uuid.uuid4().hex
            with self.pg_engine.begin() as con:con.execute(text("CREATE SCHEMA "+self.schema))
            db=make_url(pg).update_query_dict({"options":"-csearch_path="+self.schema}).render_as_string(hide_password=False)
        else:db=str(Path(self.tmp.name)/"test.sqlite3")
        self.client=TestClient(create_app(db,BOOT))
        self.client.__enter__()
        self.a,self.agent=self.create("A")
        self.b,self.other=self.create("B")
    def tearDown(self):
        self.client.__exit__(None,None,None)
        if self.pg_engine:
            with self.pg_engine.begin() as con:con.execute(text("DROP SCHEMA "+self.schema+" CASCADE"))
            self.pg_engine.dispose()
        self.tmp.cleanup()
    def create(self,name):
        ws=self.client.post("/api/workspaces",headers={"Authorization":"Bearer "+BOOT},json={"name":name}).json()
        admin={"Authorization":"Bearer "+ws["admin_token"]}
        agent=self.client.post("/api/agents",headers=admin,json={"name":name,"grants":["customer.read","customer.update","customer.delete"]}).json()
        return admin,{"Authorization":"Bearer "+agent["token"]}
    def read(self,key,agent):
        return self.client.post("/api/actions",headers=agent,json={"action":"customer.read","request_key":key,"customer_id":"demo-001"})
    def test_catalog_least_privilege_and_changes(self):
        r=self.client.get("/api/agent/tools",headers=self.agent)
        self.assertEqual(r.status_code,200)
        tools={t["name"]:t for t in r.json()["tools"]}
        self.assertEqual(set(tools),{"customer_read","customer_update"})
        self.assertEqual(tools["customer_update"]["decision"],"approval_required")
        self.assertIn("request_key",tools["customer_update"]["input_schema"]["required"])
        self.assertEqual(self.client.get("/api/agent/tools",headers=self.a).status_code,401)
        p=self.client.get("/api/policies",headers=self.a).json()
        self.client.put("/api/policies",headers=self.a,json={"expected_version":p["version"],"rules":{"customer.read":"deny"}})
        self.assertEqual([t["name"] for t in self.client.get("/api/agent/tools",headers=self.agent).json()["tools"]],["customer_update"])
        state=self.client.get("/api/runtime",headers=self.a).json()
        self.client.put("/api/runtime",headers=self.a,json={"expected_version":state["version"],"paused":True,"action_limit":120,"chat_limit":10})
        self.assertEqual(self.client.get("/api/agent/tools",headers=self.agent).json()["tools"],[])
        self.assertEqual(len(self.client.get("/api/agent/tools",headers=self.other).json()["tools"]),2)

    def test_audit_search_stable_and_workspace_scoped(self):
        ids=[self.read("audit-key-"+str(i),self.agent).json()["id"] for i in range(5)]
        other=self.read("foreign-audit-key",self.other).json()["id"]
        response=self.client.get("/api/audit/search",headers=self.a,params={"event":"tool.executed","limit":2}).json()
        seen=list(response["events"])
        self.assertEqual(len(seen),2)
        newest=self.read("new-audit-key",self.agent).json()["id"]
        while response["next_before"]:
            response=self.client.get("/api/audit/search",headers=self.a,params={"event":"tool.executed","limit":2,
                        "before":response["next_before"],"snapshot":response["snapshot"]}).json()
            seen.extend(response["events"])
        self.assertEqual({e["request_id"] for e in seen},set(ids))
        self.assertEqual(len({e["seq"] for e in seen}),5)
        self.assertNotIn(newest,{e["request_id"] for e in seen})
        self.assertEqual(self.client.get("/api/audit/search",headers=self.a,params={"request_id":other}).json()["events"],[])
        self.assertEqual(self.client.get("/api/audit/search",headers=self.agent).status_code,401)
        self.assertEqual(self.client.get("/api/audit/search",headers=self.a,params={"limit":201}).status_code,422)
