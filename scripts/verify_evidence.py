"""Verify an Actvern evidence JSON bundle offline with an independently pinned fingerprint."""
import argparse
import json
import re
import sys
from pathlib import Path
from app.audit_evidence import verify_evidence

def unique_object(pairs):
    result={}
    for key,value in pairs:
        if key in result:raise ValueError("Duplicate JSON field")
        result[key]=value
    return result

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle",type=Path)
    parser.add_argument("--expected-fingerprint",required=True)
    args=parser.parse_args()
    if not re.fullmatch(r"[A-Fa-f0-9]{64}",args.expected_fingerprint):
        parser.error("Expected a 64-character SHA-256 fingerprint")
    try:
        if args.bundle.stat().st_size>4*1024*1024:raise ValueError("Bundle too large")
        bundle=json.loads(args.bundle.read_text(encoding="utf-8"),object_pairs_hook=unique_object)
        if not verify_evidence(bundle,args.expected_fingerprint):
            raise ValueError("Untrusted fingerprint or invalid signature")
    except (OSError,ValueError,TypeError):
        print("Evidence verification FAILED.",file=sys.stderr)
        return 1
    manifest=bundle["manifest"]
    print("Signature verified. Workspace:",manifest["workspace_id"],"events:",manifest["event_count"])
    if manifest["next_before"] is not None:print("More matching events exist. This is a partial export.")
    return 0

if __name__=="__main__":
    sys.exit(main())
