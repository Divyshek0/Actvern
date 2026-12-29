"""Interface contracts captured on main at b70f824, independent of registry code."""
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
import unittest

from app.main import Action
from app.model_adapter import TOOLS
from app.policy import ACTIONS, POLICY_VERSION, baseline, evaluate
from app.tool_catalog import catalog

EXPECTED = json.loads(Path(__file__).with_name("tool_contract.json").read_text(encoding="utf8"))
FLOORS = {
    "file.list": "allow", "file.read": "allow", "file.create": "approval_required",
    "customer.read": "allow", "customer.update": "approval_required", "customer.delete": "deny",
    "system.time": "allow", "math.calculate": "allow",
}


class ToolParity(unittest.TestCase):
    def test_policy_and_request_actions(self):
        self.assertEqual(POLICY_VERSION, "local-v3")
        self.assertEqual(ACTIONS, set(FLOORS))
        schema = Action.model_json_schema()
        self.assertEqual(schema["properties"]["action"]["enum"], list(FLOORS))
        for action, floor in FLOORS.items():
            with self.subTest(action=action):
                self.assertEqual(baseline(action), floor)
                self.assertEqual(evaluate(action, ACTIONS), floor)
                self.assertEqual(evaluate(action, set()), "deny")
                self.assertEqual(evaluate(action, ACTIONS, {action: "allow"}), floor)
                self.assertEqual(evaluate(action, ACTIONS, {action: "deny"}), "deny")
        self.assertEqual(evaluate("unknown", {"unknown"}), "deny")

    def test_model(self):
        self.assertEqual(TOOLS, EXPECTED["model"])

    def test_agent(self):
        entries = EXPECTED["agent"]
        self.assertEqual(catalog(ACTIONS, {}, False, files_enabled=True), entries)
        self.assertEqual(catalog(ACTIONS, {}, False), entries[:4])
        self.assertEqual(catalog(ACTIONS, {}, True, files_enabled=True), [])
        self.assertEqual(catalog([], {}, False, files_enabled=True), [])
        narrowed = catalog(ACTIONS, {"customer.read": "deny"}, False, "inactive")
        self.assertEqual(narrowed[0]["input_schema"]["properties"]["next_status"]["enum"], ["inactive"])
        self.assertEqual(catalog(ACTIONS, {}, False), entries[:4])

    def test_mcp(self):
        try:
            from mcp import types
        except ModuleNotFoundError as exc:
            if exc.name != "mcp":
                raise
            self.skipTest("Optional MCP SDK absent")
        from sdk.mcp_bridge import build_server

        def discover():
            tools = catalog(ACTIONS, {}, False, files_enabled=True)
            # Even an unexpected discovery response must not advertise deletion.
            return {"tools": tools + [{"name": "customer_delete", "action": "customer.delete"}]}

        server = build_server(SimpleNamespace(tools=discover))
        request = types.ListToolsRequest(method="tools/list")
        result = asyncio.run(server.request_handlers[types.ListToolsRequest](request))
        expected = [EXPECTED["status"]] + [
            {"name": item["name"], "inputSchema": item["input_schema"],
             "description": f'{item["description"]} (current policy: {item["decision"]})'}
            for item in EXPECTED["agent"]
        ]
        self.assertEqual([t.model_dump(exclude_none=True) for t in result.root.tools], expected)
