"""Smoke test the launcher-created persistent data using two server restarts."""
import os,sys,subprocess,time,urllib.request,json
from contextlib import contextmanager

port=8767
token=os.environ["ACP_ADMIN_TOKEN"]
root_headers={"Authorization":"Bearer "+token,"Content-Type":"application/json"}

@contextmanager
def server():
    process=subprocess.Popen([sys.executable,"-m","uvicorn","app.main:from_environment","--factory",
                              "--host","127.0.0.1","--port",str(port)],env=os.environ.copy())
    try:
        for _ in range(150):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/health",timeout=.4) as r:
                    assert json.load(r)["status"]=="ok";break
            except OSError:time.sleep(.1)
        else:raise RuntimeError("Local Windows app failed to start")
        yield
    finally:
        process.terminate();process.wait(timeout=10)

def call(path,method="GET",body=None,headers=root_headers):
    req=urllib.request.Request(f"http://127.0.0.1:{port}"+path,data=json.dumps(body).encode() if body is not None else None,method=method,headers=headers)
    with urllib.request.urlopen(req,timeout=10) as r:return json.load(r)

with server():
    workspace=call("/api/workspaces","POST",{"name":"Windows persistence smoke"})
    admin={"Authorization":"Bearer "+workspace["admin_token"],"Content-Type":"application/json"}
    agent=call("/api/agents","POST",{"name":"Windows test agent","grants":["system.time"]},admin)
    data=call("/api/actions","POST",{"request_key":"windows-demo-001","action":"system.time"},{"Authorization":"Bearer "+agent["token"],"Content-Type":"application/json"})
    assert data["status"]=="executed"
    runtime=call("/api/runtime",headers=admin)
    paused=call("/api/runtime","PUT",{"expected_version":runtime["version"],"paused":True,"action_limit":33,"chat_limit":4},admin)
    assert paused["paused"]
with server():
    found=call("/api/workspaces")
    assert any(w["id"]==workspace["id"] for w in found)
    restored=call("/api/workspaces/"+workspace["id"]+"/recover","POST",{})
    admin={"Authorization":"Bearer "+restored["admin_token"],"Content-Type":"application/json"}
    runtime=call("/api/runtime",headers=admin)
    assert runtime["paused"] and runtime["action_limit"]==33 and runtime["chat_limit"]==4
    requests=call("/api/requests",headers=admin)
    assert any(r["id"]==data["id"] and r["status"]=="executed" for r in requests)
print("Windows local persistence passed after two server launches; no credentials printed.")
