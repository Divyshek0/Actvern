"""Small local agent SDK; no model-specific framework required."""
from urllib.parse import urlparse,quote
import json
import re
from dataclasses import dataclass, field
import uuid
import httpx

def retry_after(response):
    """Only expose bounded delta-seconds from local 429 responses."""
    raw = response.headers.get("Retry-After", "")
    if response.status_code == 429 and re.fullmatch(r"[1-9][0-9]?", raw) and int(raw) <= 60:
        return int(raw)
    return None


@dataclass(frozen=True)
class PreparedRequest:
    body: str = field(repr=False)

    @property
    def payload(self):
        return json.loads(self.body)

    @property
    def request_key(self):
        return self.payload["request_key"]


class OutcomeUnknown(httpx.RequestError):
    def __init__(self, handle):
        super().__init__("Outcome unknown. Call client.reconcile(exc.handle) with the original agent before considering another submission.")
        self.handle = handle


class ActvernClient:
    """Calls the local gateway with a scoped agent token. Never retries side effects."""
    def __init__(self,token:str,base_url:str="http://127.0.0.1:8000",*,transport=None):
        u=urlparse(base_url)
        if u.scheme not in {"http","https"} or u.hostname not in {"127.0.0.1","localhost","::1"} or u.username or u.password or u.query or u.fragment or u.path not in {"","/"}:
            raise ValueError("The local SDK accepts only a loopback origin")
        if not token:raise ValueError("An agent token is required")
        self._client=httpx.Client(base_url=base_url,headers={"Authorization":"Bearer "+token},timeout=20,
                                  follow_redirects=False,trust_env=False,transport=transport)
    def _request(self,method,path,**kwargs):
        response=self._client.request(method,path,**kwargs)
        response.raise_for_status()
        return response.json()
    def prepare(self,action,*,request_key=None,customer_id=None,next_status=None,tool_args=None):
        payload={"request_key":request_key or str(uuid.uuid4()),"action":action}
        if customer_id is not None:payload["customer_id"]=customer_id
        if next_status is not None:payload["next_status"]=next_status
        if tool_args is not None:payload["tool_args"]=tool_args
        return PreparedRequest(json.dumps(payload, sort_keys=True, allow_nan=False))

    def reconcile(self, handle: PreparedRequest):
        """Lookup only. None means no matching record is visible yet."""
        return self._request("POST", "/api/actions/lookup", json=handle.payload)["record"]

    def submit(self, handle: PreparedRequest):
        payload = handle.payload
        try:
            return self._request("POST", "/api/actions", json=payload)
        except (httpx.TransportError, httpx.DecodingError, ValueError):
            raise OutcomeUnknown(handle) from None

    def request(self, action, **kwargs):
        return self.submit(self.prepare(action, **kwargs))

    def tools(self):
        return self._request("GET","/api/agent/tools")
    def status(self,request_id):
        return self._request("GET","/api/actions/"+quote(request_id,safe=""))
    def resume(self, request_id):
        """Read a checkpoint once. Return None while held, or a record. An unknown outcome requires human review."""
        record = self.status(request_id)
        if record["id"] != request_id or record["status"] not in {"executed", "denied", "pending", "outcome_unknown"}:
            raise ValueError("Unexpected gateway checkpoint")
        return None if record["status"] == "pending" else record

    def chat(self,prompt):
        return self._request("POST","/api/chat",json={"prompt":prompt},timeout=65)
    def close(self):
        self._client.close()
    def __enter__(self):return self
    def __exit__(self,*_):self.close()
