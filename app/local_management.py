"""Local-first operator management and safe, non-executing policy replay."""
import json
import secrets
import uuid
from collections import Counter
from typing import Literal
from fastapi import Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import and_, insert, select, update

from .policy import ACTIONS, POLICY_VERSION, baseline, evaluate, valid_rules
from .store import workspaces, administrators, agents, requests, workspace_policies, policy_history

ActionName=Literal["customer.read","customer.update","customer.delete","system.time","math.calculate"]
RuleDecision=Literal["allow","approval_required","deny"]

class PolicyCandidate(BaseModel):
    model_config=ConfigDict(extra="forbid")
    rules:dict[ActionName,RuleDecision]=Field(max_length=5)
    @model_validator(mode="after")
    def validate_floor(self):
        if not valid_rules(self.rules):
            raise ValueError("Workspace policies cannot weaken the built-in safety floor")
        return self

class PolicyEdit(PolicyCandidate):
    expected_version:int=Field(ge=1)

class RotateInput(BaseModel):
    model_config=ConfigDict(extra="forbid")
    ttl_seconds:int=Field(default=3600,ge=60,le=86400)

def current_policy(con,workspace_id,*,lock=True):
    query=select(workspace_policies).where(workspace_policies.c.workspace_id==workspace_id)
    if lock:query=query.with_for_update()
    row=con.execute(query).mappings().first()
    if row is None:raise HTTPException(503,"Workspace policy is not initialized")
    return row

def policy_identifier(row):
    return f"{POLICY_VERSION}:{row['version']}"

def seed_policy(con,workspace_id,actor,at):
    con.execute(insert(workspace_policies).values(workspace_id=workspace_id,version=1,rules="{}",updated_at=at))
    con.execute(insert(policy_history).values(workspace_id=workspace_id,version=1,rules="{}",actor=actor,created_at=at))

