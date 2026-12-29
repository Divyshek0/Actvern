"""Closed set of built-in actions. Visibility is independent of authorization."""
from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum, StrEnum, auto
from types import MappingProxyType
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, model_validator

from .file_demo import FileCreate, FileRead


class Decision(StrEnum):
    ALLOW = "allow"
    APPROVAL = "approval_required"
    DENY = "deny"


class Handler(Enum):
    """Dispatch targets in main.py. BLOCKED has no executable implementation."""
    READ_CUSTOMER = auto()
    UPDATE_CUSTOMER = auto()
    BLOCKED = auto()
    TIME = auto()
    CALCULATE = auto()
    FILE = auto()


Operation = Literal["add", "subtract", "multiply", "divide"]
OPERAND_LIMIT = 1e9


class Arithmetic(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operation: Operation
    left: FiniteFloat = Field(ge=-OPERAND_LIMIT, le=OPERAND_LIMIT)
    right: FiniteFloat = Field(ge=-OPERAND_LIMIT, le=OPERAND_LIMIT)

    @model_validator(mode="after")
    def valid_division(self):
        if self.operation == "divide" and self.right == 0:
            raise ValueError("Division by zero")
        return self


@dataclass(frozen=True)
class Tool:
    action: str
    name: str
    description: str
    floor: Decision
    handler: Handler
    args_type: type[BaseModel] | None = None
    requires_key: bool = False
    model: bool = False
    agent: bool = False
    mcp: bool = False

    def parameters(self) -> dict:
        """Fresh function schema. Provider arithmetic historically omits bounds."""
        if self.args_type is not None and self.args_type is not Arithmetic:
            return self.args_type.model_json_schema()
        schema = {"type": "object", "properties": {}, "additionalProperties": False}
        if self.handler is Handler.UPDATE_CUSTOMER:
            schema["properties"]["next_status"] = {"type": "string", "enum": ["active", "inactive"]}
        elif self.args_type is Arithmetic:
            schema["properties"] = {
                "operation": {"type": "string", "enum": list(get_args(Operation))},
                "left": {"type": "number"}, "right": {"type": "number"},
            }
        if schema["properties"]:
            schema["required"] = list(schema["properties"])
        return schema

    def action_fields(self, args: dict) -> dict:
        """Map validated function arguments to the existing gateway envelope."""
        fields = {}
        if self.action.startswith("customer."):
            fields["customer_id"] = "demo-001"
        if self.handler is Handler.UPDATE_CUSTOMER:
            if set(args) != {"next_status"}:
                raise ValueError("Invalid update arguments")
            fields["next_status"] = args["next_status"]
        elif self.args_type is not None:
            fields["tool_args"] = args
        elif args:
            raise ValueError("Unexpected arguments")
        return fields


def index_tools(tools: Iterable[Tool]) -> MappingProxyType[str, Tool]:
    actions = {}
    names = set()
    for tool in tools:
        if tool.action in actions or tool.name in names or tool.name == "action_status":
            raise ValueError("Duplicate or reserved tool name or action")
        if not isinstance(tool.handler, Handler):
            raise ValueError("Missing or invalid tool handler")
        if not isinstance(tool.floor, Decision) or (tool.handler is Handler.BLOCKED and tool.floor != Decision.DENY):
            raise ValueError("Invalid tool policy floor")
        actions[tool.action] = tool
        names.add(tool.name)
    return MappingProxyType(actions)


# Keep discovery order stable across the model, agent and stdio interfaces.
REGISTRY = index_tools((
    Tool("customer.read", "customer_read", "Read the synthetic customer in this workspace",
         Decision.ALLOW, Handler.READ_CUSTOMER, model=True, agent=True, mcp=True),
    Tool("customer.update", "customer_update", "Request a status update; requires human approval",
         Decision.APPROVAL, Handler.UPDATE_CUSTOMER, requires_key=True, model=True, agent=True, mcp=True),
    Tool("customer.delete", "customer_delete", "Request deletion (policy always denies)",
         Decision.DENY, Handler.BLOCKED, model=True),
    Tool("system.time", "system_time", "Get current UTC time from Actvern",
         Decision.ALLOW, Handler.TIME, model=True, agent=True, mcp=True),
    Tool("math.calculate", "math_calculate", "Calculate basic arithmetic with two finite numbers",
         Decision.ALLOW, Handler.CALCULATE, Arithmetic, model=True, agent=True, mcp=True),
    Tool("file.list", "file_list", "List up to 32 untrusted disposable text filenames",
         Decision.ALLOW, Handler.FILE, agent=True, mcp=True),
    Tool("file.read", "file_read", "Read up to 4096 bytes of untrusted disposable text",
         Decision.ALLOW, Handler.FILE, FileRead, agent=True, mcp=True),
    Tool("file.create", "file_create", "Create a new disposable text file after human approval. Never replace.",
         Decision.APPROVAL, Handler.FILE, FileCreate, requires_key=True, agent=True, mcp=True),
))
FILE_ACTIONS = frozenset(t.action for t in REGISTRY.values() if t.handler is Handler.FILE)
# The public request enum historically lists files first, unlike discovery.
ActionName = Literal[*sorted(REGISTRY, key=lambda action: action not in FILE_ACTIONS)]
