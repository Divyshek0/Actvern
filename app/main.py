"""Actvern workspace-isolated synthetic authorization prototype."""
from contextlib import ExitStack, asynccontextmanager
import hashlib
import json
import os
import secrets
import math
import jwt
import httpx
import time
import uuid
from threading import BoundedSemaphore
from datetime import datetime, timezone
from typing import Literal
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.exceptions import RequestValidationError
from sqlalchemy.exc import DBAPIError, OperationalError, TimeoutError as DBTimeoutError, SQLAlchemyError
from .request_guard import RequestGuard
from .recovery import FileActivity, mount_recovery
from .compatibility import validate_saved
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, model_validator, ValidationError
from sqlalchemy import select, insert, update, and_, or_, func, inspect, text

from .file_demo import FileDemo, FileRead, FileCreate
from .tool_registry import ActionName, Arithmetic, FILE_ACTIONS, Handler, REGISTRY
from .policy import Decision, POLICY_VERSION, evaluate, explain
from .store import Store, workspaces, administrators, agents, customers, requests, audit_events, oidc_memberships, SCHEMA_REVISION

from .identity import OIDCConfig, OIDCVerifier
from .model_adapter import MODEL_TOOLS, ModelAdapter, SYSTEM
from .local_management import current_policy, policy_identifier, seed_policy, mount_local_management
from .runtime_controls import seed_runtime, current_runtime, admit, mount_runtime
from .tool_catalog import catalog
from .audit_evidence import EvidenceSigner, audit_page

def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()

def bearer(raw: str | None) -> str:
    if not raw or not raw.startswith("Bearer ") or not raw[7:]:
        raise HTTPException(401, "Bearer credential required")
    token = raw[7:]
    if len(token) > 8192 or not token.isascii() or any(ord(c) < 33 or ord(c) > 126 for c in token):
        raise HTTPException(401, "Invalid bearer credential")
    return token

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
    grants: list[ActionName] = Field(max_length=8)
    ttl_seconds: int = Field(default=3600, ge=60, le=86400)

class Action(BaseModel):
    model_config=ConfigDict(extra="forbid")
    request_key: str=Field(min_length=8,max_length=100)
    action: ActionName
    customer_id: Literal["demo-001"] | None=None
    next_status: Literal["active","inactive"] | None=None
    tool_args: Arithmetic | FileCreate | FileRead | None=None
    @model_validator(mode="after")
    def validate_args(self):
        if self.action.startswith("customer.") != (self.customer_id is not None):
            raise ValueError("Customer actions require the synthetic customer ID")
        tool = REGISTRY[self.action]
        if (tool.handler is Handler.UPDATE_CUSTOMER) != (self.next_status is not None):
            raise ValueError("next_status is required only for customer.update")
        if type(self.tool_args) is not (tool.args_type or type(None)):
            raise ValueError("Arguments must match the requested tool")
        return self

class ChatInput(BaseModel):
    model_config=ConfigDict(extra="forbid")
    prompt: str=Field(min_length=1,max_length=3000)

class IdentityBinding(BaseModel):
    model_config=ConfigDict(extra="forbid")
    subject: str=Field(min_length=1,max_length=255)

class IdentityExchange(BaseModel):
    model_config=ConfigDict(extra="forbid")
    workspace_id: str=Field(min_length=36,max_length=36)

