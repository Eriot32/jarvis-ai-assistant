"""File read/write/edit/append, search, and directory listing."""

import os
from jarvis.tools.registry import register, SAFE, CONFIRM


@register(
    {
        'type': 'function',
        'function': {
            'name': 'read_file',
            'description': 'Read the contents of a file on the local filesystem',
            'parameters': {
                'type': 'object',
                'properties': {
                    'path': {'type': 'string', 'description': 'Path to the file to read'}
                },
                'required': ['path']
            }
        }
    },
    risk=SAFE,
)
def _read_file(path):
    try:
        path = os.path.expanduser(path)
        if not os.path.exists(path):
            return f'File not found at path: {path}'
        with open(path, 'r', encoding='utf-8', errors='replace') as f:
            content = f.read()
        if len(content) > 5000:
            content = content[:5000] + f'\n... [Truncated for brevity, {len(content)} total characters]'
        return content
    except Exception as e:
        return f'Error reading file: {str(e)}'


@register(
    {
        'type': 'function',
        'function': {
            'name': 'open_file',
            'description': 'Open an existing local file with its Windows default application. Does not read or modify the file.',
            'parameters': {
                'type': 'object',
                'properties': {
                    'path': {'type': 'string', 'description': 'Path to an existing local file'}
                },
                'required': ['path']
            }
        }
    },
    risk=CONFIRM,
)
def _open_file(path):
    """Open a regular local file using its Windows file association."""
    try:
        raw_path = str(path or '').strip()
        if not raw_path:
            return 'Error opening file: a file path is required.'

        expanded = os.path.expandvars(os.path.expanduser(raw_path))
        # Refuse UNC shares and Windows device namespaces: opening these can
        # trigger remote content or access special device paths.
        if expanded.startswith(('\\\\', '//')):
            return 'Error opening file: network and device paths are not allowed.'

        # Resolve symlinks/junctions before the final path check as well, so a
        # local-looking link cannot redirect the default handler to a UNC path.
        resolved = os.path.realpath(os.path.abspath(os.path.normpath(expanded)))
        if resolved.startswith(('\\\\', '//')):
            return 'Error opening file: network and device paths are not allowed.'
        if not os.path.exists(resolved):
            return f'File not found at path: {resolved}'
        if not os.path.isfile(resolved):
            return f'Cannot open this path because it is not a regular file: {resolved}'

        opener = getattr(os, 'startfile', None)
        if opener is None:
            return 'Error opening file: this action is only supported on Windows.'
        opener(resolved)
        return f'Opened file with its default application: {resolved}, Master.'
    except Exception as exc:
        return f'Error opening file: {exc}'


