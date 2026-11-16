"""Persistent key-value notes (remember / recall) backed by Memory."""

from jarvis.tools.registry import register, SAFE


_memory = None


def set_memory(mem):
    global _memory
    _memory = mem


@register(
    {
        'type': 'function',
        'function': {
            'name': 'remember',
            'description': 'Save a note or key-value memory that persists across reboots',
            'parameters': {
                'type': 'object',
                'properties': {
                    'key': {'type': 'string', 'description': 'Short memory label or title'},
                    'value': {'type': 'string', 'description': 'The detailed information to store'}
                },
                'required': ['key', 'value']
            }
        }
    },
    risk=SAFE,
)
def _remember(key, value):
    if _memory:
        _memory.save_note(key, value)
        return f'Archived to permanent memory: "{key}" -> "{value}", Master.'
    return 'Persistent memory subsystem is unavailable.'


@register(
    {
        'type': 'function',
        'function': {
            'name': 'recall',
            'description': 'Retrieve a saved note or list all persistent memories',
            'parameters': {
                'type': 'object',
                'properties': {
                    'key': {'type': 'string', 'description': 'Key to recall (leave empty to list all notes)', 'default': ''}
                },
                'required': []
            }
        }
    },
    risk=SAFE,
)
def _recall(key=''):
    if not _memory:
        return 'Persistent memory subsystem is unavailable.'
    if key:
        val = _memory.get_note(key)
        return f'Record for "{key}": {val}' if val else f'No record found for "{key}", Master.'
    else:
        notes = _memory.get_all_notes()
        if notes:
            return '\n'.join(f'- {k}: {v}' for k, v in notes.items())
        return 'No saved records found in persistent memory, Master.'
