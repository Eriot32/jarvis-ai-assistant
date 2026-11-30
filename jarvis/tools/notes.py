"""Persistent key-value notes (remember / recall) backed by Memory."""

from jarvis.tools.registry import register


_memory = None


def set_memory(mem):
    global _memory
    _memory = mem


@register(
    {
        'type': 'function',
        'function': {
            'name': 'remember',
            'description': "Use when asked to save a durable note or fact for later. Don't use when asked for a reminder, transient chat memory, or file write. EN: 'Remember my Wi-Fi password is X.' ID: 'Ingat nama proyek saya X.'",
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
            'description': "Use when asked to retrieve a saved note or list notes. Don't use when asked for conversation history, files, or reminders. EN: 'What is my Wi-Fi password?' ID: 'Apa catatan proyek saya?'",
            'parameters': {
                'type': 'object',
                'properties': {
                    'key': {'type': 'string', 'description': 'Key to recall (leave empty to list all notes)', 'default': ''}
                },
                'required': []
            }
        }
    },
)
def _recall(key=''):
    if not _memory:
        return 'Persistent memory subsystem is unavailable.'
    if key:
        val = _memory.get_note(key)
        if val is not None:
            return f'Record for "{key}": {val}'
        matches = _memory.search_notes(key, limit=5) if hasattr(_memory, 'search_notes') else []
        if matches:
            return 'Matching records:\n' + '\n'.join(f'- {k}: {v}' for k, v in matches)
        return f'No record found for "{key}", Master.'
    else:
        notes = _memory.get_all_notes()
        if notes:
            return '\n'.join(f'- {k}: {v}' for k, v in notes.items())
        return 'No saved records found in persistent memory, Master.'
