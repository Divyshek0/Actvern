import tempfile
import unittest
from pathlib import Path
from fastapi.testclient import TestClient
from app.main import create_app

ADMIN = "test-admin-token-32-characters-long"

class GatewayTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.client = TestClient(create_app(str(Path(self.tmp.name) / "test.sqlite3"), ADMIN))
        self.admin = {"Authorization": "Bearer " + ADMIN}
        response = self.client.post("/api/agents", headers=self.admin, json={
            "name":"Test agent","grants":["customer.read","customer.update","customer.delete"]})
        self.assertEqual(response.status_code, 201)
        self.agent_id = response.json()["id"]
        self.agent = {"Authorization":"Bearer "+response.json()["token"]}
    def tearDown(self):
        self.client.close()
        self.tmp.cleanup()
    def act(self, action, key="request-0001", status=None, headers=None):
        payload = {"action":action,"request_key":key,"customer_id":"demo-001"}
        if status is not None: payload["next_status"]=status
        return self.client.post("/api/actions",headers=self.agent if headers is None else headers,json=payload)
    def audit(self):
        return self.client.get("/api/audit",headers=self.admin).json()
    def read_status(self, key):
        return self.act("customer.read", key).json()["result"]["status"]
    def test_read_executes(self):
        r=self.act("customer.read").json()
        self.assertEqual(r["status"],"executed")
        self.assertEqual(r["result"]["name"],"Example Customer")
    def test_update_not_executed_until_admin_approves(self):
        pending=self.act("customer.update", status="inactive").json()
        self.assertEqual(pending["status"],"pending")
        self.assertEqual(self.read_status("request-read1"),"active")
        self.assertEqual(self.client.post("/api/approvals/"+pending["id"],headers=self.agent,json={"approve":True}).status_code,403)
        approved=self.client.post("/api/approvals/"+pending["id"],headers=self.admin,json={"approve":True})
        self.assertEqual(approved.json()["status"],"executed")
        self.assertEqual(self.read_status("request-read2"),"inactive")
        self.assertEqual(self.client.post("/api/approvals/"+pending["id"],headers=self.admin,json={"approve":True}).status_code,409)
    def test_delete_never_executes(self):
        r=self.act("customer.delete").json()
        self.assertEqual(r["status"],"denied")
        self.assertIsNone(r["result"])
        self.assertFalse(any(e["request_id"]==r["id"] and e["event"]=="tool.executed" for e in self.audit()))
    def test_idempotency_and_conflict(self):
        x=self.act("customer.read").json()
        self.assertEqual(x["id"],self.act("customer.read").json()["id"])
        self.assertEqual(self.act("customer.delete").status_code,409)
        self.assertEqual(sum(e["request_id"]==x["id"] and e["event"]=="tool.executed" for e in self.audit()),1)
    def test_revocation_invalidates_pending(self):
        r=self.act("customer.update",status="inactive").json()
        self.assertEqual(self.client.post("/api/agents/"+self.agent_id+"/revoke",headers=self.admin).status_code,200)
        self.assertEqual(self.act("customer.read","request-read3").status_code,401)
        result=self.client.post("/api/approvals/"+r["id"],headers=self.admin,json={"approve":True})
        self.assertEqual(result.json()["status"],"denied")
        self.assertFalse(any(e["request_id"]==r["id"] and e["event"]=="tool.executed" for e in self.audit()))
    def test_rejection_never_executes(self):
        r=self.act("customer.update",status="inactive").json()
        self.assertEqual(self.client.post("/api/approvals/"+r["id"],headers=self.admin,json={"approve":False}).json()["status"],"denied")
        self.assertEqual(self.read_status("request-read4"),"active")
    def test_invalid_auth_and_payload(self):
        self.assertEqual(self.act("customer.read",headers={}).status_code,401)
        self.assertEqual(self.client.get("/api/audit",headers=self.agent).status_code,403)
        self.assertEqual(self.act("customer.update").status_code,422)
        self.assertEqual(self.act("customer.read",status="active").status_code,422)
    def test_ungranted_action_denied(self):
        r=self.client.post("/api/agents",headers=self.admin,json={"name":"No grants","grants":[]})
        result=self.act("customer.read",headers={"Authorization":"Bearer "+r.json()["token"]}).json()
        self.assertEqual(result["status"],"denied")
    def test_index_and_health(self):
        self.assertEqual(self.client.get("/health").json()["mode"],"synthetic-demo")
        self.assertIn("Actvern",self.client.get("/").text)

if __name__=="__main__":
    unittest.main()
