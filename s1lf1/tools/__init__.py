"""S1LF1 tools package.

Importing this package registers every tool. Public API:
TOOLS, execute_tool, set_memory, get_tool, all_tools, begin_turn.
"""
from s1lf1.tools.registry import (
    TOOLS, TOOL_BUDGET_REFUSAL, TOOL_TURN_LIMITS, begin_turn, execute_tool,
    get_tool, all_tools, Tool,
)
from s1lf1.tools import apps, browser, files, input_text, notes, reminders, system, ui_automation, web, workflow
from s1lf1.tools.notes import set_memory