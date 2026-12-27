"""Actvern workspace-isolated synthetic authorization prototype."""
from contextlib import asynccontextmanager
import hashlib
import json
import os
import secrets
import time
import uuid
from datetime import datetime, timezone
from typing import Literal
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select, insert, update, and_, inspect, text

from .policy import Decision, POLICY_VERSION, evaluate
from .store import Store, workspaces, administrators, agents, customers, requests, audit_events

def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()

def bearer(raw: str | None) -> str:
    if not raw or not raw.startswith("Bearer ") or not raw[7:]:
        raise HTTPException(401, "Bearer credential required")
    return raw[7:]

def uuid4():
    return str(uuid.uuid4())

def utc_timestamp(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat() if ts is not None else None

class WorkspaceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)

class AgentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)
    grants: list[Literal["customer.read", "customer.update", "customer.delete"]] = Field(max_length=3)
    ttl_seconds: int = Field(default=3600, ge=60, le=86400)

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

def audit(con, workspace, req_id, event, actor, details, at):
    con.execute(insert(audit_events).values(workspace_id=workspace, request_id=req_id,
                  event=event, actor=actor, details=json.dumps(details), created_at=at))

def render(row):
    data = dict(row)
    data.pop("request_key", None)
    if data["result"]:
        data["result"] = json.loads(data["result"])
    for key in ("created_at", "approval_expires_at"):
        data[key] = utc_timestamp(data[key])
    return data

def scoped_request(workspace_id, request_id):
    return and_(requests.c.workspace_id == workspace_id, requests.c.id == request_id)

def execute_mock(con, row, at):
    """Calls are local synthetic operations, never arbitrary external tools."""
    scope = and_(customers.c.workspace_id == row["workspace_id"], customers.c.id == row["customer_id"])
    if row["action"] == "customer.update":
        con.execute(update(customers).where(scope).values(status=row["next_status"]))
    elif row["action"] != "customer.read":
        raise RuntimeError("No executable destructive tool exists")
    record = con.execute(select(customers.c.id, customers.c.name, customers.c.status).where(scope)).mappings().one()
    con.execute(update(requests).where(scoped_request(row["workspace_id"], row["id"]))
                .values(status="executed", result=json.dumps(dict(record))))
    audit(con, row["workspace_id"], row["id"], "tool.executed", row["agent_id"],
          {"action":row["action"]}, at)

