"""Canonical fixed tool catalog for agent discovery; never an execution bypass."""
from copy import deepcopy
from .model_adapter import TOOLS
from .policy import Decision, evaluate

NAME_TO_ACTION = {
    "customer_read":"customer.read", "customer_update":"customer.update",
    "system_time":"system.time", "math_calculate":"math.calculate",
}
def catalog(grants, rules, paused, update_status=None):
    if paused:
        return []
    entries=[]
    for spec in TOOLS:
        function=spec["function"]
        name=function["name"]
        if name not in NAME_TO_ACTION:
            continue  # Destructive tool never advertised.
        action=NAME_TO_ACTION[name]
        decision=evaluate(action,set(grants),rules)
        if decision==Decision.DENY:
            continue
        schema=deepcopy(function["parameters"])
        schema["properties"]["request_key"]={"type":"string","minLength":8,"maxLength":100,
                                               "description":"Stable idempotency key for this logical request"}
        if action=="customer.update":
            if update_status is not None:
                schema["properties"]["next_status"]["enum"] = [update_status]
            schema.setdefault("required",[]).append("request_key")
        if action=="math.calculate":
            for key in ("left","right"):
                schema["properties"][key].update(minimum=-1e9,maximum=1e9)
        entries.append({"name":name,"action":action,"description":function["description"],
                        "input_schema":schema,"decision":decision})
    return entries
