import tempfile
import unittest
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from sqlalchemy import text
from sqlalchemy.engine import make_url
from app.store import make_engine
from pathlib import Path
from fastapi.testclient import TestClient
from app.main import create_app

ADMIN = "test-admin-token-32-characters-long"

class GatewayTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.clock=[1700000000]
        pg=os.environ.get("ACTVERN_TEST_POSTGRES_URL")
        self.pg_engine=None
        if pg:
            self.pg_engine=make_engine(pg)
            self.schema="actvern_test_"+uuid.uuid4().hex
            with self.pg_engine.begin() as connection:
                connection.execute(text("CREATE SCHEMA "+self.schema))
            url=make_url(pg).update_query_dict({"options":"-csearch_path="+self.schema})
            db=url.render_as_string(hide_password=False)
        else:
            db=str(Path(self.tmp.name)/"test.sqlite3")
        self.client=TestClient(create_app(db,ADMIN,clock=lambda:self.clock[0]))
        self.client.__enter__()
        self.bootstrap={"Authorization":"Bearer "+ADMIN}
        self.workspace_id,self.admin,self.agent_id,self.agent=self.make_workspace("Workspace A")
    def make_workspace(self,name):
        ws=self.client.post("/api/workspaces",headers=self.bootstrap,json={"name":name})
        self.assertEqual(ws.status_code,201,ws.text)
        admin={"Authorization":"Bearer "+ws.json()["admin_token"]}
        resp=self.client.post("/api/agents",headers=admin,json={"name":"Test agent",
            "grants":["customer.read","customer.update","customer.delete"]})
        self.assertEqual(resp.status_code,201,resp.text)
        return ws.json()["id"],admin,resp.json()["id"],{"Authorization":"Bearer "+resp.json()["token"]}
    def tearDown(self):
        self.client.__exit__(None,None,None)
        if self.pg_engine:
            with self.pg_engine.begin() as con:
                con.execute(text("DROP SCHEMA "+self.schema+" CASCADE"))
            self.pg_engine.dispose()
        self.tmp.cleanup()
    def act(self, action, key="request-0001", status=None, headers=None):
        payload = {"action":action,"request_key":key,"customer_id":"demo-001"}
        if status is not None: payload["next_status"]=status
        return self.client.post("/api/actions",headers=self.agent if headers is None else headers,json=payload)
    def audit(self):
        return self.client.get("/api/audit",headers=self.admin).json()
    def read_status(self, key):
        return self.act("customer.read", key).json()["result"]["status"]

    def test_review_inbox_survives_busy_history(self):
        pending = self.act("customer.update", status="inactive").json()
        for batch in range(2):
            self.clock[0] += 60
            for n in range(100):
                self.assertEqual(self.act("customer.read", f"history-{batch}-{n}").status_code, 200)
        recent = self.client.get("/api/requests", headers=self.admin).json()
        self.assertNotIn(pending["id"], [r["id"] for r in recent])
        review = self.client.get("/api/requests/review", headers=self.admin)
        self.assertEqual(review.status_code, 200)
        self.assertEqual(review.json()["rows"], [pending])
        self.assertEqual(review.json()["pending"], 1)

    def test_review_paging_is_scoped_and_stable(self):
        ids = sorted(self.act("customer.update", f"review-{n}", "inactive").json()["id"] for n in range(3))
        path = "/api/requests/review?limit=2"
        first = self.client.get(path, headers=self.admin).json()
        self.assertEqual([row["id"] for row in first["rows"]], ids[:2])
        self.assertEqual(first["next"], ids[1])
        self.client.post("/api/approvals/"+ids[1], headers=self.admin, json={"approve":False}).raise_for_status()
        after = path + "&after=" + ids[1]
        second = self.client.get(after, headers=self.admin).json()
        self.assertEqual([row["id"] for row in second["rows"]], ids[2:])
        self.assertIsNone(second["next"])
        self.assertEqual(second["pending"], 2)
        _, other, _, _ = self.make_workspace("Workspace B")
        self.assertEqual(self.client.get(path, headers=other).json()["rows"], [])
        self.assertEqual(self.client.get(after, headers=other).status_code, 404)
        self.assertEqual(self.client.get(path, headers=self.agent).status_code, 401)
        self.assertEqual(self.client.get("/api/requests/review?limit=101", headers=self.admin).status_code, 422)
    def test_read_executes(self):
        r=self.act("customer.read").json()
        self.assertEqual(r["status"],"executed")
        self.assertEqual(r["result"]["name"],"Example Customer")
    def test_update_not_executed_until_admin_approves(self):
        pending=self.act("customer.update", status="inactive").json()
        self.assertEqual(pending["status"],"pending")
        self.assertEqual(self.read_status("request-read1"),"active")
        self.assertEqual(self.client.post("/api/approvals/"+pending["id"],headers=self.agent,json={"approve":True}).status_code,401)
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
        self.assertEqual(self.client.get("/api/audit",headers=self.agent).status_code,401)
        self.assertEqual(self.act("customer.update").status_code,422)
        self.assertEqual(self.act("customer.read",status="active").status_code,422)
    def test_ungranted_action_denied(self):
        r=self.client.post("/api/agents",headers=self.admin,json={"name":"No grants","grants":[]})
        result=self.act("customer.read",headers={"Authorization":"Bearer "+r.json()["token"]}).json()
        self.assertEqual(result["status"],"denied")
    def test_index_and_health(self):
        self.assertEqual(self.client.get("/health").json()["mode"],"synthetic-demo")
        self.assertIn("Actvern",self.client.get("/").text)

    def test_workspace_isolation(self):
        b_id,b_admin,b_agent_id,b_agent=self.make_workspace("Workspace B")
        pending=self.act("customer.update",key="same-key-001",status="inactive").json()
        other=self.act("customer.read",key="same-key-001",headers=b_agent).json()
        self.assertNotEqual(pending["id"],other["id"])
        self.assertEqual(other["workspace_id"],b_id)
        self.assertEqual(self.client.get("/api/requests",headers=b_admin).json()[0]["id"],other["id"])
        self.assertEqual(self.client.post("/api/approvals/"+pending["id"],headers=b_admin,json={"approve":True}).status_code,404)
        self.assertEqual(self.client.post("/api/agents/"+self.agent_id+"/revoke",headers=b_admin).status_code,404)
        self.assertEqual(self.client.post("/api/approvals/"+pending["id"],headers=self.admin,json={"approve":True}).json()["status"],"executed")
        self.assertEqual(self.act("customer.read",key="new-key-0001",headers=b_agent).json()["result"]["status"],"active")
        self.assertEqual(self.read_status("new-key-0002"),"inactive")
        self.assertFalse(any(row["request_id"]==pending["id"] for row in self.client.get("/api/audit",headers=b_admin).json()))
    def test_bootstrap_separate_from_workspace_privilege(self):
        self.assertEqual(self.client.get("/api/audit",headers=self.bootstrap).status_code,401)
        self.assertEqual(self.client.post("/api/workspaces",headers=self.admin,json={"name":"Other"}).status_code,403)
        self.assertEqual(self.client.get("/api/workspace",headers=self.admin).json()["id"],self.workspace_id)
    def test_agent_expiry(self):
        r=self.client.post("/api/agents",headers=self.admin,json={"name":"short","grants":["customer.update"],"ttl_seconds":60})
        self.assertEqual(r.status_code,201)
        short={"Authorization":"Bearer "+r.json()["token"]}
        pending=self.act("customer.update",key="short-0001",status="inactive",headers=short).json()
        self.clock[0]+=60
        self.assertEqual(self.act("customer.update",key="short-0002",status="inactive",headers=short).status_code,401)
        denied=self.client.post("/api/approvals/"+pending["id"],headers=self.admin,json={"approve":True}).json()
        self.assertEqual(denied["status"],"denied")
        self.assertEqual(self.read_status("short-0003"),"active")
    def test_expired_approval_does_not_execute(self):
        pending=self.act("customer.update",status="inactive").json()
        self.clock[0]+=300
        denied=self.client.post("/api/approvals/"+pending["id"],headers=self.admin,json={"approve":True}).json()
        self.assertEqual(denied["status"],"denied")
        self.assertEqual(self.read_status("expiry-0001"),"active")
        self.assertTrue(any(e["request_id"]==pending["id"] and e["details"].get("reason")=="expired" for e in self.audit()))
    def test_admin_expiry(self):
        self.clock[0]+=86400
        self.assertEqual(self.client.get("/api/requests",headers=self.admin).status_code,401)
    def test_concurrent_duplicate_calls_execute_once(self):
        with ThreadPoolExecutor(max_workers=4) as executor:
            results=list(executor.map(lambda _: self.act("customer.read",key="concurrent-0001").json(), range(4)))
        self.assertEqual(len({r["id"] for r in results}),1)
        req=results[0]["id"]
        self.assertEqual(sum(e["request_id"]==req and e["event"]=="tool.executed" for e in self.audit()),1)
    def test_concurrent_approval_executes_once(self):
        pending=self.act("customer.update",status="inactive").json()
        def approve(_):
            return self.client.post("/api/approvals/"+pending["id"],headers=self.admin,json={"approve":True}).status_code
        with ThreadPoolExecutor(max_workers=2) as executor:
            statuses=sorted(executor.map(approve,range(2)))
        self.assertEqual(statuses,[200,409])
        self.assertEqual(sum(e["request_id"]==pending["id"] and e["event"]=="tool.executed" for e in self.audit()),1)


    def runtime(self,paused=False,action_limit=120,chat_limit=10,headers=None):
        headers=headers or self.admin
        state=self.client.get("/api/runtime",headers=headers).json()
        return self.client.put("/api/runtime",headers=headers,json={"expected_version":state["version"],
            "paused":paused,"action_limit":action_limit,"chat_limit":chat_limit})

    def test_workspace_quota_shared_and_idempotent(self):
        self.assertEqual(self.runtime(action_limit=2).status_code,200)
        first=self.act("customer.read","quota-read1")
        self.assertEqual(first.status_code,200)
        self.assertEqual(self.act("customer.read","quota-read1").json()["id"],first.json()["id"])
        other=self.client.post("/api/agents",headers=self.admin,json={"name":"Other agent","grants":["customer.read"]}).json()
        second={"Authorization":"Bearer "+other["token"]}
        self.assertEqual(self.act("customer.read","quota-read2",headers=second).status_code,200)
        denied=self.act("customer.read","quota-read3")
        self.assertEqual(denied.status_code,429)
        self.assertGreater(int(denied.headers["retry-after"]),0)
        self.assertEqual(self.client.get("/api/runtime",headers=self.admin).json()["actions_used"],2)
        self.clock[0]+=60
        self.assertEqual(self.act("customer.read","quota-read3").status_code,200)
        self.assertEqual(self.client.get("/api/runtime",headers=self.admin).json()["actions_used"],1)

    def test_pause_invalidates_approval_and_isolates_workspaces(self):
        pending=self.act("customer.update","pause-pending",status="inactive").json()
        _,admin_b,_,agent_b=self.make_workspace("Unaffected")
        self.assertEqual(self.runtime(paused=True).status_code,200)
        self.assertEqual(self.act("customer.read","pause-read").status_code,423)
        self.assertEqual(self.act("customer.read","beta-read",headers=agent_b).status_code,200)
        self.assertFalse(self.client.get("/api/runtime",headers=admin_b).json()["paused"])
        self.assertEqual(self.runtime(paused=False).status_code,200)
        denied=self.client.post("/api/approvals/"+pending["id"],headers=self.admin,json={"approve":True}).json()
        self.assertEqual(denied["status"],"denied")
        self.assertEqual(self.read_status("after-resume"),"active")
        self.assertTrue(any(e["event"]=="runtime.paused" for e in self.audit()))

    def test_concurrent_workspace_admissions_cannot_exceed_limit(self):
        self.assertEqual(self.runtime(action_limit=1).status_code,200)
        other=self.client.post("/api/agents",headers=self.admin,json={"name":"Racing agent","grants":["customer.read"]}).json()
        second={"Authorization":"Bearer "+other["token"]}
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda pair:self.act("customer.read",pair[0],headers=pair[1]).status_code,
                                  [("race-budget1",self.agent),("race-budget2",second)]))
        self.assertEqual(sorted(results),[200,429])

    def test_runtime_configuration_requires_admin_and_current_version(self):
        state=self.client.get("/api/runtime",headers=self.admin).json()
        body={"expected_version":state["version"],"paused":False,"action_limit":5,"chat_limit":2}
        self.assertEqual(self.client.put("/api/runtime",headers=self.agent,json=body).status_code,401)
        self.assertEqual(self.client.put("/api/runtime",headers=self.admin,json=body).status_code,200)
        self.assertEqual(self.client.put("/api/runtime",headers=self.admin,json=body).status_code,409)

if __name__=="__main__":
    unittest.main()
