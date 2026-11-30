"""Tests for PolicyEngine-enforced tool execution in execute_tool()."""
import os
import tempfile
import unittest
from unittest.mock import patch

from tests._platform import ensure_winreg_stub
ensure_winreg_stub()

from jarvis.security.approval import ApprovalManager
from jarvis.security.audit import AuditLogger
from jarvis.security.paths import PathPolicy
from jarvis.security.policy import PermissionTier, PolicyEngine, TOOL_BASE_TIERS
from jarvis.tools import registry
from jarvis.tools.registry import Tool, execute_tool


def _tool(name, calls):
    def fn(**kwargs):
        calls.append(kwargs)
        return "done"
    return Tool(name=name, schema={"function": {"name": name}}, fn=fn)


class PolicyEnforcedExecutionTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.workspace = os.path.join(self._tmp.name, "workspace")
        os.makedirs(self.workspace, exist_ok=True)
        self.audit_path = os.path.join(self._tmp.name, "audit.jsonl")
        self.engine = PolicyEngine(
            path_policy=PathPolicy(approved_workspaces=[self.workspace]),
            approval_manager=ApprovalManager(default_timeout=0.1),
            audit_logger=AuditLogger(log_path=self.audit_path),
        )
        self.calls = []
        p_reg = patch.dict(registry._REGISTRY, {"t_safe": _tool("t_safe", self.calls)})
        p_tier = patch.dict(TOOL_BASE_TIERS, {"t_safe": PermissionTier.READ_ONLY})
        p_eng = patch.object(registry, "_POLICY_ENGINE", self.engine)
        p_reg.start()
        p_tier.start()
        p_eng.start()
        self.addCleanup(p_reg.stop)
        self.addCleanup(p_tier.stop)
        self.addCleanup(p_eng.stop)
        self.addCleanup(self._tmp.cleanup)

    def test_tier0_and_tier1_tools_execute_without_human_prompt(self):
        self.assertEqual(execute_tool("t_safe", {"x": 1}), "done")
        self.assertEqual(self.calls, [{"x": 1}])

    def test_tier2_tools_never_execute_without_explicit_human_approval(self):
        tier2_tools = (
            ("run_command", {"command": "whoami"}),
            ("shutdown_system", {"action": "lock"}),
            ("manage_process", {"action": "kill", "target": "notepad.exe"}),
            ("close_application", {"app_name": "notepad"}),
            ("type_text", {"app_name": "notepad", "text": "hi"}),
        )
        for name, sample_args in tier2_tools:
            calls = []
            with self.subTest(tool=name), patch.dict(
                registry._REGISTRY, {name: _tool(name, calls)}
            ):
                out = execute_tool(name, sample_args)
                self.assertEqual(calls, [], f"{name} must not execute without approval")
                self.assertIn("Permission denied", out)

    def test_unclassified_tool_fails_closed(self):
        unclassified_calls = []
        with patch.dict(registry._REGISTRY, {"t_unlisted": _tool("t_unlisted", unclassified_calls)}):
            out = execute_tool("t_unlisted", {"x": 1})
        self.assertEqual(unclassified_calls, [])
        self.assertIn("Security policy blocked", out)

    def test_tool_arguments_are_passed_correctly(self):
        execute_tool("t_safe", {"path": "C:\\temp", "count": 3})
        self.assertEqual(self.calls, [{"path": "C:\\temp", "count": 3}])

    def test_non_dict_arguments_are_treated_as_empty(self):
        self.assertEqual(execute_tool("t_safe", "not-a-dict"), "done")
        self.assertEqual(self.calls, [{}])

    def test_unknown_tool_name_is_an_error(self):
        self.assertIn("Unknown tool", execute_tool("nope", {}))

    def test_invalid_arguments_are_handled(self):
        def needs_arg(required):
            return "ok"
        fake = Tool(name="t_strict", schema={"function": {"name": "t_strict"}}, fn=needs_arg)
        with patch.dict(registry._REGISTRY, {"t_strict": fake}), \
             patch.dict(TOOL_BASE_TIERS, {"t_strict": PermissionTier.READ_ONLY}):
            result = execute_tool("t_strict", {})
        self.assertTrue(result.startswith("Error executing t_strict"))

    def test_tool_exception_is_handled(self):
        def boom(**kwargs):
            raise RuntimeError("kaboom")
        fake = Tool(name="t_boom", schema={"function": {"name": "t_boom"}}, fn=boom)
        with patch.dict(registry._REGISTRY, {"t_boom": fake}), \
             patch.dict(TOOL_BASE_TIERS, {"t_boom": PermissionTier.READ_ONLY}):
            result = execute_tool("t_boom", {"x": 1})
        self.assertIn("Error executing t_boom", result)
        self.assertIn("kaboom", result)


if __name__ == "__main__":
    unittest.main()