def create_app(path: str, admin_token: str, *, clock=time.time, initialize=True):
    if len(admin_token) < 32:
        raise ValueError("Use a random bootstrap token of at least 32 characters")
    store = Store(path, initialize=initialize)
    if not initialize:
        if not inspect(store.engine).has_table("alembic_version"):
            store.close()
            raise RuntimeError("Database not initialized; run the documented Alembic upgrade")
        with store.engine.connect() as connection:
            revision=connection.execute(text("SELECT version_num FROM alembic_version")).scalar()
        if revision!="0001_workspace":
            store.close()
            raise RuntimeError("Database schema version mismatch; run the documented Alembic upgrade")

    @asynccontextmanager
    async def lifespan(_):
        yield
        store.close()

    app = FastAPI(title="Actvern", version="0.2.0-demo", lifespan=lifespan)
    app.state.store = store

    @app.middleware("http")
    async def no_store(request, call_next):
        response=await call_next(request)
        response.headers["Cache-Control"]="no-store"
        return response

    def current_time():
        return int(clock())

    def reject_expired(record, at, message):
        if record is None or not record["active"] or record["expires_at"] <= at:
            raise HTTPException(401, message)
        return record

    def authenticate_bootstrap(raw):
        if not secrets.compare_digest(bearer(raw), admin_token):
            raise HTTPException(403, "Bootstrap credential required")

    def authenticate_admin(con, raw, at):
        row = con.execute(select(administrators).where(administrators.c.token_hash == token_hash(bearer(raw)))
                          .with_for_update()).mappings().first()
        return reject_expired(row, current_time(), "Workspace administrator credential invalid or expired")

    def authenticate_agent(con, raw, at):
        row = con.execute(select(agents).where(agents.c.token_hash == token_hash(bearer(raw)))
                          .with_for_update()).mappings().first()
        return reject_expired(row, current_time(), "Agent credential invalid, expired or revoked")

    @app.get("/health")
    def health():
        return {"status":"ok","mode":"synthetic-demo","storage":store.engine.dialect.name}

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(Path(__file__).with_name("index.html"))

    @app.post("/api/workspaces", status_code=201)
    def create_workspace(payload: WorkspaceCreate, authorization: str | None = Header(default=None)):
        authenticate_bootstrap(authorization)
        workspace_id, admin_id, token, at = uuid4(), uuid4(), secrets.token_urlsafe(32), current_time()
        expires = at+86400
        with store.transaction() as con:
            con.execute(insert(workspaces).values(id=workspace_id,name=payload.name,created_at=at))
            con.execute(insert(administrators).values(id=admin_id,workspace_id=workspace_id,
                        token_hash=token_hash(token),expires_at=expires,active=True))
            con.execute(insert(customers).values(workspace_id=workspace_id,id="demo-001",
                        name="Example Customer",status="active"))
            audit(con,workspace_id,None,"workspace.created",admin_id,{},at)
        return {"id":workspace_id,"name":payload.name,"admin_token":token,
                "admin_expires_at":utc_timestamp(expires)}

    @app.get("/api/workspace")
    def workspace(authorization: str | None = Header(default=None)):
        with store.transaction() as con:
            admin=authenticate_admin(con,authorization,current_time())
            row=con.execute(select(workspaces).where(workspaces.c.id==admin["workspace_id"])).mappings().one()
            return {"id":row["id"],"name":row["name"],"admin_expires_at":utc_timestamp(admin["expires_at"])}

    @app.post("/api/agents", status_code=201)
    def register(payload: AgentCreate, authorization: str | None = Header(default=None)):
        token, agent_id, at = secrets.token_urlsafe(32), uuid4(), current_time()
        expires=at+payload.ttl_seconds
        with store.transaction() as con:
            admin=authenticate_admin(con,authorization,at)
            workspace_id=admin["workspace_id"]
            con.execute(insert(agents).values(id=agent_id,workspace_id=workspace_id,name=payload.name,
                        token_hash=token_hash(token),grants=json.dumps(sorted(set(payload.grants))),
                        expires_at=expires,active=True))
            audit(con,workspace_id,None,"agent.registered",admin["id"],{"agent_id":agent_id},at)
        return {"id":agent_id,"workspace_id":workspace_id,"name":payload.name,"token":token,
                "grants":payload.grants,"expires_at":utc_timestamp(expires)}

    @app.post("/api/agents/{agent_id}/revoke")
    def revoke(agent_id: str, authorization: str | None = Header(default=None)):
        with store.transaction() as con:
            at=current_time()
            admin=authenticate_admin(con,authorization,at)
            scope=and_(agents.c.workspace_id==admin["workspace_id"],agents.c.id==agent_id)
            result=con.execute(update(agents).where(scope).values(active=False))
            if not result.rowcount:
                raise HTTPException(404,"Agent not found")
            audit(con,admin["workspace_id"],None,"agent.revoked",admin["id"],{"agent_id":agent_id},at)
        return {"status":"revoked"}

    @app.post("/api/actions")
    def request_action(payload: Action, authorization: str | None = Header(default=None)):
        with store.transaction() as con:
            at=current_time()
            agent=authenticate_agent(con,authorization,at)
            at=current_time()
            workspace_id=agent["workspace_id"]
            previous=con.execute(select(requests).where(and_(
                requests.c.workspace_id==workspace_id,requests.c.agent_id==agent["id"],
                requests.c.request_key==payload.request_key))).mappings().first()
            if previous:
                if (previous["action"],previous["customer_id"],previous["next_status"])!=(payload.action,payload.customer_id,payload.next_status):
                    raise HTTPException(409,"Idempotency key already used for another action")
                return render(previous)
            decision=evaluate(payload.action,set(json.loads(agent["grants"])))
            req_id=uuid4()
            status="pending" if decision==Decision.APPROVAL else "denied" if decision==Decision.DENY else "authorized"
            approval_expires_at=at+300 if decision==Decision.APPROVAL else None
            con.execute(insert(requests).values(id=req_id,workspace_id=workspace_id,agent_id=agent["id"],
                        request_key=payload.request_key,action=payload.action,customer_id=payload.customer_id,
                        next_status=payload.next_status,status=status,decision=decision,policy_version=POLICY_VERSION,
                        created_at=at,approval_expires_at=approval_expires_at))
            audit(con,workspace_id,req_id,"policy.evaluated",agent["id"],
                  {"decision":decision,"action":payload.action,"policy_version":POLICY_VERSION},at)
            row=con.execute(select(requests).where(scoped_request(workspace_id,req_id))).mappings().one()
            if decision==Decision.ALLOW:
                execute_mock(con,row,at)
            return render(con.execute(select(requests).where(scoped_request(workspace_id,req_id))).mappings().one())

    @app.post("/api/approvals/{request_id}")
    def resolve(request_id:str,payload:Resolution,authorization:str|None=Header(default=None)):
        with store.transaction() as con:
            at=current_time()
            admin=authenticate_admin(con,authorization,at)
            workspace_id=admin["workspace_id"]
            scope=scoped_request(workspace_id,request_id)
            # Always lock agent before the request, same lock order as request_action.
            candidate=con.execute(select(requests).where(scope)).mappings().first()
            if candidate is None: raise HTTPException(404,"Request not found")
            agent=con.execute(select(agents).where(and_(agents.c.workspace_id==workspace_id,agents.c.id==candidate["agent_id"]))
                              .with_for_update()).mappings().first()
            row=con.execute(select(requests).where(scope).with_for_update()).mappings().one()
            if row["status"]!="pending": raise HTTPException(409,"Request not pending")
            at=current_time()
            permitted=(admin["expires_at"]>at and agent is not None and agent["active"] and agent["expires_at"]>at
                       and row["approval_expires_at"]>at and row["policy_version"]==POLICY_VERSION
                       and evaluate(row["action"],set(json.loads(agent["grants"])))==Decision.APPROVAL)
            if not payload.approve or not permitted:
                reason="rejected" if not payload.approve else "expired" if row["approval_expires_at"]<=at else "authorization changed"
                con.execute(update(requests).where(scope).values(status="denied"))
                audit(con,workspace_id,request_id,"approval.denied",admin["id"],{"reason":reason},at)
            else:
                audit(con,workspace_id,request_id,"approval.granted",admin["id"],{},at)
                execute_mock(con,row,at)
            return render(con.execute(select(requests).where(scope)).mappings().one())

    @app.get("/api/audit")
    def history(authorization: str | None = Header(default=None)):
        with store.transaction() as con:
            admin=authenticate_admin(con,authorization,current_time())
            rows=con.execute(select(audit_events).where(audit_events.c.workspace_id==admin["workspace_id"])
                             .order_by(audit_events.c.seq.desc()).limit(200)).mappings().all()
            return [{"seq":r["seq"],"request_id":r["request_id"],"event":r["event"],"actor":r["actor"],
                     "details":json.loads(r["details"]),"created_at":utc_timestamp(r["created_at"])} for r in rows]

    @app.get("/api/requests")
    def list_requests(authorization: str | None = Header(default=None)):
        with store.transaction() as con:
            admin=authenticate_admin(con,authorization,current_time())
            return [render(r) for r in con.execute(select(requests).where(requests.c.workspace_id==admin["workspace_id"])
                       .order_by(requests.c.created_at.desc(),requests.c.id).limit(200)).mappings()]

    return app

def from_environment():
    database=os.environ.get("ACP_DATABASE_URL",os.environ.get("ACP_DB","data/demo-v2.sqlite3"))
    return create_app(database,os.environ["ACP_ADMIN_TOKEN"],initialize=not database.startswith("postgresql"))
