"""Offline developer walkthrough with an ephemeral signing identity and temporary SQLite."""
import argparse
import json
import os
from pathlib import Path
import platform
import secrets
import sqlite3
import sys
import tempfile
from unittest.mock import patch

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from app.audit_evidence import verify_evidence
from app.main import create_app
from app.policy import POLICY_VERSION
from app.store import SCHEMA_REVISION
from scripts.backup_local import backup
from scripts.restore_local import restore
from scripts.fake_connector import ConnectorDrill, Definition, FakeConnector


def migrate(db):
    with patch.dict(os.environ, {"ACP_DATABASE_URL":str(db)}):
        command.upgrade(Config("alembic.ini"), "head")


def bearer(token):
    return {"Authorization":"Bearer "+token}


def run(preflight=False, snapshot=None):
    checks = []
    report = {"case_version":"local-lab-v1","policy_engine":POLICY_VERSION,"schema":SCHEMA_REVISION,
              "environment":{"os":platform.system(),"python":platform.python_version(),"sqlite":sqlite3.sqlite_version},
              "checks":checks,"passed":False,
              "scope":"Disposable synthetic SQLite. No external model, service, DPAPI or historical integrity assurance."}
    def check(name, ok, remedy):
        checks.append({"step":name,"passed":bool(ok)})
        if not ok:
            checks[-1]["remedy"] = remedy
            raise ValueError("check failed")

    stage = "Check Python 3.12+, installed requirements and repository working directory"
    try:
        check("Runtime and migration files", sys.version_info >= (3,12) and Path("alembic.ini").is_file(), stage)
        with tempfile.TemporaryDirectory() as folder:
            db, snap, copy = [Path(folder)/name for name in ("lab.db","snapshot.db","recovered.db")]
            root = secrets.token_urlsafe(32)
            stage = "Check temporary directory permissions and Alembic revision"
            migrate(db)
            with TestClient(create_app(str(db), root, initialize=False)) as client:
                report["software"] = client.app.version
                check("Fresh migration and local health",client.get("/health").status_code==200,stage)
                check("Reject foreign Host and Origin",client.get("/health",headers={"Host":"invalid.example"}).status_code==400
                      and client.get("/health",headers={"Origin":"https://invalid.example"}).status_code==403,
                      "Inspect the loopback request guard")
                if snapshot is not None:
                    stage = "Use a verified SQLite backup at the current revision with compatible policies and saved cases"
                    restore(Path(snapshot), copy)
                    check("Snapshot can be staged and validated",copy.is_file(),stage)
                if preflight or snapshot is not None:
                    report["passed"] = True
                    return report
                stage = "Inspect synthetic workspace initialization and scoped grants"
                def call(method,path,headers,body=None):
                    return client.request(method,"/api/"+path,headers=headers,json=body).raise_for_status().json()
                ws = call("POST","workspaces",bearer(root),{"name":"Lab"})
                admin = bearer(ws["admin_token"])
                def agent(grants):
                    return bearer(call("POST","agents",admin,{"name":"Lab","grants":grants})["token"])
                auth = agent(["customer.update"])
                def submit(key, headers=auth):
                    return call("POST","actions",headers,{"action":"customer.update","customer_id":"demo-001",
                                                          "next_status":"inactive","request_key":key})
                denied = submit("ungranted-case",agent([]))
                held = submit("approval-case")
                rid = held["id"]
                check("No grant denies, granted update waits",denied["status"]=="denied" and held["status"]=="pending",stage)
                stage = "Check the case snapshot, policy floor and side-effect-free preview"
                call("PUT","policies/cases/"+rid,admin,{"expected":"approval_required"})
                preview = call("POST","policies/preview",admin,{"rules":{},"update_status":"active"})
                case = preview["cases"][0]
                report["policy_version"] = held["policy_version"]
                report["decision"] = {k:case[k] for k in ("action","current_decision","current_reason","candidate_decision","candidate_reason")}
                check("Restrictive shadow fails saved expectation without executing",
                      not case["passed"] and case["candidate_decision"]=="deny" and preview["executed_tools"]==0
                      and call("GET","policies",admin)["version"]==preview["current_version"]==1,stage)
                stage = "Inspect gateway approval state and fake connector contract"
                fake = FakeConnector()
                drill = ConnectorDrill(lambda key:call("GET","actions/"+key,auth),fake)
                check("Untrusted description cannot release hold",drill.dispatch(rid)=="blocked" and fake.calls==0,stage)
                approved = call("POST","approvals/"+rid,admin,{"approve":True})
                check("Administrator approval executes original synthetic operation",approved["status"]=="executed",stage)
                fake.definition = Definition(version=2)
                check("Changed definition blocks dispatch",drill.dispatch(rid)=="blocked" and fake.calls==0,stage)
                fake.definition = Definition()
                check("Timeout remains uncertain on duplicate",drill.dispatch(rid)=="uncertain" and
                      drill.dispatch(rid)=="uncertain" and fake.calls==1,stage)
                check("Reconcile by reading the fake ledger",drill.reconcile(rid)=="confirmed" and fake.calls==1,stage)
                report["timeout_recovery"] = {
                    "observed":["effect written", "response lost", "uncertain", "duplicate suppressed",
                                "same ID and value confirmed in fake ledger"],
                    "dispatch_count":fake.calls,
                    "gateway":"Keep the original handle. Call client.reconcile(handle) with the same agent and installation. This only reads.",
                    "record_found":"Use the recorded result or denial. For pending, wait for review and call client.resume(id).",
                    "no_record":"Stay uncertain. Check the agent and database, wait and look up again. Never generate a replacement key.",
                    "conflict":"Stop on 409. Compare the saved parameters with the original intent.",
                    "external_effect":"Check an independent receipt for the same operation and value. Missing or conflicting evidence needs operator review. Do not redispatch."
                }
                report["approval_path"] = ["pending","approval.granted","tool.executed"]
                stage = "Inspect local evidence encoding and signing identity"
                fingerprint = call("GET","audit/evidence/key",admin)["fingerprint"]
                bundle = call("GET","audit/evidence",admin)
                path = [e["event"] for e in reversed(bundle["manifest"]["events"]) if e["request_id"]==rid]
                check("Verify signed audit and approval order",verify_evidence(bundle,fingerprint) and
                      path[-2:]==report["approval_path"][1:],stage)
                call("PUT","policies",admin,{"rules":{"system.time":"deny"},"expected_version":1})
                pending = submit("restore-pending")
                check("Create a second hold before backup",pending["status"]=="pending",stage)
            stage = "Check backup integrity, schema and new recovery destination"
            backup(db,snap)
            restore(snap,copy)
            with TestClient(create_app(str(copy),root,initialize=False)) as recovered:
                check("Old agent and administrator credentials revoked",
                      recovered.get("/api/actions/"+rid,headers=auth).status_code==401 and
                      recovered.get("/api/workspace",headers=admin).status_code==401,stage)
                fresh = recovered.post("/api/workspaces/"+ws["id"]+"/recover",headers=bearer(root)).raise_for_status().json()
                new = bearer(fresh["admin_token"])
                def read(path):
                    return recovered.get("/api/"+path,headers=new).raise_for_status().json()
                check("Restore paused with policy retained and prior hold denied",
                      read("runtime")["paused"] and read("policies")["rules"]=={"system.time":"deny"} and
                      any(r["id"]==pending["id"] and r["status"]=="denied" for r in read("requests")),stage)
        report["passed"] = True
    except Exception:
        if not checks or checks[-1]["passed"]:
            checks.append({"step":"Walkthrough stopped","passed":False,"remedy":stage})
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preflight",action="store_true")
    parser.add_argument("--snapshot",type=Path,help="Preflight a private SQLite backup in a temporary recovery copy")
    args = parser.parse_args()
    result = run(args.preflight, args.snapshot)
    print(json.dumps(result,indent=2))
    sys.exit(int(not result["passed"]))
