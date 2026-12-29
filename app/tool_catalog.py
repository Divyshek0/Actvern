"""Scoped discovery only. Execution still requires gateway authorization."""
from .policy import Decision, evaluate
from .tool_registry import Handler, OPERAND_LIMIT, REGISTRY


def catalog(grants, rules, paused, update_status=None, *, files_enabled=False):
    if paused:
        return []
    entries = []
    for tool in REGISTRY.values():
        if not tool.agent or (tool.handler is Handler.FILE and not files_enabled):
            continue
        decision = evaluate(tool.action, set(grants), rules)
        if decision == Decision.DENY:
            continue
        schema = tool.parameters()
        schema["properties"]["request_key"] = {
            "type": "string", "minLength": 8, "maxLength": 100,
            "description": "Stable idempotency key for this logical request",
        }
        if tool.requires_key:
            schema.setdefault("required", []).append("request_key")
        if tool.handler is Handler.UPDATE_CUSTOMER and update_status is not None:
            schema["properties"]["next_status"]["enum"] = [update_status]
        if tool.handler is Handler.CALCULATE:
            for key in ("left", "right"):
                schema["properties"][key].update(minimum=-OPERAND_LIMIT, maximum=OPERAND_LIMIT)
        entries.append({"name": tool.name, "action": tool.action, "description": tool.description,
                        "input_schema": schema, "decision": decision})
    return entries
