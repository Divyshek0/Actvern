"""Workspace-scoped, transactionally enforced fixed-minute admission budgets."""
from fastapi import Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import insert, select, update
from .store import runtime_controls

class RuntimeEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1, strict=True)
    paused: bool = Field(strict=True)
    action_limit: int = Field(ge=1, le=1000, strict=True)
    chat_limit: int = Field(ge=1, le=120, strict=True)

def seed_runtime(con, workspace):
    con.execute(insert(runtime_controls).values(workspace_id=workspace))

def current_runtime(con, workspace, *, lock=True):
    query = select(runtime_controls).where(runtime_controls.c.workspace_id==workspace)
    if lock:
        query = query.with_for_update()
    row = con.execute(query).mappings().first()
    if row is None:
        raise HTTPException(503,"Workspace runtime controls not initialized")
    return dict(row)

def window(row, at):
    # Do not refill a previously used window on a backward clock jump.
    start=max(row["window_start"], at - at % 60)
    return start, row["actions_used"] if start==row["window_start"] else 0, row["chats_used"] if start==row["window_start"] else 0

def describe(row, at):
    start, actions, chats = window(row, at)
    return {**{key:row[key] for key in ("version","epoch","paused","action_limit","chat_limit")},
            "actions_used":actions, "chats_used":chats, "window_resets_at":start+60}

def admit(con, workspace, at, kind):
    """Caller must hold its agent lock. Row lock makes limits shared across agents/processes."""
    row=current_runtime(con,workspace)
    if row["paused"]:
        raise HTTPException(423,"Workspace execution is paused. Contact its administrator.")
    start, actions, chats=window(row,at)
    used,limit=(actions,row["action_limit"]) if kind=="action" else (chats,row["chat_limit"])
    if used>=limit:
        raise HTTPException(429,"Workspace "+kind+" budget exhausted",
                            headers={"Retry-After":str(max(1,start+60-at))})
    con.execute(update(runtime_controls).where(runtime_controls.c.workspace_id==workspace)
                .values(window_start=start,actions_used=actions+(kind=="action"),chats_used=chats+(kind=="chat")))
    return row

def mount_runtime(app,store,auth_admin,clock,audit):
    @app.get("/api/runtime")
    def status(authorization:str|None=Header(default=None)):
        with store.transaction() as con:
            admin=auth_admin(con,authorization,clock())
            return describe(current_runtime(con,admin["workspace_id"],lock=False),clock())

    @app.put("/api/runtime")
    def configure(payload:RuntimeEdit,authorization:str|None=Header(default=None)):
        with store.transaction() as con:
            admin=auth_admin(con,authorization,clock());workspace=admin["workspace_id"]
            row=current_runtime(con,workspace)
            if row["version"]!=payload.expected_version:
                raise HTTPException(409,"Runtime settings changed; refresh first")
            epoch=row["epoch"]+int(payload.paused and not row["paused"])
            fields={"version":row["version"]+1,"epoch":epoch,"paused":payload.paused,
                    "action_limit":payload.action_limit,"chat_limit":payload.chat_limit}
            con.execute(update(runtime_controls).where(runtime_controls.c.workspace_id==workspace).values(**fields))
            audit(con,workspace,None,"runtime.paused" if payload.paused and not row["paused"] else
                  "runtime.resumed" if row["paused"] and not payload.paused else "runtime.configured",
                  admin["id"],fields,clock())
            return describe(current_runtime(con,workspace,lock=False),clock())
