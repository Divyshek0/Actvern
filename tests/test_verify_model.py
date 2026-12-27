import unittest
from types import SimpleNamespace
from scripts.verify_model import verify

class VerifyModelTests(unittest.TestCase):
    def test_only_time_scoped_agent_and_confirmed_result(self):
        good=SimpleNamespace(tools=lambda:{"paused":False,"grants":["system.time"],"tools":[{"name":"system_time"}]},
                              chat=lambda prompt:{"actions":[{"id":"test","action":"system.time","status":"executed"}]},
                              status=lambda identifier:{"id":identifier,"status":"executed","result":{"utc":"2026-01-01T00:00:00Z"}})
        self.assertEqual(verify(good)["request_id"],"test")
        good.tools=lambda:{"paused":False,"grants":["system.time"],"tools":[{"name":"system_time"},{"name":"customer_update"}]}
        with self.assertRaises(ValueError):verify(good)
        good.tools=lambda:{"paused":False,"grants":["system.time"],"tools":[{"name":"system_time"}]}
        good.chat=lambda prompt:{"actions":[{"id":"test","action":"system.time","status":"pending"}]}
        with self.assertRaises(ValueError):verify(good)
