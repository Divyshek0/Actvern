"""Local workflow tests, also exercised on PostgreSQL in CI."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent))
from test_gateway import GatewayTests

# Reuse the isolated SQLite/PostgreSQL fixture, but avoid repeating its base tests.
class LocalManagementTests(GatewayTests):
    def test_policy_preview_is_read_only_and_cannot_weaken_floor(self):
        first=self.act("customer.read",key="policy-read-1").json()
        audit_count=len(self.audit())
        preview=self.client.post("/api/policies/preview",headers=self.admin,json={"rules":{"customer.read":"deny"}})
        self.assertEqual(preview.status_code,200,preview.text)
        self.assertEqual(preview.json()["changed"],1)
        self.assertEqual(preview.json()["executed_tools"],0)
        self.assertEqual(len(self.audit()),audit_count)
        self.assertEqual(self.act("customer.read",key="policy-read-2").json()["status"],"executed")
        self.assertEqual(preview.json()["requests"][0]["request_id"],first["id"])
        self.assertEqual(self.client.put("/api/policies",headers=self.admin,json={"expected_version":1,"rules":{"customer.delete":"allow"}}).status_code,422)
        self.assertEqual(self.client.put("/api/policies",headers=self.admin,json={"expected_version":1,"rules":{"customer.update":"allow"}}).status_code,422)
    def test_policy_change_scoped_and_conflicting_write_rejected(self):
        old=self.act("customer.update",key="policy-held-01",status="inactive").json()
        b_id,b_admin,b_agent_id,b_agent=self.make_workspace("Independent")
        published=self.client.put("/api/policies",headers=self.admin,json={"expected_version":1,"rules":{"customer.read":"deny"}})
        self.assertEqual(published.status_code,200,published.text)
        self.assertEqual(published.json()["version"],2)
        self.assertEqual(self.act("customer.read",key="policy-after01").json()["status"],"denied")
        self.assertEqual(self.act("customer.read",key="policy-other01",headers=b_agent).json()["status"],"executed")
        self.assertEqual(self.client.put("/api/policies",headers=self.admin,json={"expected_version":1,"rules":{}}).status_code,409)
        result=self.client.post("/api/approvals/"+old["id"],headers=self.admin,json={"approve":True}).json()
        self.assertEqual(result["status"],"denied")
        self.assertEqual([r["version"] for r in self.client.get("/api/policies/history",headers=self.admin).json()],[2,1])
    def test_tighten_read_to_hold_and_resolve(self):
        p=self.client.put("/api/policies",headers=self.admin,json={"expected_version":1,"rules":{"customer.read":"approval_required"}})
        self.assertEqual(p.status_code,200)
        r=self.act("customer.read",key="hold-read-001").json()
        self.assertEqual(r["status"],"pending")
        done=self.client.post("/api/approvals/"+r["id"],headers=self.admin,json={"approve":True}).json()
        self.assertEqual(done["status"],"executed")
        self.assertEqual(done["result"]["name"],"Example Customer")
    def test_local_workspace_recovery_preserves_data_and_revokes_old_admin(self):
        before=self.act("customer.read",key="recover-read01").json()
        self.assertEqual(self.client.get("/api/workspaces",headers=self.admin).status_code,403)
        workspaces=self.client.get("/api/workspaces",headers=self.bootstrap).json()
        self.assertEqual(workspaces[0]["id"],self.workspace_id)
        r=self.client.post("/api/workspaces/"+self.workspace_id+"/recover",headers=self.bootstrap)
        self.assertEqual(r.status_code,200,r.text)
        new_admin={"Authorization":"Bearer "+r.json()["admin_token"]}
        self.assertEqual(self.client.get("/api/requests",headers=self.admin).status_code,401)
        self.assertEqual(self.client.get("/api/requests",headers=new_admin).json()[0]["id"],before["id"])
        self.assertEqual(self.act("customer.read",key="recover-read02").json()["status"],"executed")
    def test_rotate_token_invalidates_old_held_request(self):
        held=self.act("customer.update",key="rotate-held01",status="inactive").json()
        rotated=self.client.post("/api/agents/"+self.agent_id+"/rotate",headers=self.admin,json={"ttl_seconds":3600})
        self.assertEqual(rotated.status_code,200,rotated.text)
        new={"Authorization":"Bearer "+rotated.json()["token"]}
        self.assertEqual(self.act("customer.read",key="rotate-old-001").status_code,401)
        self.assertEqual(self.act("customer.read",key="rotate-new-001",headers=new).json()["status"],"executed")
        self.assertEqual(self.client.post("/api/approvals/"+held["id"],headers=self.admin,json={"approve":True}).json()["status"],"denied")
        self.assertEqual(self.client.get("/api/actions/"+held["id"],headers=new).json()["status"],"denied")
        _,b_admin,_,b_agent=self.make_workspace("Workspace B")
        self.assertEqual(self.client.get("/api/actions/"+held["id"],headers=b_agent).status_code,404)
        self.assertEqual(self.client.post("/api/agents/"+self.agent_id+"/rotate",headers=b_admin,json={}).status_code,404)
        self.client.post("/api/agents/"+self.agent_id+"/revoke",headers=self.admin)
        self.assertEqual(self.client.post("/api/agents/"+self.agent_id+"/rotate",headers=self.admin,json={}).status_code,409)
    def test_sdk_uses_loopback_and_preserves_idempotency_key(self):
        import httpx
        from sdk.actvern_client import ActvernClient
        token=self.agent["Authorization"][7:]
        def transport(request):
            response=self.client.request(request.method,request.url.path,headers=dict(request.headers),content=request.content)
            return httpx.Response(response.status_code,content=response.content,headers={"content-type":"application/json"})
        with ActvernClient(token,transport=httpx.MockTransport(transport)) as sdk:
            a=sdk.request("customer.read",customer_id="demo-001",request_key="sdk-read-001")
            b=sdk.request("customer.read",customer_id="demo-001",request_key="sdk-read-001")
            self.assertEqual(a["id"],b["id"])
            self.assertEqual(sdk.status(a["id"])["status"],"executed")
        with self.assertRaises(ValueError):ActvernClient(token,"https://example.com")

# unittest discovery will otherwise pick up the imported base test case and inherited tests.
del GatewayTests

def load_tests(loader, suite, pattern):
    import unittest
    names=[n for n in LocalManagementTests.__dict__ if n.startswith("test_")]
    return unittest.TestSuite(LocalManagementTests(n) for n in names)
