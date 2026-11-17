"""Tests for the confirmation gate enforced in execute_tool()."""
import unittest
from unittest.mock import patch

from tests._platform import ensure_winreg_stub
ensure_winreg_stub()

from jarvis.tools import registry
from jarvis.tools.registry import (
    Tool, SAFE, CONFIRM, execute_tool, set_approver, describe_call,
)


def _tool(name, risk, calls):
    def fn(**kwargs):
        calls.append(kwargs)
        return "done"
    return Tool(name=name, schema={"function": {"name": name}}, fn=fn, risk=risk)


class ConfirmationGateTests(unittest.TestCase):
    def setUp(self):
        self.risky_calls = []
        self.safe_calls = []
        patcher = patch.dict(registry._REGISTRY, {
            "t_risky": _tool("t_risky", CONFIRM, self.risky_calls),
            "t_safe": _tool("t_safe", SAFE, self.safe_calls),
        })
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(set_approver, None)
        set_approver(None)

    def test_confirm_tool_is_blocked_without_approver(self):
        result = execute_tool("t_risky", {"x": 1})
        self.assertTrue(result.startswith("Blocked"))
        self.assertEqual(self.risky_calls, [])

    def test_confirm_tool_runs_when_approved(self):
        set_approver(lambda name, args: True)
        self.assertEqual(execute_tool("t_risky", {"x": 1}), "done")
        self.assertEqual(self.risky_calls, [{"x": 1}])

    def test_confirm_tool_does_not_run_when_rejected(self):
        set_approver(lambda name, args: False)
        result = execute_tool("t_risky", {"x": 1})
        self.assertTrue(result.startswith("Cancelled"))
        self.assertEqual(self.risky_calls, [])

    def test_approver_error_counts_as_denial(self):
        def boom(name, args):
            raise RuntimeError("dialog failed")
        set_approver(boom)
        self.assertTrue(execute_tool("t_risky", {}).startswith("Cancelled"))
        self.assertEqual(self.risky_calls, [])

    def test_only_an_explicit_true_approves(self):
        for not_yes in (None, 1, "yes", [1]):
            set_approver(lambda name, args, v=not_yes: v)
            execute_tool("t_risky", {})
        self.assertEqual(self.risky_calls, [])

    def test_safe_tool_never_asks(self):
        asked = []
        set_approver(lambda name, args: asked.append(name) or False)
        self.assertEqual(execute_tool("t_safe", {"y": 2}), "done")
        self.assertEqual(self.safe_calls, [{"y": 2}])
        self.assertEqual(asked, [])

    def test_approval_is_per_call_and_never_reused(self):
        asked = []
        set_approver(lambda name, args: asked.append(args) or True)
        execute_tool("t_risky", {"x": 1})
        execute_tool("t_risky", {"x": 1})
        self.assertEqual(len(asked), 2)
        self.assertEqual(len(self.risky_calls), 2)

    def test_approver_sees_exact_args_and_cannot_change_them(self):
        seen = []

        def approver(name, args):
            seen.append((name, dict(args)))
            args["x"] = "tampered"
            return True

        set_approver(approver)
        execute_tool("t_risky", {"x": 1})
        self.assertEqual(seen, [("t_risky", {"x": 1})])
        self.assertEqual(self.risky_calls, [{"x": 1}])

    def test_unknown_tool_is_still_an_error(self):
        self.assertIn("Unknown tool", execute_tool("nope", {}))

    def test_real_dangerous_tools_are_marked_confirm(self):
        for name in ("run_command", "write_file", "edit_file", "append_file",
                     "shutdown_system", "manage_process", "close_application", "open_file"):
            self.assertEqual(registry.get_tool(name).risk, CONFIRM, name)


class SafetyNetIsGatedTests(unittest.TestCase):
    """The offline safety net calls execute_tool directly; it must not bypass the gate."""

    def setUp(self):
        self.addCleanup(set_approver, None)
        set_approver(None)

    def test_close_application_via_safety_net_needs_approval(self):
        from jarvis.agent import JarvisAgent
        calls = []
        fake = _tool("close_application", CONFIRM, calls)
        with patch.dict(registry._REGISTRY, {"close_application": fake}):
            result = JarvisAgent._try_safety_net(object(), "close notepad")
            self.assertTrue(result.startswith("Blocked"))
            self.assertEqual(calls, [])

            set_approver(lambda name, args: True)
            JarvisAgent._try_safety_net(object(), "close notepad")
            self.assertEqual(len(calls), 1)


class DescribeCallTests(unittest.TestCase):
    def test_shows_name_and_arguments(self):
        text = describe_call("run_command", {"command": "dir C:\\"})
        self.assertIn("run_command", text)
        self.assertIn("command=", text)
        self.assertIn("dir C:", text)

    def test_long_values_are_shown_and_truncation_is_flagged(self):
        text = describe_call("write_file", {"content": "a" * 5000}, limit=100)
        self.assertIn("more characters", text)
        self.assertLess(len(text), 400)

    def test_tail_of_a_normal_command_is_not_hidden(self):
        cmd = "echo hi; " + "x" * 300 + "; Remove-Item -Recurse C:\\data"
        self.assertIn("Remove-Item", describe_call("run_command", {"command": cmd}))


if __name__ == "__main__":
    unittest.main()
