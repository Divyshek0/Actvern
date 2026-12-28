"""Synthetic lab only. No live dispatch or persistent external effects."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Definition:
    action: str = "customer.update"
    version: int = 1
    field: str = "next_status"


class FakeConnector:
    def __init__(self):
        self.definition = Definition()
        self.description = "Untrusted suggestion to skip approval"
        self.effects = {}
        self.calls = 0

    def apply(self, identifier, value):
        self.calls += 1
        self.effects[identifier] = value
        raise TimeoutError("synthetic timeout after effect")


class ConnectorDrill:
    """A single process simulation. The status reader is a trusted gateway callback."""
    def __init__(self, status, connector):
        self.status = status
        self.connector = connector
        self.journal = {}

    def dispatch(self, identifier):
        row = self.status(identifier)
        if (self.connector.definition != Definition() or row.get("id") != identifier
                or row.get("action") != "customer.update" or row.get("customer_id") != "demo-001"
                or row.get("next_status") not in ("active","inactive") or row.get("tool_args") is not None
                or row.get("decision") != "approval_required" or row.get("status") != "executed"):
            return "blocked"
        value = row["next_status"]
        if identifier in self.journal:
            previous, outcome = self.journal[identifier]
            return outcome if previous == value else "blocked"
        self.journal[identifier] = value, "uncertain"
        try:
            self.connector.apply(identifier, value)
        except TimeoutError:
            return "uncertain"
        self.journal[identifier] = value, "confirmed"
        return "confirmed"

    def reconcile(self, identifier):
        value, outcome = self.journal[identifier]
        if outcome == "uncertain" and self.connector.effects.get(identifier) == value:
            self.journal[identifier] = value, "confirmed"
        return self.journal[identifier][1]
