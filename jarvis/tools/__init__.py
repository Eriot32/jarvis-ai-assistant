"""J.A.R.V.I.S. tools package.

Importing this package registers every tool. Public API (unchanged for callers):
TOOLS, execute_tool, set_memory.  New: get_tool, all_tools, SAFE, CONFIRM, set_approver, describe_call.
"""
from jarvis.tools.registry import TOOLS, execute_tool, get_tool, all_tools, Tool, SAFE, CONFIRM  # noqa: F401
from jarvis.tools.registry import set_approver, describe_call  # noqa: F401
from jarvis.tools import apps, files, notes, system, web  # noqa: F401  (import registers the tools)
from jarvis.tools.notes import set_memory  # noqa: F401
