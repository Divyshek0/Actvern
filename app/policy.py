"""Deterministic authorization rules for the synthetic customer tool."""
from enum import StrEnum

class Decision(StrEnum):
    ALLOW = "allow"
    APPROVAL = "approval_required"
    DENY = "deny"

POLICY_VERSION = "demo-v1"

def evaluate(action: str, granted: set[str]) -> Decision:
    if action not in granted:
        return Decision.DENY
    if action == "customer.read":
        return Decision.ALLOW
    if action == "customer.update":
        return Decision.APPROVAL
    # Destructive operations and unrecognized actions are denied by default.
    return Decision.DENY
