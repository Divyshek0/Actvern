"""Opt-in live provider validation through the local gateway; model usage may cost money."""
import argparse
import os
import sys
import httpx
from sdk.actvern_client import ActvernClient

def verify(client):
    # Only a scoped time-read agent should be used. The gateway enforces the
    # operation independently of the provider and the model's prompt.
    tools=client.tools()
    names={t["name"] for t in tools["tools"]}
    if tools["paused"] or names!={"system_time"} or set(tools["grants"])!={"system.time"}:
        raise ValueError("Use an unpaused dedicated agent granted only system.time")
    response=client.chat("Use the system_time tool exactly once to report the current UTC time.")
    actions=response.get("actions",[])
    if len(actions)!=1 or actions[0].get("action")!="system.time" or actions[0].get("status")!="executed":
        raise ValueError("Provider did not execute the expected guarded time request; inspect audit")
    recorded=client.status(actions[0]["id"])
    if recorded.get("status")!="executed" or "utc" not in recorded.get("result",{}):
        raise ValueError("Expected recorded UTC result not found")
    return {"request_id":recorded["id"],"utc":recorded["result"]["utc"]}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm-live-model",action="store_true",help="Explicitly authorize a live model turn with the configured provider")
    args=parser.parse_args()
    if not args.confirm_live_model:
        parser.error("A live model turn may incur charges; pass --confirm-live-model to run it.")
    try:
        with ActvernClient(os.environ.get("ACTVERN_AGENT_TOKEN",""),os.environ.get("ACTVERN_LOCAL_URL","http://127.0.0.1:8000")) as client:
            confirmed=verify(client)
        print("Verified guarded live model time read. Request ID:",confirmed["request_id"],"UTC:",confirmed["utc"])
    except (ValueError,httpx.HTTPError,KeyError):
        print("Live check failed or could not establish the expected result; review Actvern's local audit and provider configuration before retrying.",file=sys.stderr)
        return 1
    return 0

if __name__=="__main__":
    sys.exit(main())
