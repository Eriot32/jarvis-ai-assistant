"""Tool registry: one place that knows every tool, its schema, and its risk level.

Each tool module decorates its implementation:

    @register({...OpenAI function schema...}, risk=CONFIRM)
    def _write_file(path, content): ...

Importing jarvis.tools imports every tool module, which fills the registry.
Risk levels are metadata only until the confirmation gate (step 3) uses them.
"""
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


def execute_tool(name, args):
    """Executes a tool by name with arguments and returns a clean result string."""
    try:
        tool = _REGISTRY.get(name)
        if not tool:
            return f'Error: Unknown tool "{name}"'
        return tool.fn(**args)
    except Exception as e:
        return f'Error executing {name}: {str(e)}'
