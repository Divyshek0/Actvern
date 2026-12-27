import json
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app.main import create_app
from app.identity import OIDCConfig, OIDCVerifier
from app.model_adapter import ModelAdapter

BOOTSTRAP="test-bootstrap-credential-32-characters"

class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.calls=[]
        self.malformed=False
        self.pause_during_provider=False
        self.key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        config=OIDCConfig("https://identity.example","actvern-api","https://identity.example/jwks","actvern-ui")
        signing_keys=SimpleNamespace(get_signing_key_from_jwt=lambda token:SimpleNamespace(key=self.key.public_key()))
        verifier=OIDCVerifier(config,signing_keys)
        def provider(request):
            self.calls.append(json.loads(request.content))
            self.assertEqual(request.headers["authorization"],"Bearer fake-test-model-key")
            self.assertEqual(str(request.url),"https://api.openai.com/v1/chat/completions")
            if request.headers.get("content-type")!="application/json":return httpx.Response(400)
            if "tools" in self.calls[-1]:
                calls=[
                  {"id":"call_1","type":"function","function":{"name":"system_time","arguments":"{}"}},
                  {"id":"call_2","type":"function","function":{"name":"math_calculate","arguments":'{"operation":"multiply","left":6,"right":7}'}},
                  {"id":"call_3","type":"function","function":{"name":"customer_update","arguments":'{"next_status":"inactive"}'}},
                  {"id":"call_4","type":"function","function":{"name":"customer_delete","arguments":"{}"}}
                ]
                if self.pause_during_provider:
                    self.runtime_config(True, 2)
                    self.runtime_config(False, 2)
                if self.malformed: calls.append({"id":"call_1","type":"function","function":{"name":"system_time","arguments":"{}"}})
                return httpx.Response(200,json={"choices":[{"message":{"role":"assistant","content":None,"tool_calls":calls}}]})
            return httpx.Response(200,json={"choices":[{"message":{"role":"assistant","content":"Time and calculation returned; update awaits approval and delete was denied."}}]})
        adapter=ModelAdapter("fake-test-model-key","test-model",httpx.Client(transport=httpx.MockTransport(provider),trust_env=False))
        self.client=TestClient(create_app(str(Path(self.tmp.name)/"test.sqlite3"),BOOTSTRAP,model_adapter=adapter,oidc_verifier=verifier))
        self.client.__enter__()
        self.boot={"Authorization":"Bearer "+BOOTSTRAP}
        r=self.client.post("/api/workspaces",headers=self.boot,json={"name":"Alpha"})
        self.ws=r.json()["id"];self.admin={"Authorization":"Bearer "+r.json()["admin_token"]}
        a=self.client.post("/api/agents",headers=self.admin,json={"name":"tool agent","grants":["system.time","math.calculate","customer.read","customer.update","customer.delete"]})
        self.assertEqual(a.status_code,201)
        self.agent={"Authorization":"Bearer "+a.json()["token"]}
    def tearDown(self):
        self.client.__exit__(None,None,None)
        self.tmp.cleanup()
    def token(self,subject="alice",audience="actvern-api",scope="actvern:admin",key=None,expiry=None):
        return jwt.encode({"sub":subject,"iss":"https://identity.example","aud":audience,
                          "exp":expiry or int(time.time())+600,"scope":scope},key or self.key,algorithm="RS256")
    def exchange(self,token,workspace=None):
        return self.client.post("/api/oidc/exchange",headers={"Authorization":"Bearer "+token},json={"workspace_id":workspace or self.ws})
    def test_real_tools_via_gateway(self):
        r=self.client.post("/api/actions",headers=self.agent,json={"request_key":"tool-time-001","action":"system.time"}).json()
        self.assertEqual(r["status"],"executed");self.assertIn("utc",r["result"])
        p={"request_key":"tool-math-001","action":"math.calculate","tool_args":{"operation":"multiply","left":6,"right":7}}
        r=self.client.post("/api/actions",headers=self.agent,json=p).json()
        self.assertEqual(r["result"]["result"],42)
        p["tool_args"]["right"]=8
        self.assertEqual(self.client.post("/api/actions",headers=self.agent,json=p).status_code,409)
        p["request_key"]="tool-math-002";p["tool_args"]={"operation":"divide","left":5,"right":0}
        self.assertEqual(self.client.post("/api/actions",headers=self.agent,json=p).status_code,422)
    def test_provider_calls_go_through_gateway(self):
        r=self.client.post("/api/chat",headers=self.agent,json={"prompt":"Show time, calculate 6 times 7, update and delete the demo record"})
        self.assertEqual(r.status_code,200,r.text)
        actions=r.json()["actions"]
        self.assertEqual([a["status"] for a in actions],["executed","executed","pending","denied"])
        self.assertEqual(actions[1]["result"]["result"],42)
        self.assertEqual(len(self.calls),2)
        self.assertNotIn(self.agent["Authorization"][7:],json.dumps(self.calls))
        self.assertNotIn(BOOTSTRAP,json.dumps(self.calls))
        pending=actions[2]
        approved=self.client.post("/api/approvals/"+pending["id"],headers=self.admin,json={"approve":True}).json()
        self.assertEqual(approved["result"]["status"],"inactive")
        record=self.client.get("/api/audit",headers=self.admin).json()
        self.assertFalse(any(e["event"]=="tool.executed" and e["request_id"]==actions[3]["id"] for e in record))
    def test_malformed_model_response_has_no_tool_side_effect(self):
        self.malformed=True
        response=self.client.post("/api/chat",headers=self.agent,json={"prompt":"Invalid envelope"})
        self.assertEqual(response.status_code,502)
        self.assertEqual(self.client.get("/api/requests",headers=self.admin).json(),[])
        self.malformed=False
        self.assertEqual(self.client.post("/api/chat",headers=self.agent,json={"prompt":"Valid retry"}).status_code,200)
    def runtime_config(self,paused,limit):
        version=self.client.get("/api/runtime",headers=self.admin).json()["version"]
        response=self.client.put("/api/runtime",headers=self.admin,json={"expected_version":version,"paused":paused,"action_limit":120,"chat_limit":limit})
        self.assertEqual(response.status_code,200)
    def test_model_turn_budget_blocks_provider_before_call(self):
        self.runtime_config(True,1)
        self.assertEqual(self.client.post("/api/chat",headers=self.agent,json={"prompt":"Paused"}).status_code,423)
        self.assertEqual(len(self.calls),0)
        self.runtime_config(False,1)
        self.assertEqual(self.client.post("/api/chat",headers=self.agent,json={"prompt":"Allowed turn"}).status_code,200)
        self.assertEqual(len(self.calls),2)
        self.assertEqual(self.client.post("/api/chat",headers=self.agent,json={"prompt":"Exhausted"}).status_code,429)
        self.assertEqual(len(self.calls),2)
    def test_pause_resume_during_model_turn_stops_remaining_tools(self):
        self.pause_during_provider=True
        result=self.client.post("/api/chat",headers=self.agent,json={"prompt":"In-flight turn"}).json()
        self.assertIn("stopped",result["reply"])
        self.assertEqual(len(self.calls),1)
        self.assertEqual(self.client.get("/api/requests",headers=self.admin).json(),[])
    def test_agent_listing_does_not_expose_tokens(self):
        r=self.client.get("/api/agents",headers=self.admin)
        self.assertEqual(r.status_code,200)
        self.assertNotIn("token_hash",r.text);self.assertNotIn(self.agent["Authorization"][7:],r.text)
    def test_oidc_scope_and_membership(self):
        self.assertEqual(self.exchange(self.token()).status_code,403)
        binding=self.client.post(f"/api/workspaces/{self.ws}/identities",headers=self.boot,json={"subject":"alice"})
        self.assertEqual(binding.status_code,201,binding.text)
        member=binding.json()["id"]
        self.assertEqual(self.exchange(self.token(audience="other")).status_code,401)
        self.assertEqual(self.exchange(self.token(scope="read")).status_code,401)
        self.assertEqual(self.exchange(self.token(expiry=int(time.time())-60)).status_code,401)
        forged=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        self.assertEqual(self.exchange(self.token(key=forged)).status_code,401)
        other=self.client.post("/api/workspaces",headers=self.boot,json={"name":"Beta"}).json()["id"]
        self.assertEqual(self.exchange(self.token(),other).status_code,403)
        response=self.exchange(self.token())
        self.assertEqual(response.status_code,200,response.text)
        session={"Authorization":"Bearer "+response.json()["admin_token"]}
        self.assertEqual(self.client.get("/api/workspace",headers=session).json()["id"],self.ws)
        self.assertEqual(self.client.post(f"/api/workspaces/{self.ws}/identities/{member}/revoke",headers=self.boot).status_code,200)
        self.assertEqual(self.client.get("/api/workspace",headers=session).status_code,401)
        self.assertEqual(self.exchange(self.token()).status_code,403)
        self.client.post(f"/api/workspaces/{self.ws}/identities",headers=self.boot,json={"subject":"alice"})
        self.assertEqual(self.client.get("/api/workspace",headers=session).status_code,401)
    def test_model_and_oidc_config_is_public_metadata_only(self):
        result=self.client.get("/api/config").json()
        self.assertTrue(result["model_enabled"])
        self.assertEqual(result["oidc"]["issuer"],"https://identity.example")
        self.assertNotIn("fake-test-model-key",json.dumps(result))

if __name__=="__main__":unittest.main()
