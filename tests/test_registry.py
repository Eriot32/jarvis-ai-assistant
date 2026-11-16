
"""Unit tests for the central tool registry."""
import unittest

from tests._platform import ensure_winreg_stub
ensure_winreg_stub()

from jarvis.tools import TOOLS, get_tool


class ToolRegistryTests(unittest.TestCase):
    def test_registry_has_unique_tool_names(self):
        names = [schema["function"]["name"] for schema in TOOLS]
        self.assertEqual(len(names), len(set(names)))

    def test_step_2b_tools_are_registered(self):
        self.assertIsNotNone(get_tool("open_file"))
        self.assertIsNotNone(get_tool("play_youtube"))

    def test_expected_registry_size(self):
        self.assertEqual(len(TOOLS), 26)


if __name__ == "__main__":
    unittest.main()