@register(
    {
        'type': 'function',
        'function': {
            'name': 'write_file',
            'description': 'Write or overwrite content to a file',
            'parameters': {
                'type': 'object',
                'properties': {
                    'path': {'type': 'string', 'description': 'Path to the file'},
                    'content': {'type': 'string', 'description': 'Text content to write'}
                },
                'required': ['path', 'content']
            }
        }
    },
    risk=CONFIRM,
)
def _write_file(path, content):
    try:
        path = os.path.expanduser(path)
        os.makedirs(os.path.dirname(path) if os.path.dirname(path) else '.', exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(content)
        return f'File saved successfully: {path}, Master.'
    except Exception as e:
        return f'Error writing file: {str(e)}'


@register(
    {
        'type': 'function',
        'function': {
            'name': 'edit_file',
            'description': 'Find specific text within an existing file and replace it with new content',
            'parameters': {
                'type': 'object',
                'properties': {
                    'path': {'type': 'string', 'description': 'Path to the file to modify'},
                    'find_text': {'type': 'string', 'description': 'Existing text block to find'},
                    'replace_text': {'type': 'string', 'description': 'New text to replace it with'}
                },
                'required': ['path', 'find_text', 'replace_text']
            }
        }
    },
    risk=CONFIRM,
)
def _edit_file(path, find_text, replace_text):
    """Finds and replaces specific text within a file."""
    try:
        path = os.path.expanduser(path)
        if not os.path.exists(path):
            return f'File not found at path: {path}'
        with open(path, 'r', encoding='utf-8', errors='replace') as f:
            content = f.read()
        if find_text not in content:
            return f'The specified target text was not found inside {path}, Master.'
        new_content = content.replace(find_text, replace_text)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(new_content)
        return f'File {path} updated successfully, Master.'
    except Exception as e:
        return f'Error editing file: {str(e)}'


@register(
    {
        'type': 'function',
        'function': {
            'name': 'append_file',
            'description': 'Append text to the end of a file (creates it if missing)',
            'parameters': {
                'type': 'object',
                'properties': {
                    'path': {'type': 'string', 'description': 'Path to the file'},
                    'content': {'type': 'string', 'description': 'Content to append'}
                },
                'required': ['path', 'content']
            }
        }
    },
    risk=CONFIRM,
)
def _append_file(path, content):
    """Appends content to the end of a file."""
    try:
        path = os.path.expanduser(path)
        os.makedirs(os.path.dirname(path) if os.path.dirname(path) else '.', exist_ok=True)
        with open(path, 'a', encoding='utf-8') as f:
            f.write(content + '\n')
        return f'Appended content to {path}, Master.'
    except Exception as e:
        return f'Error appending to file: {str(e)}'


@register(
    {
        'type': 'function',
        'function': {
            'name': 'scan_files',
            'description': 'Scan and search for files and folders by keyword, extension, or directory (e.g. search downloads for pdfs)',
            'parameters': {
                'type': 'object',
                'properties': {
                    'directory': {'type': 'string', 'description': 'Folder to scan (e.g. "downloads", "desktop", "documents", or "C:\\...")', 'default': '.'},
                    'query': {'type': 'string', 'description': 'Filename keyword to filter by', 'default': ''},
                    'extension': {'type': 'string', 'description': 'File extension filter (e.g. ".pdf", ".py", ".png", ".txt")', 'default': ''},
                    'max_results': {'type': 'integer', 'description': 'Maximum results to list', 'default': 25}
                },
                'required': []
            }
        }
    },
    risk=SAFE,
)
def _scan_files(directory='.', query='', extension='', max_results=30):
    """Scans and searches for files matching query and/or extension, resolving drive paths and user folders."""
    alias_dirs = {
        'downloads': os.path.expanduser(r'~\Downloads'),
        'desktop': os.path.expanduser(r'~\Desktop'),
        'documents': os.path.expanduser(r'~\Documents'),
        'pictures': os.path.expanduser(r'~\Pictures'),
        'videos': os.path.expanduser(r'~\Videos'),
        'home': os.path.expanduser('~'),
    }
    clean_dir = directory.lower().strip().replace('/', '\\')
    target_dir = alias_dirs.get(clean_dir, os.path.expanduser(directory))

    if not os.path.exists(target_dir):
        for drive in [r'C:\\', r'D:\\', r'E:\\']:
            cand = os.path.join(drive, directory.lstrip('\\/'))
            if os.path.exists(cand):
                target_dir = cand
                break

    if not os.path.exists(target_dir):
        return f'Directory not found: {directory}, Master.'

    matches = []
    q_lower = query.lower().strip()
    ext_lower = extension.lower().strip()
    if ext_lower and not ext_lower.startswith('.'):
        ext_lower = '.' + ext_lower

    for root, dirs, files in os.walk(target_dir):
        for f in files:
            f_lower = f.lower()
            if ext_lower and not f_lower.endswith(ext_lower):
                continue
            if q_lower and q_lower not in f_lower:
                continue
            full_path = os.path.join(root, f)
            try:
                size = os.path.getsize(full_path)
                matches.append(f'{f} ({_format_size(size)}) -> {full_path}')
            except Exception:
                matches.append(full_path)
            if len(matches) >= max_results:
                break
        if len(matches) >= max_results:
            break

    if not matches:
        return f'No files matching query="{query}" ext="{extension}" found in {target_dir}, Master.'
    return f'Located {len(matches)} matching file(s) in {target_dir}, Master:\n' + '\n'.join(matches)


@register(
    {
        'type': 'function',
        'function': {
            'name': 'list_directory',
            'description': 'List all files and subdirectories in a directory',
            'parameters': {
                'type': 'object',
                'properties': {
                    'path': {'type': 'string', 'description': 'Directory path to list', 'default': '.'}
                },
                'required': []
            }
        }
    },
    risk=SAFE,
)
def _list_directory(path='.'):
    try:
        path = os.path.expanduser(path)
        if not os.path.exists(path):
            cand = os.path.join(r'C:\\', path.lstrip('\\/'))
            if os.path.exists(cand):
                path = cand
        items = os.listdir(path)
        result = []
        for item in sorted(items):
            full = os.path.join(path, item)
            if os.path.isdir(full):
                result.append(f'[DIR]  {item}')
            else:
                size = os.path.getsize(full)
                result.append(f'[FILE] {item} ({_format_size(size)})')
        return '\n'.join(result) if result else '(Empty directory)'
    except Exception as e:
        return f'Error: {str(e)}'


def _format_size(size):
    for unit in ['B', 'KB', 'MB', 'GB']:
        if size < 1024:
            return f'{size:.1f}{unit}'
        size /= 1024
    return f'{size:.1f}TB'