def mount_local_management(app,store,authenticate_bootstrap,authenticate_admin,authenticate_agent,clock,digest,audit,render,utc_timestamp):
    def describe(row):
        return {"version":row["version"],"policy_version":policy_identifier(row),"rules":json.loads(row["rules"]),"baseline":{k:baseline(k) for k in sorted(ACTIONS)},"updated_at":utc_timestamp(row["updated_at"])}
    @app.get("/api/workspaces")
    def workspace_list(authorization:str|None=Header(default=None)):
        authenticate_bootstrap(authorization)
        with store.transaction() as con:
            rows=con.execute(select(workspaces).order_by(workspaces.c.created_at.desc(),workspaces.c.id)).mappings().all()
            return [{"id":r["id"],"name":r["name"],"created_at":utc_timestamp(r["created_at"])} for r in rows]

    @app.post("/api/workspaces/{workspace_id}/recover")
    def recover(workspace_id:str,authorization:str|None=Header(default=None)):
        """Root recovery replaces local admin sessions, preserving workspace records."""
        authenticate_bootstrap(authorization)
        token=secrets.token_urlsafe(32);at=clock();admin_id=str(uuid.uuid4())
        with store.transaction() as con:
            workspace=con.execute(select(workspaces).where(workspaces.c.id==workspace_id).with_for_update(key_share=True)).mappings().first()
            if not workspace:raise HTTPException(404,"Workspace not found")
            con.execute(update(administrators).where(and_(administrators.c.workspace_id==workspace_id,administrators.c.oidc_membership_id.is_(None))).values(active=False))
            con.execute(insert(administrators).values(id=admin_id,workspace_id=workspace_id,token_hash=digest(token),expires_at=at+86400,active=True))
            audit(con,workspace_id,None,"workspace.admin_recovered","bootstrap",{},at)
        return {"id":workspace_id,"name":workspace["name"],"admin_token":token,"admin_expires_at":utc_timestamp(at+86400)}

    @app.post("/api/agents/{agent_id}/rotate")
    def rotate(agent_id:str,payload:RotateInput,authorization:str|None=Header(default=None)):
        token=secrets.token_urlsafe(32)
        with store.transaction() as con:
            at=clock();admin=authenticate_admin(con,authorization,at);workspace=admin["workspace_id"]
            scope=and_(agents.c.workspace_id==workspace,agents.c.id==agent_id)
            row=con.execute(select(agents).where(scope).with_for_update()).mappings().first()
            if not row:raise HTTPException(404,"Agent not found")
            if not row["active"]:raise HTTPException(409,"Revoked agents cannot be rotated")
            epoch=row["credential_epoch"]+1
            con.execute(update(agents).where(scope).values(token_hash=digest(token),expires_at=at+payload.ttl_seconds,credential_epoch=epoch))
            audit(con,workspace,None,"agent.rotated",admin["id"],{"agent_id":agent_id,"credential_epoch":epoch},at)
        return {"id":agent_id,"workspace_id":workspace,"token":token,"expires_at":utc_timestamp(at+payload.ttl_seconds)}

    @app.get("/api/actions/{request_id}")
    def action_status(request_id:str,authorization:str|None=Header(default=None)):
        with store.transaction() as con:
            at=clock();agent=authenticate_agent(con,authorization,at)
            row=con.execute(select(requests).where(and_(requests.c.workspace_id==agent["workspace_id"],requests.c.agent_id==agent["id"],requests.c.id==request_id))).mappings().first()
            if row is None:raise HTTPException(404,"Request not found")
            return render(row)

    @app.get("/api/policies")
    def get_policy(authorization:str|None=Header(default=None)):
        with store.transaction() as con:
            admin=authenticate_admin(con,authorization,clock())
            row=current_policy(con,admin["workspace_id"],lock=False)
            return describe(row)

    @app.get("/api/policies/history")
    def get_policy_history(authorization:str|None=Header(default=None)):
        with store.transaction() as con:
            admin=authenticate_admin(con,authorization,clock())
            rows=con.execute(select(policy_history).where(policy_history.c.workspace_id==admin["workspace_id"]).order_by(policy_history.c.version.desc()).limit(100)).mappings()
            return [{"version":r["version"],"rules":json.loads(r["rules"]),"actor":r["actor"],"created_at":utc_timestamp(r["created_at"])} for r in rows]

    @app.put("/api/policies")
    def update_policy(payload:PolicyEdit,authorization:str|None=Header(default=None)):
        with store.transaction() as con:
            at=clock();admin=authenticate_admin(con,authorization,at);workspace=admin["workspace_id"]
            row=current_policy(con,workspace)
            if row["version"]!=payload.expected_version:raise HTTPException(409,"Policy changed; refresh before publishing")
            version=row["version"]+1;rules=json.dumps(payload.rules,sort_keys=True)
            con.execute(update(workspace_policies).where(workspace_policies.c.workspace_id==workspace).values(version=version,rules=rules,updated_at=at))
            con.execute(insert(policy_history).values(workspace_id=workspace,version=version,rules=rules,actor=admin["id"],created_at=at))
            audit(con,workspace,None,"policy.published",admin["id"],{"version":version},at)
            return describe(current_policy(con,workspace,lock=False))

    @app.post("/api/policies/preview")
    def preview_policy(payload:PolicyCandidate,authorization:str|None=Header(default=None)):
        """Pure policy simulation: no tool execution or new authorization."""
        with store.transaction() as con:
            at=clock();admin=authenticate_admin(con,authorization,at);workspace=admin["workspace_id"]
            policy=current_policy(con,workspace,lock=False)
            rows=con.execute(select(requests.c.id,requests.c.action,requests.c.decision,requests.c.policy_version,agents.c.grants,agents.c.active,agents.c.expires_at)
                .select_from(requests.join(agents,and_(requests.c.agent_id==agents.c.id,requests.c.workspace_id==agents.c.workspace_id)))
                .where(requests.c.workspace_id==workspace).order_by(requests.c.created_at.desc(),requests.c.id).limit(100)).mappings().all()
            samples=[];current=Counter();candidate=Counter()
            for row in rows:
                granted=set(json.loads(row["grants"])) if row["active"] and row["expires_at"]>at else set()
                before=evaluate(row["action"],granted,json.loads(policy["rules"]))
                after=evaluate(row["action"],granted,payload.rules)
                current[before]+=1;candidate[after]+=1
                samples.append({"request_id":row["id"],"action":row["action"],"recorded_decision":row["decision"],"current_decision":before,"candidate_decision":after,"changed":before!=after})
            return {"current_version":policy["version"],"samples":len(samples),"changed":sum(r["changed"] for r in samples),"current":dict(current),"candidate":dict(candidate),"requests":samples,"executed_tools":0}
