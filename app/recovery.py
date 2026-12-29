"""Operator observations never mutate requests or confer dispatch authority."""
from contextlib import contextmanager
import json
import os
from threading import Lock
from typing import Literal
from uuid import UUID, uuid4

from fastapi import Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from .runtime_controls import current_runtime
from .store import audit_events, requests
from .tool_registry import FILE_ACTIONS


class FileActivity:
    """Positive local observations only. A different worker can never infer death."""

    def __init__(self):
        self._lock = Lock()
        self._active = set()
        self._pid = os.getpid()
        self._worker = str(uuid4())

    def snapshot(self):
        with self._lock:
            if self._pid != os.getpid():  # a preloaded app forked before serving
                self._pid = os.getpid()
                self._worker = str(uuid4())
                self._active.clear()
            return self._worker, self._active.copy()

    @contextmanager
    def track(self, workspace, rid):
        owner, _ = self.snapshot()
        attempt = str(uuid4())
        key = (workspace, rid, attempt)
        with self._lock:
            self._active.add(key)
        try:
            yield {"owner": owner, "attempt": attempt}
        finally:
            with self._lock:
                self._active.discard(key)


class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    expected_seq: int = Field(ge=1)
    reason: Literal["reviewed_unresolved", "provision_retired"]
    runtime_version: int | None = Field(default=None, ge=1)
    offline_confirmed: bool = False


def event_ids(raw):
    """Older and incomplete claims provide no worker evidence."""
    try:
        details = json.loads(raw)
        return str(UUID(details["owner"])), str(UUID(details["attempt"]))
    except (KeyError, TypeError, ValueError, AttributeError):
        return None, None


def mount_recovery(app, store, auth, clock, audit, stamp, activity, enabled):
    def snapshot(con, workspace):
        # Claim registration happens while holding this same runtime lock.
        runtime = current_runtime(con, workspace)
        worker, active = activity.snapshot()
        local = {(rid, attempt) for ws, rid, attempt in active if ws == workspace}
        return {"worker": worker, "active_here": len(local), "paused": runtime["paused"],
                "version": runtime["version"], "provision_loaded": enabled(workspace)}, local

    @app.get("/api/recovery/drain")
    def drain(authorization: str | None = Header(default=None)):
        with store.transaction() as con:
            admin = auth(con, authorization, clock())
            return snapshot(con, admin["workspace_id"])[0]

    def details(con, workspace, rid):
        row = con.execute(select(requests.c.action, requests.c.status, requests.c.policy_version).where(
            requests.c.workspace_id == workspace, requests.c.id == rid).with_for_update()).mappings().first()
        if row is None or row["action"] not in FILE_ACTIONS:
            raise HTTPException(404, "File request unavailable")
        if row["status"] != "outcome_unknown":
            raise HTTPException(409, "Request changed. Refresh the original request.")
        drain, local = snapshot(con, workspace)
        # Read all events for this request, not the dashboard's recent window.
        events = con.execute(select(audit_events).where(
            audit_events.c.workspace_id == workspace, audit_events.c.request_id == rid
        ).order_by(audit_events.c.seq)).mappings().all()
        claims = [e for e in events if e["event"] == "tool.claimed"]
        claim = claims[0] if len(claims) == 1 else None
        owner, attempt = event_ids(claim["details"]) if claim else (None, None)
        state = "unconfirmed"
        if owner == drain["worker"] and (rid, attempt) in local:
            state = "in_flight"
        elif attempt and any(e["event"] == "tool.outcome_unknown" and e["seq"] > claim["seq"]
                             and event_ids(e["details"]) == (owner, attempt) for e in events):
            state = "returned"

        observations = []
        for event in events:
            if event["event"] == "recovery.observed":
                observations.append({"seq": event["seq"], "actor": event["actor"],
                                     "at": stamp(event["created_at"]),
                                     "reason": json.loads(event["details"])["reason"]})
        reasons = {item["reason"] for item in observations}
        can_retire = bool(attempt and drain["paused"] and not drain["provision_loaded"]
                          and not local and "provision_retired" not in reasons)
        return {**row, "id": rid, "seq": events[-1]["seq"] if events else 0,
                "owner": owner, "attempt": attempt, "activity": state,
                "claimed_at": stamp(claim["created_at"]) if claim else None,
                "observed_at": stamp(clock()), "drain": drain, "observations": observations,
                "can_review": bool(events and not observations and state != "in_flight"),
                "can_retire": can_retire}

    @app.get("/api/recovery/{rid}")
    def inspect_file(rid: str, authorization: str | None = Header(default=None)):
        with store.transaction() as con:
            admin = auth(con, authorization, clock())
            return details(con, admin["workspace_id"], rid)

    @app.post("/api/recovery/{rid}")
    def observe(rid: str, payload: Observation, authorization: str | None = Header(default=None)):
        with store.transaction() as con:
            admin = auth(con, authorization, clock())
            workspace = admin["workspace_id"]
            item = details(con, workspace, rid)
            retiring = payload.reason == "provision_retired"
            if retiring:
                allowed = (item["can_retire"] and payload.offline_confirmed
                           and payload.runtime_version == item["drain"]["version"])
            else:
                allowed = item["can_review"] and not payload.offline_confirmed and payload.runtime_version is None
            if not allowed or payload.expected_seq != item["seq"] or admin["expires_at"] <= clock():
                raise HTTPException(409, "Observation unavailable. Refresh the original request.")
            audit(con, workspace, rid, "recovery.observed", admin["id"],
                  {"reason": payload.reason, "attempt": item["attempt"], "owner": item["owner"],
                   "prior_seq": item["seq"], "runtime_version": item["drain"]["version"],
                   "offline_confirmed": payload.offline_confirmed}, clock())
            return details(con, workspace, rid)
