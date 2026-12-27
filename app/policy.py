"""Deterministic policy engine. Workspace settings may tighten, never weaken, safety floors."""
from enum import StrEnum

class Decision(StrEnum):
    ALLOW = "allow"
    APPROVAL = "approval_required"
    DENY = "deny"

POLICY_VERSION = "local-v3"
ACTIONS={"customer.read","customer.update","customer.delete","system.time","math.calculate"}
RANK={Decision.ALLOW:0,Decision.APPROVAL:1,Decision.DENY:2}

def baseline(action:str)->Decision:
    if action in {"customer.read","system.time","math.calculate"}:return Decision.ALLOW
    if action=="customer.update":return Decision.APPROVAL
    return Decision.DENY

def evaluate(action:str,granted:set[str],rules:dict[str,str]|None=None)->Decision:
    if action not in granted or action not in ACTIONS:return Decision.DENY
    minimum=baseline(action)
    override=(rules or {}).get(action,minimum)
    try:decision=Decision(override)
    except ValueError:return Decision.DENY
    return max(minimum,decision,key=RANK.__getitem__)

def valid_rules(rules:dict[str,str])->bool:
    return all(action in ACTIONS and RANK[Decision(decision)]>=RANK[baseline(action)]
               for action,decision in rules.items())
