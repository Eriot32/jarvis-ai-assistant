"""Tool registry: one place that knows every tool and its schema.

Each tool module decorates its implementation:

    @register({...OpenAI function schema...})
    def _write_file(path, content): ...

Importing jarvis.tools imports every tool module, which fills the registry.
Every valid registered tool executes automatically in execute_tool(); there is
no approval step. Validation, exception handling, and logging still apply.
"""
import logging
from dataclasses import dataclass
from typing import Callable

logger = logging.getLogger('jarvis.tools.registry')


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
    """Executes a tool by name with arguments and returns a clean result string."""
    try:
        tool = _REGISTRY.get(name)
        if not tool:
            logger.warning('Unknown tool requested: %s', name)
            return f'Error: Unknown tool "{name}"'
        args = args if isinstance(args, dict) else {}
        return tool.fn(**args)
    except Exception as e:
        logger.exception('Tool %s raised', name)
        return f'Error executing {name}: {str(e)}'
