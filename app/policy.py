"""Deterministic policy engine. Workspace settings may tighten, never weaken, safety floors."""
from enum import StrEnum
from .file_demo import FILE_ACTIONS

class Decision(StrEnum):
    ALLOW = "allow"
    APPROVAL = "approval_required"
    DENY = "deny"

POLICY_VERSION = "local-v3"
ACTIONS=FILE_ACTIONS | {"customer.read","customer.update","customer.delete","system.time","math.calculate"}
RANK={Decision.ALLOW:0,Decision.APPROVAL:1,Decision.DENY:2}

def baseline(action:str)->Decision:
    if action in {"file.list","file.read","customer.read","system.time","math.calculate"}:return Decision.ALLOW
    if action in {"customer.update","file.create"}:return Decision.APPROVAL
    return Decision.DENY

def explain(action, granted, rules, next_status=None, update_status=None):
    if action not in ACTIONS or baseline(action) == Decision.DENY:
        return Decision.DENY, "Blocked by built-in policy"
    if action not in granted:
        return Decision.DENY, "No active grant"
    if action == "customer.update" and update_status is not None and next_status != update_status:
        return Decision.DENY, "Requested status excluded by workspace policy"
    minimum = baseline(action)
    try:
        override = Decision(rules.get(action, minimum))
    except ValueError:
        return Decision.DENY, "Invalid workspace rule"
    if RANK[override] > RANK[minimum]:
        return override, "Workspace rule"
    return minimum, "Built-in policy"


def evaluate(action, granted, rules=None, next_status=None, update_status=None):
    return explain(action, granted, rules or {}, next_status, update_status)[0]


def valid_rules(rules:dict[str,str])->bool:
    return all(action in ACTIONS and RANK[Decision(decision)]>=RANK[baseline(action)]
               for action,decision in rules.items())