class Resolution(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approve: bool = Field(strict=True)

def audit(con, workspace, req_id, event, actor, details, at):
    con.execute(insert(audit_events).values(workspace_id=workspace, request_id=req_id,
                  event=event, actor=actor, details=json.dumps(details), created_at=at))

def render(row):
    data = dict(row)
    data.pop("request_key", None)
    if data["decision"] == Decision.APPROVAL:
        data["approval_reason"] = ("Customer updates require human approval" if data["action"] == "customer.update"
                                   else "Workspace policy requires human approval")
    if data["action"] in FILE_ACTIONS and data["status"] in {"pending","outcome_unknown"}:
        data["result"] = None
    if data["action"] == "file.create":
        data["approval_reason"] = "Create a real disposable file once. Treat the proposed text as untrusted."
    if data["result"]:
        data["result"] = json.loads(data["result"])
    if data.get("tool_args"): data["tool_args"]=json.loads(data["tool_args"])
    for key in ("created_at", "approval_expires_at"):
        data[key] = utc_timestamp(data[key])
    return data

def scoped_request(workspace_id, request_id):
    return and_(requests.c.workspace_id == workspace_id, requests.c.id == request_id)

def execute_mock(con, row, at):
    """Only fixed, audited tools are executable; customer data remains synthetic."""
    started = time.perf_counter()
    scope=and_(customers.c.workspace_id==row["workspace_id"],customers.c.id==row["customer_id"])
    handler = REGISTRY[row["action"]].handler
    if handler in {Handler.UPDATE_CUSTOMER, Handler.READ_CUSTOMER}:
        if handler is Handler.UPDATE_CUSTOMER:
            con.execute(update(customers).where(scope).values(status=row["next_status"]))
        record=dict(con.execute(select(customers.c.id,customers.c.name,customers.c.status).where(scope)).mappings().one())
    elif handler is Handler.TIME:
        record={"utc":utc_timestamp(at)}
    elif handler is Handler.CALCULATE:
        v=Arithmetic.model_validate_json(row["tool_args"])
        result={"add":lambda:v.left+v.right,"subtract":lambda:v.left-v.right,
                "multiply":lambda:v.left*v.right,"divide":lambda:v.left/v.right}[v.operation]()
        record={"result":result} if math.isfinite(result) else {"error":"Result outside finite range"}
    else:
        raise RuntimeError("No executable destructive tool exists")
    con.execute(update(requests).where(scoped_request(row["workspace_id"],row["id"])).values(status="executed",result=json.dumps(record)))
    audit(con,row["workspace_id"],row["id"],"tool.executed",row["agent_id"],{"action":row["action"],
          "policy_version":row["policy_version"], "outcome":"error" if "error" in record else "executed",
          "duration_ms":round((time.perf_counter()-started)*1000, 3)},at)


def create_app(path: str, admin_token: str, *, files: FileDemo | None=None, clock=time.time, initialize=True, model_adapter=None, oidc_verifier=None, allowed_hosts=("127.0.0.1", "localhost", "::1", "testserver")):
    if len(admin_token) < 32:
        raise ValueError("Use a random bootstrap token of at least 32 characters")
    store = Store(path, initialize=initialize)
    if not initialize:
        if not inspect(store.engine).has_table("alembic_version"):
            store.close()
            raise RuntimeError("Database not initialized; run the documented Alembic upgrade")
        with store.engine.connect() as connection:
            revision=connection.execute(text("SELECT version_num FROM alembic_version")).scalar()
        if revision!=SCHEMA_REVISION:
            store.close()
            raise RuntimeError("Database schema version mismatch; run the documented Alembic upgrade")

    try:
        with store.engine.connect() as connection:
            validate_saved(connection, Action)
    except Exception:
        store.close()
        raise

    @asynccontextmanager
    async def lifespan(_):
        yield
        store.close()
        if model_adapter is not None and hasattr(model_adapter,"close"): model_adapter.close()

    app = FastAPI(title="Actvern", version="0.13.0-demo", lifespan=lifespan)
    app.state.store = store
    evidence_signer=EvidenceSigner(admin_token)
    model_slots = BoundedSemaphore(2)

    app.add_middleware(RequestGuard, allowed_hosts=allowed_hosts)

    @app.exception_handler(RequestValidationError)
    async def invalid_payload(_request, exc):
        # Validation errors must not echo credentials, prompt contents or raw inputs.
        return JSONResponse({"detail": [{"loc": list(e["loc"][:1]), "type": e["type"]}
                                         for e in exc.errors()]}, status_code=422)

    @app.exception_handler(DBAPIError)
    async def transaction_error(request, exc):
        if getattr(exc.orig, "sqlstate", None) in {"40001", "40P01"}:
            return await unavailable_database(request, exc)
        return JSONResponse({"detail":"Database operation failed. Inspect status before retrying."}, status_code=500)

    @app.exception_handler(OperationalError)
    @app.exception_handler(DBTimeoutError)
    async def unavailable_database(_request, _exc):
        return JSONResponse({"detail": "Database temporarily unavailable. Check status before retrying."},
                            status_code=503, headers={"Retry-After": "5"})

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
        row=reject_expired(row,current_time(),"Workspace administrator credential invalid or expired")
        if row["oidc_membership_id"]:
            member=con.execute(select(oidc_memberships).where(and_(oidc_memberships.c.id==row["oidc_membership_id"],oidc_memberships.c.workspace_id==row["workspace_id"]))).mappings().first()
            if not member or not member["active"]: raise HTTPException(401,"Identity membership revoked")
        return row

    def authenticate_agent(con, raw, at):
        row = con.execute(select(agents).where(agents.c.token_hash == token_hash(bearer(raw)))
                          .with_for_update()).mappings().first()
        return reject_expired(row, current_time(), "Agent credential invalid, expired or revoked")

    @app.get("/health")
    def health():
        try:
            with store.engine.connect() as con:
                con.execute(select(workspaces.c.id).limit(1)).first()
        except SQLAlchemyError:
            return JSONResponse({"status":"unavailable","detail":"Database unavailable"},
                                status_code=503, headers={"Retry-After":"5"})
        return {"status":"ok","mode":"disposable-files" if files else "synthetic-demo","storage":store.engine.dialect.name}

    web=Path(__file__).resolve().parent.parent/"frontend"/"dist"
    if (web/"assets").is_dir():
        app.mount("/assets",StaticFiles(directory=web/"assets"),name="assets")

    @app.get("/",include_in_schema=False)
    @app.get("/oidc/callback",include_in_schema=False)
    def index():
        return FileResponse(web/"index.html" if (web/"index.html").is_file() else Path(__file__).with_name("index.html"))

    @app.get("/demo",include_in_schema=False)
    def legacy_demo(): return FileResponse(Path(__file__).with_name("index.html"))

    @app.get("/api/config")
    def config():
        c=oidc_verifier.config if oidc_verifier else None
        return {"model_enabled":model_adapter is not None,
                "oidc":{"issuer":c.issuer,"client_id":c.client_id,"audience":c.audience,"scope":c.scope} if c else None}

    @app.post("/api/workspaces/{workspace_id}/identities",status_code=201)
    def bind_identity(workspace_id:str,payload:IdentityBinding,authorization:str|None=Header(default=None)):
        authenticate_bootstrap(authorization)
        if not oidc_verifier:raise HTTPException(503,"OIDC not configured")
        identifier=uuid4()
        with store.transaction() as con:
            if not con.execute(select(workspaces.c.id).where(workspaces.c.id==workspace_id).with_for_update()).first():raise HTTPException(404,"Workspace not found")
            existing=con.execute(select(oidc_memberships).where(and_(oidc_memberships.c.workspace_id==workspace_id,oidc_memberships.c.issuer==oidc_verifier.config.issuer,oidc_memberships.c.subject==payload.subject))).mappings().first()
            if existing:
                con.execute(update(oidc_memberships).where(oidc_memberships.c.id==existing["id"]).values(active=True));identifier=existing["id"]
            else:
                con.execute(insert(oidc_memberships).values(id=identifier,workspace_id=workspace_id,issuer=oidc_verifier.config.issuer,subject=payload.subject,active=True))
            audit(con,workspace_id,None,"identity.bound","bootstrap",{"membership_id":identifier},current_time())
        return {"id":identifier,"workspace_id":workspace_id}

    @app.post("/api/workspaces/{workspace_id}/identities/{membership_id}/revoke")
    def revoke_identity(workspace_id:str,membership_id:str,authorization:str|None=Header(default=None)):
        authenticate_bootstrap(authorization)
        with store.transaction() as con:
            result=con.execute(update(oidc_memberships).where(and_(oidc_memberships.c.workspace_id==workspace_id,oidc_memberships.c.id==membership_id)).values(active=False))
            if not result.rowcount:raise HTTPException(404,"Membership not found")
            # Old sessions cannot reactivate if the identity is subsequently re-bound.
            con.execute(update(administrators).where(and_(administrators.c.workspace_id==workspace_id,administrators.c.oidc_membership_id==membership_id)).values(active=False))
            audit(con,workspace_id,None,"identity.revoked","bootstrap",{"membership_id":membership_id},current_time())
        return {"status":"revoked"}

    @app.post("/api/oidc/exchange")
    def exchange_identity(payload:IdentityExchange,authorization:str|None=Header(default=None)):
        if not oidc_verifier:raise HTTPException(503,"OIDC not configured")
        try:claims=oidc_verifier.verify(bearer(authorization))
        except (jwt.PyJWTError,ValueError,KeyError):raise HTTPException(401,"Invalid OIDC access token")
        at=current_time();expires=min(int(claims["exp"]),at+3600)
        if expires<=at:raise HTTPException(401,"Expired OIDC access token")
        token=secrets.token_urlsafe(32)
        with store.transaction() as con:
            member=con.execute(select(oidc_memberships).where(and_(oidc_memberships.c.workspace_id==payload.workspace_id,oidc_memberships.c.issuer==oidc_verifier.config.issuer,oidc_memberships.c.subject==claims["sub"],oidc_memberships.c.active.is_(True))).with_for_update()).mappings().first()
            if not member:raise HTTPException(403,"No active membership in workspace")
            admin_id=uuid4()
            con.execute(insert(administrators).values(id=admin_id,workspace_id=payload.workspace_id,token_hash=token_hash(token),expires_at=expires,active=True,oidc_membership_id=member["id"]))
            audit(con,payload.workspace_id,None,"identity.session_issued",admin_id,{"membership_id":member["id"]},at)
        return {"admin_token":token,"workspace_id":payload.workspace_id,"admin_expires_at":utc_timestamp(expires)}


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
            seed_policy(con,workspace_id,admin_id,at)
            seed_runtime(con,workspace_id)
            audit(con,workspace_id,None,"workspace.created",admin_id,{},at)
        return {"id":workspace_id,"name":payload.name,"admin_token":token,
                "admin_expires_at":utc_timestamp(expires)}

    @app.get("/api/workspace")
    def workspace(authorization: str | None = Header(default=None)):
        with store.transaction() as con:
            admin=authenticate_admin(con,authorization,current_time())
            row=con.execute(select(workspaces).where(workspaces.c.id==admin["workspace_id"])).mappings().one()
            return {"id":row["id"],"name":row["name"],"files_enabled":enabled(row["id"]),"admin_expires_at":utc_timestamp(admin["expires_at"])}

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

    @app.get("/api/agents")
    def list_agents(authorization:str|None=Header(default=None)):
        with store.transaction() as con:
            admin=authenticate_admin(con,authorization,current_time())
            rows=con.execute(select(agents.c.id,agents.c.name,agents.c.grants,agents.c.expires_at,agents.c.active,agents.c.credential_epoch).where(agents.c.workspace_id==admin["workspace_id"])).mappings().all()
            return [{"id":r["id"],"name":r["name"],"grants":json.loads(r["grants"]),"expires_at":utc_timestamp(r["expires_at"]),"active":r["active"] and r["expires_at"]>current_time(),"revoked":not r["active"],"credential_epoch":r["credential_epoch"]} for r in rows]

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

    def enabled(workspace):
        return files is not None and files.workspace == workspace

    def binding(workspace, request_id, action, args):
        # Internal pending result binds this exact intent to one operator provision.
        material = [files.generation, workspace, request_id, action, args]
        return json.dumps({"binding":token_hash(json.dumps(material))})

    activity = FileActivity()

    def claim_file(stack, con, row, at, agent, admin=None):
        """Consume permission in the caller's transaction. Never dispatch from lookup."""
        workspace, rid = row["workspace_id"], row["id"]
        seal = binding(workspace, rid, row["action"], row["tool_args"])
        scope = scoped_request(workspace, rid)
        if admin is None:
            if row["status"] != "authorized" or row["action"] == "file.create":
                raise HTTPException(409, "File action requires approval")
        elif row["status"] != "pending" or row["result"] != seal:
            raise HTTPException(409, "Intent changed")
        changed = con.execute(update(requests).where(
            scope, requests.c.status == row["status"]
        ).values(status="outcome_unknown", result=seal))
        if changed.rowcount != 1:
            raise HTTPException(409, "Request already claimed")
        # Registration and cleanup surround both commits, including lost acknowledgements.
        identity = stack.enter_context(activity.track(workspace, rid))
        audit(con, workspace, rid, "tool.claimed", row["agent_id"],
              {**identity, "action":row["action"], "policy_version":row["policy_version"],
               "outcome":"outcome_unknown"}, at)
        # Locks protect authority changes, but time can advance during the writes.
        now = current_time()
        if agent["expires_at"] <= now:
            raise HTTPException(401, "Agent credential expired")
        if admin is not None and min(admin["expires_at"], row["approval_expires_at"]) <= now:
            raise HTTPException(409, "Approval or administrator expired")
        return seal, identity

    def run_claimed_file(row, seal, identity):
        # Only the stack frame that saw a successful commit can reach this call.
        # A subsequent pause cannot cancel it. No connection is held during I/O.
        action = row["action"]
        started = time.perf_counter()
        workspace, rid = row["workspace_id"], row["id"]
        result = None
        status = "denied"
        try:
            result = files.run(action, json.loads(row["tool_args"] or "{}"))
            status = "executed"
        except FileExistsError:
            pass  # Exclusive creation rejected an occupied name.
        except (OSError, ValueError):
            if action == "file.create":
                status = "outcome_unknown"
        duration = round((time.perf_counter() - started) * 1000, 3)
        # Record even if authority changed while the operation was in flight.
        # Failure here leaves the committed claim. Never invoke the handler again.
        with store.transaction() as con:
            scope = scoped_request(workspace, rid)
            changed = con.execute(update(requests).where(
                scope, requests.c.status == "outcome_unknown", requests.c.result == seal,
                requests.c.agent_id == row["agent_id"], requests.c.request_key == row["request_key"],
                requests.c.action == action, requests.c.tool_args == row["tool_args"]
            ).values(status=status, result=json.dumps(result) if result is not None else None))
            if changed.rowcount != 1:
                raise HTTPException(409, "File claim changed. Inspect the original request.")
            audit(con, workspace, rid, "tool."+status, row["agent_id"],
                  {**identity, "action":action, "policy_version":row["policy_version"], "outcome":status,
                   "duration_ms":duration}, current_time())
            return render(con.execute(select(requests).where(scope)).mappings().one())

    @app.get("/api/agent/tools")
    def discover_tools(authorization:str|None=Header(default=None)):
        with store.transaction() as con:
            agent=authenticate_agent(con,authorization,current_time())
            workspace=agent["workspace_id"]
            policy=current_policy(con,workspace,lock=False)
            runtime=current_runtime(con,workspace,lock=False)
            return {"agent_id":agent["id"],"workspace_id":workspace,"paused":runtime["paused"],
                    "policy_version":policy_identifier(policy),"grants":json.loads(agent["grants"]),
                    "tools":catalog(json.loads(agent["grants"]),json.loads(policy["rules"]),runtime["paused"],policy["update_status"],files_enabled=enabled(workspace))}

    def find_intent(con, agent, payload):
        previous = con.execute(select(requests).where(
            requests.c.workspace_id == agent["workspace_id"], requests.c.agent_id == agent["id"],
            requests.c.request_key == payload.request_key)).mappings().first()
        args = json.dumps(payload.tool_args.model_dump(), sort_keys=True) if payload.tool_args else None
        if previous and (previous["action"], previous["customer_id"], previous["next_status"], previous["tool_args"]) != (
                payload.action, payload.customer_id, payload.next_status, args):
            raise HTTPException(409, "Idempotency key already used for another action")
        return previous, args

    @app.post("/api/actions/lookup")
    def lookup_action(payload:Action, authorization:str|None=Header(default=None)):
        """Read only. Keep the key and parameters out of URLs and access logs."""
        with store.transaction() as con:
            agent = authenticate_agent(con, authorization, current_time())
            previous, _ = find_intent(con, agent, payload)
            return {"record": render(previous) if previous else None}

    def execute_action(payload: Action, authorization: str | None, expected_runtime_epoch=None):
        with ExitStack() as stack:
            return submit_action(stack, payload, authorization, expected_runtime_epoch)

    def submit_action(stack, payload, authorization, expected_runtime_epoch):
        with store.transaction() as con:
            at=current_time()
            agent=authenticate_agent(con,authorization,at)
            at=current_time()
            workspace_id=agent["workspace_id"]
            previous, args = find_intent(con, agent, payload)
            if previous:
                return render(previous)
            policy=current_policy(con,workspace_id)
            runtime=admit(con,workspace_id,current_time(),"action")
            at=current_time()
            if agent["expires_at"]<=at:raise HTTPException(401,"Agent credential expired")
            if expected_runtime_epoch is not None and runtime["epoch"]!=expected_runtime_epoch:
                raise HTTPException(423,"Model turn invalidated by emergency pause")
            started = time.perf_counter()
            decision, reason = explain(payload.action, set(json.loads(agent["grants"])), json.loads(policy["rules"]),
                                       payload.next_status, policy["update_status"])
            if payload.action in FILE_ACTIONS and not enabled(workspace_id):
                decision, reason = Decision.DENY, "Disposable files disabled"
            version=policy_identifier(policy)
            req_id=uuid4()
            status="pending" if decision==Decision.APPROVAL else "denied" if decision==Decision.DENY else "authorized"
            approval_expires_at=at+300 if decision==Decision.APPROVAL else None
            pending_binding = (binding(workspace_id, req_id, payload.action, args)
                               if status == "pending" and payload.action in FILE_ACTIONS else None)
            con.execute(insert(requests).values(result=pending_binding,id=req_id,workspace_id=workspace_id,agent_id=agent["id"],
                        request_key=payload.request_key,credential_epoch=agent["credential_epoch"],runtime_epoch=runtime["epoch"],action=payload.action,customer_id=payload.customer_id,
                        next_status=payload.next_status,tool_args=args,status=status,decision=decision,policy_version=version,
                        created_at=at,approval_expires_at=approval_expires_at))
            audit(con,workspace_id,req_id,"policy.evaluated",agent["id"],
                  {"decision":decision,"reason":reason,"outcome":status,
                   "duration_ms":round((time.perf_counter()-started)*1000, 3),"action":payload.action,"policy_version":version},at)
            row=con.execute(select(requests).where(scoped_request(workspace_id,req_id))).mappings().one()
            if decision != Decision.ALLOW:
                return render(row)
            if row["action"] not in FILE_ACTIONS:
                execute_mock(con,row,at)
                return render(con.execute(select(requests).where(scoped_request(workspace_id,req_id))).mappings().one())
            claim = claim_file(stack, con, row, at, agent)
        return run_claimed_file(row, *claim)

    @app.post("/api/actions")
    def request_action(payload: Action, authorization: str | None = Header(default=None)):
        return execute_action(payload,authorization)

    @app.post("/api/chat")
    def chat(payload:ChatInput, authorization:str|None=Header(default=None)):
        with store.transaction() as con:
            authenticate_agent(con,authorization,current_time())
        if not model_adapter:raise HTTPException(503,"Model integration is not configured")
        if not model_slots.acquire(blocking=False):
            raise HTTPException(429, "Model gateway busy; wait before starting another chat",
                                headers={"Retry-After":"5"})
        messages=[{"role":"system","content":SYSTEM},{"role":"user","content":payload.prompt}]
        try:
            with store.transaction() as con:
                agent=authenticate_agent(con,authorization,current_time())
                runtime=admit(con,agent["workspace_id"],current_time(),"chat")
                if agent["expires_at"]<=current_time():raise HTTPException(401,"Agent credential expired")
                turn_epoch=runtime["epoch"]
            message=model_adapter.complete(messages,True)
            calls=message.get("tool_calls") or []
            if not isinstance(calls,list) or len(calls)>5:raise ValueError("Too many tool calls")
            # Validate the whole provider envelope before allowing any tool execution.
            identifiers = set()
            for call in calls:
                if (not isinstance(call, dict) or call.get("type") != "function"
                        or not isinstance(call.get("id"), str) or not 1 <= len(call["id"]) <= 200
                        or call["id"] in identifiers or not isinstance(call.get("function"), dict)
                        or not isinstance(call["function"].get("name"), str)
                        or not isinstance(call["function"].get("arguments"), str)
                        or len(call["function"]["arguments"]) > 8192):
                    raise ValueError("Invalid tool call envelope")
                identifiers.add(call["id"])
            if not calls:return {"reply":str(message.get("content") or ""),"actions":[]}
            messages.append({"role":"assistant","content":message.get("content"),"tool_calls":calls})
            actions=[]
            for call in calls:
                function=call["function"];name=function["name"]
                try:
                    tool=MODEL_TOOLS[name];args=json.loads(function["arguments"])
                    if not isinstance(args,dict):raise ValueError("Tool args must be an object")
                    action_data={"request_key":uuid4(),"action":tool.action,**tool.action_fields(args)}
                    result=execute_action(Action.model_validate(action_data),authorization,turn_epoch)
                    safe={"id":result["id"],"action":result["action"],"status":result["status"],"decision":result["decision"],"result":result["result"]}
                    actions.append(safe)
                except (ValueError,KeyError,ValidationError,HTTPException):
                    safe={"status":"denied","reason":"Invalid, unauthorized, paused or over-budget tool request"}
                    actions.append(safe)
                messages.append({"role":"tool","tool_call_id":call["id"],"content":json.dumps(safe)})
            with store.transaction() as con:
                agent=authenticate_agent(con,authorization,current_time())
                runtime=current_runtime(con,agent["workspace_id"])
                if runtime["paused"] or runtime["epoch"]!=turn_epoch:
                    return {"reply":"Model turn stopped by workspace emergency pause. Inspect recorded actions.","actions":actions}
            final=model_adapter.complete(messages,False)
            return {"reply":str(final.get("content") or ""),"actions":actions}
        except (httpx.HTTPError,ValueError,TypeError,KeyError,IndexError):
            # Keep any already-recorded decisions visible; do not retry tool actions.
            raise HTTPException(502,"Model request failed; review the audit trail before retrying")
        finally:
            model_slots.release()

    @app.post("/api/approvals/{request_id}")
    def resolve(request_id:str,payload:Resolution,authorization:str|None=Header(default=None)):
        with ExitStack() as stack:
            return resolve_action(stack, request_id, payload, authorization)

    def resolve_action(stack, request_id, payload, authorization):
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
            if row["status"] != "pending":
                raise HTTPException(409,"Request not pending")
            policy=current_policy(con,workspace_id)
            runtime=current_runtime(con,workspace_id)
            at=current_time()
            started = time.perf_counter()
            permitted=(not runtime["paused"] and row["runtime_epoch"]==runtime["epoch"]) and (admin["expires_at"]>at and agent is not None and agent["active"] and agent["expires_at"]>at
                       and row["approval_expires_at"]>at and row["policy_version"]==policy_identifier(policy)
                       and row["credential_epoch"]==agent["credential_epoch"]
                       and evaluate(row["action"],set(json.loads(agent["grants"])),json.loads(policy["rules"]),
                                    row["next_status"],policy["update_status"])==Decision.APPROVAL)
            if row["action"] in FILE_ACTIONS:
                permitted = (permitted and enabled(workspace_id) and
                             row["result"] == binding(workspace_id, request_id, row["action"], row["tool_args"]))
            trace = {"action":row["action"], "policy_version":policy_identifier(policy),
                     "duration_ms":round((time.perf_counter()-started)*1000, 3)}
            if not payload.approve or not permitted:
                reason="rejected" if not payload.approve else "expired" if row["approval_expires_at"]<=at else "runtime paused or reset" if runtime["paused"] or row["runtime_epoch"]!=runtime["epoch"] else "authorization changed"
                con.execute(update(requests).where(scope).values(status="denied", result=None))
                audit(con,workspace_id,request_id,"approval.denied",admin["id"],{**trace,"reason":reason,"outcome":"denied"},at)
                return render(con.execute(select(requests).where(scope)).mappings().one())

            audit(con,workspace_id,request_id,"approval.granted",admin["id"],{**trace,"outcome":"approved"},at)
            if row["action"] not in FILE_ACTIONS:
                execute_mock(con,row,at)
                return render(con.execute(select(requests).where(scope)).mappings().one())
            # Agent, request, policy, runtime and administrator remain locked until
            # commit. The expiry and provision checks above authorize this claim.
            claim = claim_file(stack, con, row, at, agent, admin)
        return run_claimed_file(row, *claim)

    @app.get("/api/audit")
    def history(authorization: str | None = Header(default=None)):
        with store.transaction() as con:
            admin=authenticate_admin(con,authorization,current_time())
            rows=con.execute(select(audit_events).where(audit_events.c.workspace_id==admin["workspace_id"])
                             .order_by(audit_events.c.seq.desc()).limit(200)).mappings().all()
            return [{"seq":r["seq"],"request_id":r["request_id"],"event":r["event"],"actor":r["actor"],
                     "details":json.loads(r["details"]),"created_at":utc_timestamp(r["created_at"])} for r in rows]

    @app.get("/api/audit/search")
    def search_audit(authorization:str|None=Header(default=None),
                     event:str|None=Query(default=None,min_length=1,max_length=48),
                     request_id:str|None=Query(default=None,min_length=1,max_length=36),
                     actor:str|None=Query(default=None,min_length=1,max_length=36),
                     before:int|None=Query(default=None,ge=1,le=9223372036854775807),
                     snapshot:int|None=Query(default=None,ge=0,le=9223372036854775807),
                     limit:int=Query(default=50,ge=1,le=200)):
        with store.transaction() as con:
            admin=authenticate_admin(con,authorization,current_time())
            return audit_page(con,admin["workspace_id"],utc_timestamp,event=event,request_id=request_id,
                              actor=actor,before=before,snapshot=snapshot,limit=limit)

    @app.get("/api/audit/evidence/key")
    def evidence_key(authorization:str|None=Header(default=None)):
        with store.transaction() as con:
            authenticate_admin(con,authorization,current_time())
            return evidence_signer.identity

    @app.get("/api/audit/evidence")
    def evidence_export(authorization:str|None=Header(default=None),
                        event:str|None=Query(default=None,min_length=1,max_length=48),
                        request_id:str|None=Query(default=None,min_length=1,max_length=36),
                        actor:str|None=Query(default=None,min_length=1,max_length=36),
                        before:int|None=Query(default=None,ge=1,le=9223372036854775807),
                        snapshot:int|None=Query(default=None,ge=0,le=9223372036854775807),
                        limit:int=Query(default=200,ge=1,le=500)):
        with store.transaction() as con:
            admin=authenticate_admin(con,authorization,current_time())
            workspace=admin["workspace_id"]
            page=audit_page(con,workspace,utc_timestamp,event=event,request_id=request_id,
                            actor=actor,before=before,snapshot=snapshot,limit=limit)
            manifest={"workspace_id":workspace,"exported_at":utc_timestamp(current_time()),
                      "filters":{"event":event,"request_id":request_id,"actor":actor},
                      "before":before,"limit":limit,"event_count":len(page["events"]),**page}
            return evidence_signer.sign(manifest)

    @app.get("/api/requests/review")
    def review_requests(after: str | None = Query(None, max_length=36),
                        limit: int = Query(25, ge=1, le=100),
                        authorization: str | None = Header(default=None)):
        """Page outstanding work independently of the recent activity window."""
        with store.transaction() as con:
            workspace = authenticate_admin(con, authorization, current_time())["workspace_id"]
            c = requests.c
            scope = and_(c.workspace_id == workspace, c.status.in_(("pending", "outcome_unknown")))
            counts = dict(con.execute(select(c.status, func.count()).where(scope).group_by(c.status)).all())
            query = select(requests).where(scope)
            if after is not None:
                # A concurrent decision can close the cursor row. Its ordering
                # keys remain valid, so look it up without the status filter.
                at = con.execute(select(c.created_at).where(scoped_request(workspace, after))).scalar_one_or_none()
                if at is None:
                    raise HTTPException(404, "Review cursor not found")
                query = query.where(or_(c.created_at < at, and_(c.created_at == at, c.id > after)))
            rows = con.execute(query.order_by(c.created_at.desc(), c.id).limit(limit + 1)).mappings().all()
            return {"pending": counts.get("pending", 0), "unknown": counts.get("outcome_unknown", 0),
                    "rows": [render(row) for row in rows[:limit]],
                    "next": rows[limit-1]["id"] if len(rows) > limit else None}

    @app.get("/api/requests")
    def list_requests(authorization: str | None = Header(default=None)):
        with store.transaction() as con:
            admin=authenticate_admin(con,authorization,current_time())
            return [render(r) for r in con.execute(select(requests).where(requests.c.workspace_id==admin["workspace_id"])
                       .order_by(requests.c.created_at.desc(),requests.c.id).limit(200)).mappings()]

    mount_recovery(app, store, authenticate_admin, current_time, audit, utc_timestamp, activity, enabled)
    mount_runtime(app,store,authenticate_admin,current_time,audit)
    mount_local_management(app,store,authenticate_bootstrap,authenticate_admin,authenticate_agent,current_time,token_hash,audit,render,utc_timestamp)
    return app

def from_environment():
    database=os.environ.get("ACP_DATABASE_URL",os.environ.get("ACP_DB","data/demo-v4.sqlite3"))
    config=OIDCConfig.from_environment()
    return create_app(database,os.environ["ACP_ADMIN_TOKEN"],initialize=not database.startswith("postgresql"),model_adapter=ModelAdapter.from_environment(),oidc_verifier=OIDCVerifier(config) if config else None, allowed_hosts=("127.0.0.1", "localhost", "::1"))
