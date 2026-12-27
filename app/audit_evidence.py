"""Installation-signed audit exports, not a tamper-proof live database."""
import base64
import hashlib
import hmac
import json
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from sqlalchemy import select
from .store import audit_events

FORMAT="actvern-audit-evidence-v1"

def canonical(value):
    """Actvern v1 canonical JSON: UTF-8, sorted object keys, compact, finite values."""
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode("utf-8")

def public_identity(public_bytes):
    return {"algorithm":"Ed25519","fingerprint":hashlib.sha256(public_bytes).hexdigest(),
            "public_key":base64.b64encode(public_bytes).decode("ascii")}

class EvidenceSigner:
    def __init__(self,bootstrap):
        # Stable domain-separated key; does not write or expose the private key.
        seed=hmac.digest(bootstrap.encode("utf-8"),b"Actvern local audit evidence Ed25519 v1","sha256")
        self._private=Ed25519PrivateKey.from_private_bytes(seed)
        public=self._private.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)
        self.identity=public_identity(public)
    def sign(self,manifest):
        payload={**manifest,"format":FORMAT,"key_fingerprint":self.identity["fingerprint"]}
        signature=self._private.sign(canonical(payload))
        return {"key":dict(self.identity),"manifest":payload,"signature":base64.b64encode(signature).decode("ascii")}

def verify_evidence(bundle,expected_fingerprint):
    """Verify against an independently trusted fingerprint, never a self-asserted key."""
    try:
        key=bundle["key"];manifest=bundle["manifest"]
        public=base64.b64decode(key["public_key"],validate=True)
        expected=public_identity(public)
        if key!=expected or not hmac.compare_digest(expected["fingerprint"],expected_fingerprint.lower()):
            return False
        if manifest["format"]!=FORMAT or manifest["key_fingerprint"]!=expected["fingerprint"]:
            return False
        if (not isinstance(manifest["workspace_id"],str) or not manifest["workspace_id"]
                or not isinstance(manifest["exported_at"],str)
                or not isinstance(manifest["filters"],dict)
                or type(manifest["snapshot"]) is not int or manifest["snapshot"]<0
                or type(manifest["limit"]) is not int or not 1<=manifest["limit"]<=500
                or not isinstance(manifest["events"],list)
                or type(manifest["event_count"]) is not int
                or manifest["event_count"]!=len(manifest["events"])
                or manifest["event_count"]>manifest["limit"]
                or (manifest["next_before"] is not None and
                    (type(manifest["next_before"]) is not int or manifest["next_before"]<1))):
            return False
        Ed25519PublicKey.from_public_bytes(public).verify(base64.b64decode(bundle["signature"],validate=True),canonical(manifest))
        return True
    except (InvalidSignature,ValueError,TypeError,KeyError,AttributeError,OverflowError):
        return False

def audit_page(con,workspace_id,utc_timestamp,*,event=None,request_id=None,actor=None,before=None,snapshot=None,limit=50):
    scope=audit_events.c.workspace_id==workspace_id
    if snapshot is None:
        snapshot=con.execute(select(audit_events.c.seq).where(scope).order_by(audit_events.c.seq.desc()).limit(1)).scalar() or 0
    filters=[scope,audit_events.c.seq<=snapshot]
    if before is not None:filters.append(audit_events.c.seq<before)
    if event is not None:filters.append(audit_events.c.event==event)
    if request_id is not None:filters.append(audit_events.c.request_id==request_id)
    if actor is not None:filters.append(audit_events.c.actor==actor)
    rows=con.execute(select(audit_events).where(*filters).order_by(audit_events.c.seq.desc()).limit(limit+1)).mappings().all()
    page=rows[:limit]
    return {"snapshot":snapshot,"next_before":page[-1]["seq"] if len(rows)>limit else None,
            "events":[{"seq":r["seq"],"request_id":r["request_id"],"event":r["event"],"actor":r["actor"],
                        "details":json.loads(r["details"]),"created_at":utc_timestamp(r["created_at"])} for r in page]}
