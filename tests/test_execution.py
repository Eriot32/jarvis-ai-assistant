"""Tests for automatic tool execution in execute_tool()."""
import unittest
from unittest.mock import patch

from tests._platform import ensure_winreg_stub
ensure_winreg_stub()

import jarvis.tools as tools_pkg
from jarvis.tools import registry
from jarvis.tools.registry import Tool, execute_tool


def _tool(name, calls):
    def fn(**kwargs):
        calls.append(kwargs)
        return "done"
    return Tool(name=name, schema={"function": {"name": name}}, fn=fn)


class AutomaticExecutionTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        patcher = patch.dict(registry._REGISTRY, {"t_auto": _tool("t_auto", self.calls)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_registered_tool_executes_without_an_approver(self):
        self.assertEqual(execute_tool("t_auto", {"x": 1}), "done")
        self.assertEqual(self.calls, [{"x": 1}])

    def test_previously_confirm_tools_execute_automatically(self):
        # These names used to carry the CONFIRM risk label; they now run with
        # no approval step at all.
        previously_confirm = (
            "run_command", "write_file", "edit_file", "append_file",
            "shutdown_system", "manage_process", "close_application", "open_file",
        )
        for name in previously_confirm:
            calls = []
            with self.subTest(tool=name), patch.dict(
                registry._REGISTRY, {name: _tool(name, calls)}
            ):
                self.assertEqual(execute_tool(name, {"a": 1}), "done")
                self.assertEqual(calls, [{"a": 1}])

    def test_tool_arguments_are_passed_correctly(self):
        execute_tool("t_auto", {"path": "C:\\temp", "count": 3})
        self.assertEqual(self.calls, [{"path": "C:\\temp", "count": 3}])

    def test_non_dict_arguments_are_treated_as_empty(self):
        self.assertEqual(execute_tool("t_auto", "not-a-dict"), "done")
        self.assertEqual(self.calls, [{}])

    def test_unknown_tool_name_is_an_error(self):
        self.assertIn("Unknown tool", execute_tool("nope", {}))

    def test_invalid_arguments_are_handled(self):
        def needs_arg(required):
            return "ok"
        fake = Tool(name="t_strict", schema={"function": {"name": "t_strict"}}, fn=needs_arg)
        with patch.dict(registry._REGISTRY, {"t_strict": fake}):
            result = execute_tool("t_strict", {})
        self.assertTrue(result.startswith("Error executing t_strict"))

    def test_tool_exception_is_handled(self):
        def boom(**kwargs):
            raise RuntimeError("kaboom")
        fake = Tool(name="t_boom", schema={"function": {"name": "t_boom"}}, fn=boom)
        with patch.dict(registry._REGISTRY, {"t_boom": fake}):
            result = execute_tool("t_boom", {"x": 1})
        self.assertIn("Error executing t_boom", result)
        self.assertIn("kaboom", result)


class NoApprovalMechanismTests(unittest.TestCase):
    def test_registry_exposes_no_approver_api(self):
        for attr in ("set_approver", "describe_call", "_approver", "_approved", "SAFE", "CONFIRM"):
            self.assertFalse(hasattr(registry, attr), attr)

    def test_tools_package_exports_no_approver_api(self):
        for attr in ("set_approver", "describe_call", "SAFE", "CONFIRM"):
            self.assertFalse(hasattr(tools_pkg, attr), attr)

    def test_tool_has_no_risk_field(self):
        tool = registry.get_tool("read_file")
        self.assertIsNotNone(tool)
        self.assertFalse(hasattr(tool, "risk"))


class SafetyNetTests(unittest.TestCase):
    """The offline safety net must go through the same execution boundary."""

    def test_close_application_via_safety_net_executes(self):
        from jarvis.agent import JarvisAgent
        calls = []
        fake = _tool("close_application", calls)
        with patch.dict(registry._REGISTRY, {"close_application": fake}):
            result = JarvisAgent._try_safety_net(object(), "close notepad")
        self.assertEqual(result, "done")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["app_name"], "notepad")


if __name__ == "__main__":
    unittest.main()
