"""J.A.R.V.I.S. tools package.

Importing this package registers every tool. Public API:
TOOLS, execute_tool, set_memory, get_tool, all_tools.
"""
from jarvis.tools.registry import TOOLS, execute_tool, get_tool, all_tools, Tool  # noqa: F401
from jarvis.tools import apps, files, notes, system, web  # noqa: F401  (import registers the tools)
from jarvis.tools.notes import set_memory  # noqa: F401
