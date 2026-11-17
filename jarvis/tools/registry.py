"""Tool registry: one place that knows every tool, its schema, and its risk level.

Each tool module decorates its implementation:

    @register({...OpenAI function schema...}, risk=CONFIRM)
    def _write_file(path, content): ...

Importing jarvis.tools imports every tool module, which fills the registry.
Risk levels are enforced in execute_tool(): a CONFIRM tool never runs unless the
registered approver (set_approver) says yes for that exact call. With no approver
registered, CONFIRM tools are denied. Approval is per call and is never cached.
"""
import copy
from dataclasses import dataclass
from typing import Callable

SAFE = 'safe'
CONFIRM = 'confirm'


@dataclass(frozen=True)
class Tool:
    name: str
    schema: dict
    fn: Callable
    risk: str = SAFE


_REGISTRY = {}
_approver = None  # callable(name, args) -> bool, set by the UI/CLI
TOOLS = []  # OpenAI function-calling schemas, in registration order


def register(schema, risk=SAFE):
    name = schema['function']['name']

    def deco(fn):
        if name in _REGISTRY:
            raise ImportError(f'duplicate tool registration: {name}')
        _REGISTRY[name] = Tool(name=name, schema=schema, fn=fn, risk=risk)
        TOOLS.append(schema)
        return fn

    return deco


def get_tool(name):
    return _REGISTRY.get(name)


def all_tools():
    return list(_REGISTRY.values())


def set_approver(fn):
    """Register the callable that asks the user to approve a CONFIRM tool call.

    fn(name, args) -> bool. It may block (it is called from the worker thread).
    Pass None to remove it, after which every CONFIRM tool is denied.
    """
    global _approver
    _approver = fn


def describe_call(name, args, limit=800):
    """Human-readable 'tool(arg=value, ...)' text for approval prompts.

    Values are shown in full up to `limit` characters so the tail of a long
    command cannot be hidden from the person approving it.
    """
    parts = []
    for key, value in (args or {}).items():
        text = repr(value)
        if len(text) > limit:
            text = text[:limit] + f'... [{len(text) - limit} more characters]'
        parts.append(f'{key}={text}')
    return f'{name}({", ".join(parts)})'


def _approved(tool, args):
    """True only if the registered approver explicitly approves this exact call."""
    if _approver is None:
        return False
    try:
        # The approver gets a copy, so it cannot alter what is later executed.
        return _approver(tool.name, copy.deepcopy(args)) is True
    except Exception:
        return False


def execute_tool(name, args):
    """Executes a tool by name with arguments and returns a clean result string."""
    try:
        tool = _REGISTRY.get(name)
        if not tool:
            return f'Error: Unknown tool "{name}"'
        args = args if isinstance(args, dict) else {}
        if tool.risk == CONFIRM:
            if _approver is None:
                return (f'Blocked: "{name}" needs user confirmation and no approval '
                        f'channel is available. Nothing was done.')
            if not _approved(tool, args):
                return (f'Cancelled: the user did not approve "{name}". Nothing was done. '
                        f'Do not retry this action or try to achieve it another way.')
        return tool.fn(**args)
    except Exception as e:
        return f'Error executing {name}: {str(e)}'
