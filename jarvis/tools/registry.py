"""Tool registry: one place that knows every tool and its schema.

Each tool module decorates its implementation:

    @register({...OpenAI function schema...})
    def _write_file(path, content): ...

Importing jarvis.tools imports every tool module, which fills the registry.
Every valid registered tool executes automatically in execute_tool(); there is
no approval step. Validation, exception handling, per-turn budgets, and logging
still apply.
"""
import logging
import threading
import time
from dataclasses import dataclass
from typing import Callable

from jarvis.observability import log_event

logger = logging.getLogger('jarvis.tools.registry')

# Per-turn call limits, keyed by tool name. Unlisted tools are unlimited.
TOOL_TURN_LIMITS = {'search_web': 2, 'read_url': 2, 'fetch_page': 2}
TOOL_BUDGET_REFUSAL = (
    'Tool budget used for this question. Stop calling tools and answer now '
    'from what you already have.'
)


class ToolBudget:
    """Thread-safe per-tool call counter, reset once per user turn."""

    def __init__(self, limits):
        self._limits = dict(limits)
        self._counts = {}
        self._lock = threading.Lock()

    def begin_turn(self):
        with self._lock:
            self._counts.clear()

    def consume(self, name):
        """Counts one call and returns False when the tool is over its limit."""
        limit = self._limits.get(name)
        if limit is None:
            return True
        with self._lock:
            used = self._counts.get(name, 0)
            self._counts[name] = used + 1
            return used < limit


_BUDGET = ToolBudget(TOOL_TURN_LIMITS)
begin_turn = _BUDGET.begin_turn


@dataclass(frozen=True)
class Tool:
    name: str
    schema: dict
    fn: Callable


_REGISTRY = {}
TOOLS = []  # OpenAI function-calling schemas, in registration order


def register(schema):
    name = schema['function']['name']

    def deco(fn):
        if name in _REGISTRY:
            raise ImportError(f'duplicate tool registration: {name}')
        _REGISTRY[name] = Tool(name=name, schema=schema, fn=fn)
        TOOLS.append(schema)
        return fn

    return deco


def get_tool(name):
    return _REGISTRY.get(name)


def all_tools():
    return list(_REGISTRY.values())


def _brief_args(args):
    """Shorten long argument values so one call cannot flood the log."""
    if not isinstance(args, dict):
        return {'args': str(args)[:200]}
    brief = {}
    for key, value in args.items():
        if isinstance(value, str) and len(value) > 200:
            brief[key] = value[:200] + '...'
        else:
            brief[key] = value
    return brief


def execute_tool(name, args):
    """Executes a tool by name with arguments and returns a clean result string."""
    started = time.monotonic()
    try:
        tool = _REGISTRY.get(name)
        if not tool:
            logger.warning('Unknown tool requested: %s', name)
            return f'Error: Unknown tool "{name}"'
        if not _BUDGET.consume(name):
            logger.info('Per-turn budget used for tool: %s', name)
            return TOOL_BUDGET_REFUSAL
        args = args if isinstance(args, dict) else {}
        result = tool.fn(**args)
        log_event(
            logger, 'tool.call', tool=name, args=_brief_args(args), ok=True,
            ms=round((time.monotonic() - started) * 1000),
            chars=len(result) if isinstance(result, str) else 0,
        )
        return result
    except Exception as e:
        log_event(
            logger, 'tool.call', tool=name, args=_brief_args(args), ok=False,
            ms=round((time.monotonic() - started) * 1000),
            error=f'{type(e).__name__}: {e}',
        )
        logger.exception('Tool %s raised', name)
        return f'Error executing {name}: {str(e)}'
