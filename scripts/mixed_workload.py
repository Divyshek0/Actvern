"""Bounded process contention experiment, with a frozen quota clock."""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
import multiprocessing
import os
import platform
import secrets
import tempfile
import time
import uuid
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url
from app.main import create_app
from app.store import make_engine, SCHEMA_REVISION
from scripts.benchmark_gateway import percentile
from sdk.actvern_client import retry_after


@contextmanager
def isolated_database(backend):
    if backend == "sqlite":
        with tempfile.TemporaryDirectory() as folder:
            yield str(Path(folder)/"bench.db")
        return
    url = make_url(os.environ["ACTVERN_TEST_POSTGRES_URL"])
    if url.drivername not in ("postgresql","postgresql+psycopg") or url.host not in ("127.0.0.1","::1") or url.query:
        raise ValueError("Use an explicit loopback PostgreSQL test database")
    schema = "bench_" + uuid.uuid4().hex
    engine = make_engine(url.render_as_string(hide_password=False))
    try:
        with engine.begin() as con:
            con.exec_driver_sql("CREATE SCHEMA " + schema)
        try:
            yield url.update_query_dict({"options":"-csearch_path="+schema}).render_as_string(hide_password=False)
        finally:
            with engine.begin() as con:
                con.exec_driver_sql("DROP SCHEMA " + schema + " CASCADE")
    finally:
        engine.dispose()


def setup_workspace(client, root, limit):
    ws = client.post("/api/workspaces", headers={"Authorization":"Bearer "+root},json={"name":"Synthetic"}).raise_for_status().json()
    admin = {"Authorization":"Bearer "+ws["admin_token"]}
    agent = client.post("/api/agents", headers=admin,json={"name":"Worker","grants":["system.time","customer.update"]}).raise_for_status().json()
    auth = {"Authorization":"Bearer "+agent["token"]}
    client.put("/api/runtime",headers=admin,json={"expected_version":1,"paused":False,
               "action_limit":limit,"chat_limit":1}).raise_for_status()
    held = client.post("/api/actions", headers=auth, json={"action":"customer.update","customer_id":"demo-001",
                       "next_status":"inactive","request_key":"held-action"}).raise_for_status().json()
    return admin, auth, held["id"]


def initialize(barrier):
    global gate
    gate = barrier


def worker(db, root, spaces, index, workers, total):
    samples = []
    duplicate_ids = []
    with TestClient(create_app(db,root,clock=lambda:1700000000)) as client:
        def post(kind, path, auth, body):
            start = time.perf_counter()
            response = client.post(path, headers=auth, json=body)
            if kind == "duplicate":
                duplicate_ids.append(response.json().get("id"))
            samples.append((kind,response.status_code,retry_after(response),(time.perf_counter()-start)*1000,
                            response.json().get("status")))
        gate.wait(timeout=45)
        start = time.perf_counter()
        for admin, agent, held in spaces:
            gate.wait(timeout=30)
            post("duplicate","/api/actions",agent,{"action":"system.time","request_key":"common-key"})
            gate.wait(timeout=30)
            post("approval","/api/approvals/"+held,admin,{"approve":True})
        gate.wait(timeout=30)
        for i in range(index,total,workers):
            action = "system.time" if (i//2)%2 == 0 else "customer.delete"
            body = {"action":action,"request_key":f"synthetic-{i}"}
            if action.startswith("customer"):
                body["customer_id"]="demo-001"
            post(action,"/api/actions",spaces[(i//workers+index)%2][1],body)
        return start,time.perf_counter(),samples,duplicate_ids


def run(backend, workers, total):
    if backend not in ("sqlite","postgres") or not 2 <= workers <= 4 or not 8 <= total <= 100:
        raise ValueError("Outside experiment bounds")
    root = secrets.token_urlsafe(32)
    limit = 2 + total//4
    ctx = multiprocessing.get_context("spawn")
    with isolated_database(backend) as db, TestClient(create_app(db,root,clock=lambda:1700000000)) as client:
        spaces = [setup_workspace(client,root,limit) for _ in range(2)]
        with ProcessPoolExecutor(workers,mp_context=ctx,initializer=initialize,initargs=(ctx.Barrier(workers),)) as pool:
            jobs = [pool.submit(worker,db,root,spaces,i,workers,total) for i in range(workers)]
            runs = [job.result(timeout=120) for job in jobs]
        elapsed = max(r[1] for r in runs)-min(r[0] for r in runs)
        samples = [sample for _,_,batch,_ in runs for sample in batch]
        latency = [s[3] for s in samples]
        counts = Counter(f"{kind}/{code}" for kind,code,*_ in samples)
        checks = []
        for i,(admin,_,held) in enumerate(spaces):
            duplicates = {r[3][i] for r in runs}
            rows = client.get("/api/requests",headers=admin).json()
            events = client.get("/api/audit",headers=admin).json()
            executions = Counter(e["request_id"] for e in events if e["event"]=="tool.executed")
            usage = client.get("/api/runtime",headers=admin).json()["actions_used"]
            checks.append(len(rows)==usage==limit and executions[held]==1 and
                          len(duplicates)==1 and executions[next(iter(duplicates))]==1 and
                          sum(e["event"]=="approval.granted" for e in events)==1 and
                          all(executions[r["id"]]==int(r["status"]=="executed") for r in rows))
        errors = sum(not (code==200 and status==("denied" if kind=="customer.delete" else "executed")
                          or kind=="approval" and code==409
                          or kind in ("system.time","customer.delete") and code==429 and delay is not None)
                     for kind,code,delay,_,status in samples)
        passed = (all(checks) and not errors and counts["approval/200"]==2 and counts["duplicate/200"]==2*workers
                  and sum(s[1]==429 for s in samples)==total-2*(limit-2))
        return {"passed":passed,"backend":backend,"db_version":client.app.state.store.engine.dialect.server_version_info,
                "app":client.app.version,"schema":SCHEMA_REVISION,"python":platform.python_version(),
                "os":platform.system()+" "+platform.release(),"logical_cpus":os.cpu_count(),
                "process_limit":4,"unique_load_limit":100,"per_process_concurrency":1,
                "processes":workers,"workspaces":2,"agents_per_workspace":1,"minute_cap":limit,
                "unique_load":total,"calls":len(samples),"elapsed_s":round(elapsed,5),
                "calls_per_s":round(len(samples)/elapsed,2),"latency_ms":{f"p{p}":round(percentile(latency,p/100),3) for p in (50,95,99)},
                "responses":dict(counts),"retry_after_seconds":dict(Counter(s[2] for s in samples if s[1]==429)),
                "unexpected":errors,"workspace_checks":checks,
                "scope":"ASGI TestClient, one frozen minute, includes rejected calls and synchronization, excludes setup and HTTP transport"}
