"""File read/write/edit/append, search, and directory listing."""

import os
from jarvis.tools.registry import register


@register(
    {
        'type': 'function',
        'function': {
            'name': 'read_file',
            'description': "Use when asked to read or inspect a file's contents. Don't use when asked to open it in an app, list a folder, or edit it. EN: 'Read notes.txt.' ID: 'Baca isi notes.txt.'",
            'parameters': {
                'type': 'object',
                'properties': {
                    'path': {'type': 'string', 'description': 'Path to the file to read'}
                },
                'required': ['path']
            }
        }
    },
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
            'description': "Use when asked to open an existing file in its default app. Don't use when asked to read its contents, create a file, or open a folder. EN: 'Open report.pdf.' ID: 'Buka laporan.pdf.'",
            'parameters': {
                'type': 'object',
                'properties': {
                    'path': {'type': 'string', 'description': 'Path to an existing local file'}
                },
                'required': ['path']
            }
        }
    },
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
            'description': "Use when asked to create or overwrite a file, including saving code to a path. Don't use when asked to answer code in chat or edit existing text. EN: 'Save this as rename.py.' ID: 'Simpan kode ke main.py.'",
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
            'description': "Use when asked to change specific existing text in a file. Don't use when asked to create a new file, read it, or rewrite the whole file. EN: 'Change port 8000 to 9000.' ID: 'Ganti teks di config.py.'",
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
            'description': "Use when asked to add text to the end of a file. Don't use when asked to create a file with content or modify text in the middle. EN: 'Append this line to log.txt.' ID: 'Tambahkan baris ke log.txt.'",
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
            'description': "Use when asked to find files by name, extension, or folder. Don't use when asked to read a known file, open it, or scan installed apps. EN: 'Find PDFs in Downloads.' ID: 'Cari file PDF di Downloads.'",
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
            'description': "Use when asked what is inside a folder. Don't use when asked to search by filename across folders or read a file. EN: 'List my Downloads folder.' ID: 'Lihat isi folder Downloads.'",
            'parameters': {
                'type': 'object',
                'properties': {
                    'path': {'type': 'string', 'description': 'Directory path to list', 'default': '.'}
                },
                'required': []
            }
        }
    },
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
