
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

    def test_every_tool_has_a_name_schema_and_fn(self):
        from jarvis.tools import all_tools
        for tool in all_tools():
            self.assertTrue(tool.name, tool)
            self.assertIn("function", tool.schema, tool.name)
            self.assertTrue(callable(tool.fn), tool.name)

    def test_every_tool_has_a_short_bilingual_contract(self):
        for schema in TOOLS:
            fn = schema["function"]
            name = fn["name"]
            description = fn.get("description") or ""
            self.assertTrue(description.startswith("Use when "), name)
            self.assertIn("Don't use when ", description, name)
            self.assertIn("EN:", description, name)
            self.assertIn("ID:", description, name)
            self.assertLessEqual(len(description.split()), 40, name)


if __name__ == "__main__":
    unittest.main()
