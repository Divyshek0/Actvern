"""Local demonstration of server-side agent authorization."""
import hashlib
import json
import os
import secrets
import uuid
from datetime import datetime, timezone
from typing import Literal
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .policy import Decision, POLICY_VERSION, evaluate
from .store import Store

def now():
    return datetime.now(timezone.utc).isoformat()

def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()

def bearer(raw: str | None) -> str:
    if not raw or not raw.startswith("Bearer ") or not raw[7:]:
        raise HTTPException(401, "Bearer credential required")
    return raw[7:]

class AgentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)
    grants: list[Literal["customer.read", "customer.update", "customer.delete"]] = Field(max_length=3)

class Action(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_key: str = Field(min_length=8, max_length=100)
    action: Literal["customer.read", "customer.update", "customer.delete"]
    customer_id: Literal["demo-001"]
    next_status: Literal["active", "inactive"] | None = None

    @model_validator(mode="after")
    def validate_status(self):
        if (self.action == "customer.update") != (self.next_status is not None):
            raise ValueError("next_status is required only for customer.update")
        return self

class Resolution(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approve: bool

def audit(con, req_id, event, actor, details):
    con.execute("INSERT INTO audit(request_id,event,actor,details,created_at) VALUES(?,?,?,?,?)",
                (req_id, event, actor, json.dumps(details), now()))

def render(row):
    data = dict(row)
    data.pop("request_key", None)
    if data["result"]:
        data["result"] = json.loads(data["result"])
    return data

def execute_mock(con, row):
    """Only internal callers may reach synthetic tools. Authorization precedes execution."""
    if row["action"] == "customer.read":
        result = dict(con.execute("SELECT * FROM customers WHERE id=?", (row["customer_id"],)).fetchone())
    elif row["action"] == "customer.update":
        con.execute("UPDATE customers SET status=? WHERE id=?", (row["next_status"], row["customer_id"]))
        result = dict(con.execute("SELECT * FROM customers WHERE id=?", (row["customer_id"],)).fetchone())
    else:
        raise RuntimeError("No executable destructive tool exists")
    con.execute("UPDATE requests SET status='executed',result=? WHERE id=?", (json.dumps(result), row["id"]))
    audit(con, row["id"], "tool.executed", row["agent_id"], {"action": row["action"]})

def create_app(path: str, admin_token: str):
    if len(admin_token) < 32:
        raise ValueError("Use a random admin token of at least 32 characters")
    store = Store(path)
    app = FastAPI(title="Actvern", version="0.1.0-demo")
    def authenticate_admin(auth):
        if not secrets.compare_digest(bearer(auth), admin_token):
            raise HTTPException(403, "Administrator credential required")
    def authenticate_agent(con, auth):
        row = con.execute("SELECT * FROM agents WHERE token_hash=?", (digest(bearer(auth)),)).fetchone()
        if row is None or not row["active"]:
            raise HTTPException(401, "Agent credential invalid or revoked")
        return row

    @app.get("/health")
    def health():
        return {"status": "ok", "mode": "synthetic-demo"}

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(Path(__file__).with_name("index.html"))

    @app.post("/api/agents", status_code=201)
    def register(payload: AgentCreate, authorization: str | None = Header(default=None)):
        authenticate_admin(authorization)
        token, agent_id = secrets.token_urlsafe(32), str(uuid.uuid4())
        with store.transaction() as con:
            con.execute("INSERT INTO agents(id,name,token_hash,grants) VALUES(?,?,?,?)",
                        (agent_id, payload.name, digest(token), json.dumps(sorted(set(payload.grants)))))
            audit(con, "-", "agent.registered", "admin", {"agent_id":agent_id})
        return {"id":agent_id, "name":payload.name, "token":token, "grants":payload.grants}

    @app.post("/api/agents/{agent_id}/revoke")
    def revoke(agent_id: str, authorization: str | None = Header(default=None)):
        authenticate_admin(authorization)
        with store.transaction() as con:
            result = con.execute("UPDATE agents SET active=0 WHERE id=?", (agent_id,))
            if not result.rowcount:
                raise HTTPException(404, "Agent not found")
            audit(con, "-", "agent.revoked", "admin", {"agent_id":agent_id})
        return {"status":"revoked"}

    @app.post("/api/actions")
    def request_action(payload: Action, authorization: str | None = Header(default=None)):
        with store.transaction() as con:
            agent = authenticate_agent(con, authorization)
            previous = con.execute("SELECT * FROM requests WHERE agent_id=? AND request_key=?",
                                   (agent["id"], payload.request_key)).fetchone()
            if previous:
                if (previous["action"], previous["customer_id"], previous["next_status"]) != (payload.action, payload.customer_id, payload.next_status):
                    raise HTTPException(409, "Idempotency key already used for another action")
                return render(previous)
            decision = evaluate(payload.action, set(json.loads(agent["grants"])))
            req_id = str(uuid.uuid4())
            status = "pending" if decision == Decision.APPROVAL else "denied" if decision == Decision.DENY else "authorized"
            con.execute("""INSERT INTO requests(id,agent_id,request_key,action,customer_id,next_status,status,decision,policy_version,created_at)
                           VALUES(?,?,?,?,?,?,?,?,?,?)""",
                        (req_id, agent["id"], payload.request_key, payload.action, payload.customer_id,
                         payload.next_status, status, decision, POLICY_VERSION, now()))
            audit(con, req_id, "policy.evaluated", agent["id"], {"decision":decision, "action":payload.action,"policy_version":POLICY_VERSION})
            row = con.execute("SELECT * FROM requests WHERE id=?", (req_id,)).fetchone()
            if decision == Decision.ALLOW:
                execute_mock(con, row)
            return render(con.execute("SELECT * FROM requests WHERE id=?", (req_id,)).fetchone())

    @app.post("/api/approvals/{request_id}")
    def resolve(request_id: str, payload: Resolution, authorization: str | None = Header(default=None)):
        authenticate_admin(authorization)
        with store.transaction() as con:
            row = con.execute("SELECT * FROM requests WHERE id=?", (request_id,)).fetchone()
            if row is None:
                raise HTTPException(404, "Request not found")
            if row["status"] != "pending":
                raise HTTPException(409, "Request not pending")
            agent = con.execute("SELECT * FROM agents WHERE id=?", (row["agent_id"],)).fetchone()
            permitted = agent and agent["active"] and evaluate(row["action"], set(json.loads(agent["grants"]))) == Decision.APPROVAL and row["policy_version"] == POLICY_VERSION
            if not payload.approve or not permitted:
                con.execute("UPDATE requests SET status='denied' WHERE id=?", (request_id,))
                audit(con, request_id, "approval.denied", "admin", {"reason":"rejected" if not payload.approve else "authorization changed"})
            else:
                audit(con, request_id, "approval.granted", "admin", {})
                execute_mock(con, row)
            return render(con.execute("SELECT * FROM requests WHERE id=?", (request_id,)).fetchone())

    @app.get("/api/audit")
    def history(authorization: str | None = Header(default=None)):
        authenticate_admin(authorization)
        with store.transaction() as con:
            rows = con.execute("SELECT * FROM audit ORDER BY seq DESC LIMIT 200").fetchall()
            return [{"seq":r["seq"],"request_id":r["request_id"],"event":r["event"],"actor":r["actor"],
                     "details":json.loads(r["details"]),"created_at":r["created_at"]} for r in rows]

    @app.get("/api/requests")
    def requests(authorization: str | None = Header(default=None)):
        authenticate_admin(authorization)
        with store.transaction() as con:
            return [render(r) for r in con.execute("SELECT * FROM requests ORDER BY created_at DESC LIMIT 200")]

    return app

def from_environment():
    return create_app(os.environ.get("ACP_DB", "data/demo.sqlite3"), os.environ["ACP_ADMIN_TOKEN"])
