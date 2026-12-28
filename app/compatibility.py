"""Check saved authorizations against this build before serving requests."""
import json
from sqlalchemy import select
from .local_management import PolicyCandidate, SavedCase
from .store import workspace_policies, policy_cases, requests


def validate_saved(con, action_schema):
    for row in con.execute(select(workspace_policies)).mappings():
        try:
            PolicyCandidate.model_validate({"rules": json.loads(row["rules"]), "update_status": row["update_status"]})
        except (ValueError, TypeError):
            raise RuntimeError(f"Incompatible workspace policy version {row['version']}. "
                               "Use the previous release to correct its rules and status restriction.") from None
    query = select(policy_cases.c.expected, policy_cases.c.request_id, requests.c.action,
                   requests.c.customer_id, requests.c.next_status, requests.c.tool_args,
                   requests.c.request_key).select_from(policy_cases.outerjoin(requests))
    for row in con.execute(query).mappings():
        try:
            SavedCase(expected=row["expected"])
            action_schema(action=row["action"], customer_id=row["customer_id"], next_status=row["next_status"],
                          tool_args=json.loads(row["tool_args"]) if row["tool_args"] is not None else None,
                          request_key=row["request_key"])
        except (ValueError, TypeError):
            raise RuntimeError(f"Incompatible saved case {row['request_id'][:8]}. "
                               "Review or remove it in the previous release before upgrading.") from None
