"""Inject faults only into disposable test databases and transports."""
import json
import unittest
from unittest.mock import patch

import httpx
from sqlalchemy import event
from sqlalchemy.exc import DBAPIError, OperationalError
from fastapi.testclient import TestClient

import test_gateway as gateway
from app.main import create_app
from sdk.actvern_client import ActvernClient, OutcomeUnknown, retry_after


class FailurePaths(unittest.TestCase):
    setUp = gateway.GatewayTests.setUp
    tearDown = gateway.GatewayTests.tearDown
    make_workspace = gateway.GatewayTests.make_workspace
    act = gateway.GatewayTests.act
    audit = gateway.GatewayTests.audit

    def test_rollback_after_writes_and_recheck(self):
        engine = self.client.app.state.store.engine
        def inject(prefix, operation):
            def fail(con, cursor, statement, *args):
                if statement.lower().startswith(prefix):
                    raise OperationalError("private", {}, Exception("canary-fault"))
            event.listen(engine, "after_cursor_execute", fail)
            try:
                response = operation()
                self.assertEqual(response.status_code, 503)
                self.assertNotIn("canary", response.text)
            finally:
                event.remove(engine, "after_cursor_execute", fail)
        for prefix in ("update runtime_controls", "insert into requests", "insert into audit_events"):
            inject(prefix, lambda: self.act("customer.read"))
            self.assertEqual(self.client.get("/api/runtime", headers=self.admin).json()["actions_used"], 0)
            self.assertEqual(self.client.get("/api/requests", headers=self.admin).json(), [])
        held = self.act("customer.update", status="inactive").json()
        def approve():
            return self.client.post("/api/approvals/"+held["id"], headers=self.admin, json={"approve":True})
        with patch("app.main.evaluate", side_effect=OperationalError("private", {}, Exception())):
            self.assertEqual(approve().status_code, 503)
        for prefix in ("insert into audit_events", "update customers", "update requests"):
            inject(prefix, approve)
            self.assertEqual(self.client.get("/api/actions/"+held["id"],headers=self.agent).json()["status"],"pending")
            self.assertEqual(self.act("customer.read", "inspect-"+prefix).json()["result"]["status"],"active")
        self.assertEqual(approve().json()["status"], "executed")
        self.assertEqual(approve().status_code, 409)
        self.assertEqual([e["event"] for e in self.audit() if e["request_id"]==held["id"]],
                         ["tool.executed","approval.granted","policy.evaluated"])

    def test_customer_commit_failure_is_atomic(self):
        from sqlalchemy.engine import Connection
        rid = self.act("customer.update", status="inactive").json()["id"]
        with patch.object(Connection, "commit", side_effect=OperationalError("fault", {}, Exception())):
            response = self.client.post("/api/approvals/"+rid, headers=self.admin, json={"approve": True})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(self.client.get("/api/actions/"+rid, headers=self.agent).json()["status"], "pending")
        self.assertEqual(self.act("customer.read", "verify-rollback").json()["result"]["status"], "active")
        self.assertEqual([e["event"] for e in self.audit() if e["request_id"] == rid], ["policy.evaluated"])

    def test_lost_response_restart_and_late_replay(self):
        token = self.agent["Authorization"].split()[1]
        recorded = []
        def drop(request):
            recorded.append(self.client.post("/api/actions", headers=self.agent, json=json.loads(request.content)).json())
            raise httpx.ReadTimeout("lost", request=request)
        with ActvernClient(token, transport=httpx.MockTransport(drop)) as sdk:
            handle = sdk.prepare("customer.read", customer_id="demo-001")
            with self.assertRaises(OutcomeUnknown) as lost:
                sdk.submit(handle)
            self.assertEqual(lost.exception.handle, handle)
        self.assertEqual(len(recorded), 1)
        db = self.client.app.state.store.engine.url.render_as_string(hide_password=False)
        self.client.app.state.store.engine.dispose()
        self.clock[0] += 61
        with TestClient(create_app(db, gateway.ADMIN, clock=lambda:self.clock[0])) as restarted:
            def send(request):
                return restarted.post(request.url.path, headers=self.agent, json=json.loads(request.content))
            with ActvernClient(token, transport=httpx.MockTransport(send)) as sdk:
                self.assertEqual(sdk.reconcile(handle), recorded[0])
                self.assertIsNone(sdk.reconcile(sdk.prepare("system.time")))
                changed = sdk.prepare("customer.delete",customer_id="demo-001",request_key=handle.request_key)
                with self.assertRaises(httpx.HTTPStatusError) as lookup_conflict:
                    sdk.reconcile(changed)
                self.assertEqual(lookup_conflict.exception.response.status_code,409)
                _,_,_,other = self.make_workspace("Other")
                self.assertEqual(restarted.post("/api/actions/lookup",headers=other,json=handle.payload).json(),{"record":None})
                self.assertEqual(sdk.submit(handle), recorded[0])
                with self.assertRaises(httpx.HTTPStatusError) as conflict:
                    sdk.request("customer.delete", customer_id="demo-001",request_key=handle.request_key)
                self.assertEqual(conflict.exception.response.status_code,409)
            self.assertEqual(restarted.get("/api/runtime", headers=self.admin).json()["actions_used"],0)
        self.assertEqual(sum(e["event"]=="tool.executed" for e in self.audit()),1)

    def test_serialization_failure_is_redacted_and_not_retried(self):
        for code in ("40001","40P01"):
            cause = Exception("private-canary")
            cause.sqlstate = code
            with patch("app.main.admit", side_effect=DBAPIError("private-canary", {}, cause)) as admit:
                response = self.act("customer.read")
                self.assertEqual(response.status_code,503)
                self.assertNotIn("private-canary",response.text)
                self.assertEqual(admit.call_count,1)
        self.assertEqual(self.client.get("/api/requests", headers=self.admin).json(), [])

    def test_prepared_arguments_are_snapshotted(self):
        args = {"operation":"add","left":1,"right":2}
        with ActvernClient("demo") as sdk:
            handle = sdk.prepare("math.calculate",tool_args=args)
            args["left"] = 44
            handle.payload["tool_args"]["left"] = 88
            self.assertEqual(handle.payload["tool_args"]["left"],1)
            self.assertNotIn(handle.request_key,repr(handle))

    def test_throttle_metadata_no_retries(self):
        for value, expected in [("5",5),("60",60),("0",None),("61",None),("-1",None),("5,6",None),
                                ("1"*100,None),("canary",None),(None,None)]:
            calls = []
            def throttle(request):
                calls.append(request)
                return httpx.Response(429, headers={"Retry-After":value} if value else {})
            with ActvernClient("demo", transport=httpx.MockTransport(throttle)) as sdk:
                with self.assertRaises(httpx.HTTPStatusError) as caught:
                    sdk.request("system.time")
            self.assertEqual(len(calls),1)
            self.assertEqual(retry_after(caught.exception.response),expected)
            try:
                from sdk.mcp_bridge import safe_failure
            except ImportError:
                continue
            output = safe_failure(caught.exception).structuredContent
            self.assertEqual(output["reason"],"rate_limited")
            self.assertEqual(output.get("retry_after_seconds"),expected)
            self.assertNotIn("canary",json.dumps(output))
