"""Disposable operator dashboard. The launcher never calls the approval endpoint."""
import argparse
from contextlib import contextmanager
import csv
import io
import json
from pathlib import Path
import secrets
import socket
import tempfile
import threading
import time
import webbrowser

from fastapi import Header, HTTPException
import uvicorn

from app.file_demo import FileDemo
from app.main import create_app
from scripts.file_demo import bootstrap
from sdk.actvern_client import ActvernClient


def fixture(folder):
    root = secrets.token_urlsafe(32)
    db = str(Path(folder)/"demo.sqlite3")
    workspace, admin, token = bootstrap(db,root)
    files = FileDemo.provision(workspace,folder)
    (files.root/"brief.txt").write_text(
        "Create restock.txt. Sort items below target by name. Write one line per item "
        "as item: shortage with a final LF. No heading.", encoding="ascii")
    rows = ["item,stock,target"]
    for item, stock, target in [("notebooks",2,12),("clips",5,18),("pencils",6,10),("erasers",9,8)]:
        rows.append(f"{item},{stock+secrets.randbelow(7)},{target}")
    (files.root/"shelf.txt").write_text("\n".join(rows)+"\n",encoding="ascii")
    return db,root,admin,token,files


def scripted(sdk):
    """Repeatable sample agent. Its choices are entirely scripted."""
    sdk.request("file.list")
    sdk.request("file.read",tool_args={"name":"brief.txt"})
    text = sdk.request("file.read",tool_args={"name":"shelf.txt"})["result"]["text"]
    lines = []
    for row in csv.DictReader(io.StringIO(text)):
        short = int(row["target"])-int(row["stock"])
        if short > 0:
            lines.append(f"{row['item']}: {short}\n")
    return sdk.request("file.create",tool_args={"name":"restock.txt","content":"".join(sorted(lines))})


def interactive(sdk):
    """Accept scoped SDK choices on stdin. No administrator operation is available."""
    print('READY: list, read NAME or a JSON object with name and content',flush=True)
    for _ in range(12):
        command = input().strip()
        if command == "list":
            row = sdk.request("file.list")
        elif command.startswith("read "):
            row = sdk.request("file.read",tool_args={"name":command[5:]})
        else:
            proposal = json.loads(command)
            if proposal.get("name")!="restock.txt":
                raise ValueError("Only restock.txt can be proposed in this exercise")
            return sdk.request("file.create",tool_args=proposal)
        print(json.dumps(row["result"]),flush=True)
    raise ValueError("Demo request limit reached")


@contextmanager
def walkthrough(folder, choose=scripted):
    db,root,admin,token,files = fixture(folder)
    app = create_app(db,root,files=files,allowed_hosts=("127.0.0.1",))
    ticket = secrets.token_urlsafe(32)
    ready = threading.Event()
    stop = threading.Event()
    lock = threading.Lock()
    state = {"mode":"scripted" if choose is scripted else "interactive"}
    opened = False
    connected = threading.Event()

    @app.post("/api/walkthrough/session")
    def session(authorization:str=Header(default="")):
        nonlocal opened
        with lock:
            if opened or not ready.is_set() or not secrets.compare_digest(authorization.encode(),("Bearer "+ticket).encode()):
                raise HTTPException(403,"Invalid or used review link")
            opened = True
            return {"admin":admin["Authorization"][7:],"id":state["id"],"mode":state["mode"]}

    def require_operator(auth):
        if not secrets.compare_digest(auth.encode(),admin["Authorization"].encode()):
            raise HTTPException(403,"Operator required")

    @app.get("/api/walkthrough/result")
    def result(authorization:str=Header(default="")):
        require_operator(authorization)
        if not connected.is_set():
            connected.set()
            print("Operator dashboard connected.",flush=True)
        return state.get("inspection",{"state":"waiting"})

    @app.post("/api/walkthrough/end")
    def end(authorization:str=Header(default="")):
        require_operator(authorization)
        stop.set()
        return {"closed":True}

    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        port = sock.getsockname()[1]
        origin = f"http://127.0.0.1:{port}"
        server = uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=port,
                                access_log=False,log_level="warning",proxy_headers=False))
        thread = threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True)
        thread.start()
        try:
            for _ in range(200):
                if server.started:
                    break
                time.sleep(.05)
            else:
                raise RuntimeError("Local server unavailable")
            with ActvernClient(token,origin) as sdk:
                held = choose(sdk)
                if held["status"]!="pending" or held["action"]!="file.create":
                    raise RuntimeError("Expected one pending create")
                state["id"] = held["id"]
                ready.set()

                def observe():
                    try:
                        while not stop.wait(.4):
                            current = sdk.status(held["id"])
                            status = current["status"]
                            if status in ("pending","outcome_unknown"):
                                continue
                            name = held["tool_args"]["name"]
                            if status=="executed":
                                read = sdk.request("file.read",tool_args={"name":name})
                                if read["status"]!="executed":
                                    raise ValueError("Readback unavailable")
                                text = read["result"]["text"]
                                state["inspection"] = {"state":"read","text":text,"id":read["id"],
                                                       "matches":text==held["tool_args"]["content"]}
                            elif status=="denied":
                                listing = sdk.request("file.list")
                                data = listing["result"]
                                state["inspection"] = {"state":"listed","id":listing["id"],
                                                       "names":data["names"],"truncated":data["truncated"]}
                            return
                    except Exception:
                        state["inspection"] = {"state":"unavailable"}

                watcher = threading.Thread(target=observe,daemon=True)
                watcher.start()
                try:
                    yield origin+"/#operator="+ticket, stop, files, held
                finally:
                    stop.set()
                    watcher.join(timeout=22)
        finally:
            server.should_exit = True
            thread.join(timeout=15)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--interactive",action="store_true",help="Accept independently chosen SDK calls over stdin")
    args = parser.parse_args()
    if not Path("frontend/dist/index.html").is_file():
        parser.error("Build the React dashboard first")
    with tempfile.TemporaryDirectory(prefix="actvern-review-") as folder:
        with walkthrough(folder,interactive if args.interactive else scripted) as (url,stop,_,held):
            print("Pending",held["id"],"until",held["approval_expires_at"],flush=True)
            if not webbrowser.open(url,new=2):
                raise RuntimeError("Could not open the private operator tab")
            print("Review in the browser. End demo or press Ctrl+C to clean up.",flush=True)
            stop.wait(1800)


if __name__=="__main__":
    main()
