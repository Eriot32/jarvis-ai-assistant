"""Tool registry: one place that knows every tool and its schema.

Each tool module decorates its implementation:

    @register({...OpenAI function schema...})
    def _write_file(path, content): ...

Importing jarvis.tools imports every tool module, which fills the registry.
All executions pass through `execute_tool()`, which enforces per-turn budgets,
centralized `PolicyEngine` permission tiers, path protections, Tier 2 human
approval, and redacted execution audit logging.
"""
import logging
import threading
from dataclasses import dataclass
from typing import Callable

from jarvis.security.policy import PolicyEngine

logger = logging.getLogger('jarvis.tools.registry')

# Per-turn call limits, keyed by tool name. Unlisted tools are unlimited.
TOOL_TURN_LIMITS = {'search_web': 2, 'read_url': 2}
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

_POLICY_ENGINE = PolicyEngine()


def get_policy_engine() -> PolicyEngine:
    return _POLICY_ENGINE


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


def execute_tool(name, args):
    """Executes a tool by name through the centralized PolicyEngine."""
    try:
        tool = _REGISTRY.get(name)
        if not tool:
            logger.warning('Unknown tool requested: %s', name)
            return f'Error: Unknown tool "{name}"'
        if not _BUDGET.consume(name):
            logger.info('Per-turn budget used for tool: %s', name)
            return TOOL_BUDGET_REFUSAL
        clean_args = args if isinstance(args, dict) else {}
        logger.info('Tool dispatch started: %s', name)
        result = _POLICY_ENGINE.execute(name, clean_args, tool.fn)
        res_str = str(result or '')
        if res_str.startswith(('FAILED:', 'Error', 'Permission denied', 'Security policy blocked')):
            logger.warning('Tool execution failed: %s', name)
        else:
            logger.info('Tool execution completed: %s', name)
        return result
    except Exception as e:
        logger.exception('Tool execution failed: %s', name)
        return f'Error executing {name}: {str(e)}'
