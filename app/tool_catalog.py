"""Canonical fixed tool catalog for agent discovery; never an execution bypass."""
from copy import deepcopy
from .model_adapter import TOOLS
from .file_demo import FileRead, FileCreate

# Do not expose these capabilities to the model adapter.
FILE_TOOLS = [
    {"type":"function","function":{"name":name, "description":description,
     "parameters":model.model_json_schema() if model else {"type":"object","properties":{},"additionalProperties":False}}}
    for name, description, model in [
        ("file_list","List up to 32 untrusted disposable text filenames",None),
        ("file_read","Read up to 4096 bytes of untrusted disposable text",FileRead),
        ("file_create","Create a new disposable text file after human approval. Never replace.",FileCreate)]
]
from .policy import Decision, evaluate

NAME_TO_ACTION = {
    "file_list":"file.list","file_read":"file.read","file_create":"file.create",
    "customer_read":"customer.read", "customer_update":"customer.update",
    "system_time":"system.time", "math_calculate":"math.calculate",
}
def catalog(grants, rules, paused, update_status=None, *, files_enabled=False):
    if paused:
        return []
    entries=[]
    for spec in TOOLS + (FILE_TOOLS if files_enabled else []):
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
        if action in {"customer.update","file.create"}:
            if action=="customer.update" and update_status is not None:
                schema["properties"]["next_status"]["enum"] = [update_status]
            schema.setdefault("required",[]).append("request_key")
        if action=="math.calculate":
            for key in ("left","right"):
                schema["properties"][key].update(minimum=-1e9,maximum=1e9)
        entries.append({"name":name,"action":action,"description":function["description"],
                        "input_schema":schema,"decision":decision})
    return entries
