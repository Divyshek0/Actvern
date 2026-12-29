from dataclasses import replace
import subprocess
import sys
import unittest

from scripts.build_desktop import MODULES


class RegistryTests(unittest.TestCase):
    def test_duplicate_name_or_action(self):
        from app.tool_registry import REGISTRY, index_tools
        first, second, *_ = REGISTRY.values()
        for field in ("name", "action"):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "Duplicate"):
                index_tools([first, replace(second, **{field: getattr(first, field)})])

    def test_reserved_status_name(self):
        from app.tool_registry import REGISTRY, index_tools
        with self.assertRaisesRegex(ValueError, "reserved"):
            index_tools([replace(REGISTRY["system.time"], name="action_status")])

    def test_missing_handler(self):
        from app.tool_registry import REGISTRY, index_tools
        with self.assertRaisesRegex(ValueError, "handler"):
            index_tools([replace(REGISTRY["customer.read"], handler=None)])

    def test_hidden_by_default(self):
        from app.tool_registry import Tool, Handler, Decision
        hidden = Tool("test.read", "test_read", "Test", Decision.ALLOW, Handler.TIME)
        self.assertFalse(hidden.model)
        self.assertFalse(hidden.agent)
        self.assertFalse(hidden.mcp)

    def test_desktop_includes_registry(self):
        self.assertIn("app/tool_registry", MODULES)

    def test_core_without_optional_sdk(self):
        subprocess.run([sys.executable, "-c", """
import sys
sys.modules['mcp'] = None
import tempfile
from pathlib import Path
from fastapi.testclient import TestClient
from app.main import create_app
from app.tool_catalog import catalog
with tempfile.TemporaryDirectory() as tmp:
    app = create_app(str(Path(tmp) / 'test.db'), 'x' * 32)
    with TestClient(app) as client:
        assert client.get('/health').status_code == 200
assert catalog(['system.time'], {}, False)[0]['action'] == 'system.time'
"""], check=True)
