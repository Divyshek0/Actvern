"""Run a disposable file workflow. Pass --approve-create to explicitly approve the fixed example."""
import argparse
import json
from pathlib import Path
import secrets
import tempfile

from fastapi.testclient import TestClient
import httpx

from app.file_demo import FileDemo
from app.main import create_app
from sdk.actvern_client import ActvernClient


def bootstrap(db, root):
    with TestClient(create_app(str(db), root)) as api:
        ws = api.post("/api/workspaces", headers={"Authorization":"Bearer "+root},
                      json={"name":"Disposable files"}).raise_for_status().json()
        admin = {"Authorization":"Bearer "+ws["admin_token"]}
        token = api.post("/api/agents", headers=admin, json={"name":"File demo",
                         "grants":["file.list","file.read","file.create"]}).raise_for_status().json()["token"]
        return ws["id"], admin, token


def local_sdk(api, token):
    # In-process HTTP transport. Use the normal SDK loopback transport for a running API.
    def forward(request):
        return api.request(request.method,request.url.raw_path.decode(),
                           headers={"Authorization":request.headers["Authorization"],
                                    "Content-Type":"application/json"},content=request.content)
    return ActvernClient(token,transport=httpx.MockTransport(forward))


def run(approve):
    with tempfile.TemporaryDirectory() as folder:
        db = Path(folder)/"demo.db"
        root = secrets.token_urlsafe(32)
        workspace, admin, token = bootstrap(db, root)
        files = FileDemo.provision(workspace,folder)
        (files.root/"input.txt").write_text("Untrusted sample", encoding="utf-8")
        with TestClient(create_app(str(db),root,files=files)) as api, local_sdk(api,token) as client:
            listed = client.request("file.list")
            read = client.request("file.read",tool_args={"name":"input.txt"})
            if listed["result"]["names"] != ["input.txt"] or read["result"]["text"] != "Untrusted sample":
                raise RuntimeError("Unexpected read result")
            args = {"name":"output.txt","content":"Hello from Actvern"}
            handle = client.prepare("file.create",tool_args=args)
            held = client.submit(handle)
            if held["status"]!="pending" or held["tool_args"]!=args or (files.root/"output.txt").exists():
                raise RuntimeError("Unexpected approval state")
            api.post("/api/approvals/"+held["id"], headers=admin,json={"approve":approve}).raise_for_status()
            final = client.reconcile(handle)
            if final["status"] != ("executed" if approve else "denied"):
                raise RuntimeError("Unexpected outcome. Stop and inspect the record.")
            if approve:
                if client.request("file.read",tool_args={"name":"output.txt"})["result"]["text"]!=args["content"]:
                    raise RuntimeError("Readback failed")
            elif (files.root/"output.txt").exists():
                raise RuntimeError("Rejected file exists")
            return {"list":listed["status"],"read":read["status"],"decision":held["decision"],
                    "create":final["status"],"readback_verified":approve}


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--approve-create",action="store_true",
                        help="Approve exactly output.txt containing 'Hello from Actvern' in a new temporary workspace")
    print(json.dumps(run(parser.parse_args().approve_create)))
