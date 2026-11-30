"""File read/write/edit/append, search, and directory listing.

All path resolution and protection rules flow through `jarvis.security.paths.PathPolicy`
for defense-in-depth alongside the centralized `PolicyEngine` in `execute_tool()`.
"""

import os
import tempfile
from jarvis.security.paths import PathPolicy
from jarvis.tools.registry import get_policy_engine, register


def _active_path_policy() -> PathPolicy:
    return get_policy_engine().path_policy


def _read_text_with_encoding(resolved: str) -> tuple[str, str]:
    """Read text file supporting UTF-8-SIG, UTF-8, UTF-16, and Windows-1252; reject binary files."""
    with open(resolved, 'rb') as f:
        raw = f.read()

    if raw.startswith((b'\xff\xfe', b'\xfe\xff')):
        return raw.decode('utf-16'), 'utf-16'
    if raw.startswith(b'\xef\xbb\xbf'):
        return raw.decode('utf-8-sig'), 'utf-8-sig'
    if b'\x00' in raw[:8192]:
        raise ValueError('Unsupported binary file (contains null bytes).')

    for enc in ('utf-8', 'cp1252'):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    raise ValueError('Unable to decode file with UTF-8, UTF-16, or Windows-1252.')


def _atomic_write_text(resolved: str, content: str, encoding: str = 'utf-8') -> None:
    """Write text atomically via a temporary file in the same directory."""
    parent = os.path.dirname(os.path.abspath(resolved))
    if parent:
        os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix='.jarvis_tmp_', dir=parent or None)
    try:
        with os.fdopen(fd, 'w', encoding=encoding, newline='') as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, resolved)
    except Exception:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except Exception:
            pass
        raise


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
        check = _active_path_policy().validate_read(str(path or ''))
        if not check.allowed:
            return f'Error reading file: {check.reason}'
        resolved = check.resolved_path
        if not os.path.exists(resolved):
            return f'File not found at path: {resolved}'
        if not os.path.isfile(resolved):
            return f'Error reading file: path is not a regular file: {resolved}'
        content, _enc = _read_text_with_encoding(resolved)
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
        if expanded.startswith(('\\\\', '//')):
            return 'Error opening file: network and device paths are not allowed.'

        check = _active_path_policy().validate_read(raw_path)
        if not check.allowed:
            if 'UNC network and Windows device paths' in check.reason or 'network or device path' in check.reason:
                return 'Error opening file: network and device paths are not allowed.'
            return f'Error opening file: {check.reason}'

        resolved = check.resolved_path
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
        check = _active_path_policy().validate_write(str(path or ''))
        if not check.allowed:
            return f'Error writing file: {check.reason}'
        resolved = check.resolved_path
        _atomic_write_text(resolved, content, encoding='utf-8')
        return f'File saved successfully: {resolved}, Master.'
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
                    'replace_text': {'type': 'string', 'description': 'New text to replace it with'},
                    'replace_all': {'type': 'boolean', 'description': 'Replace all occurrences instead of only the first (default false)', 'default': False},
                    'expected_original': {'type': 'string', 'description': 'Optional expected full file content to guard against concurrent edits'}
                },
                'required': ['path', 'find_text', 'replace_text']
            }
        }
    },
)
def _edit_file(path, find_text, replace_text, replace_all=False, expected_original=None):
    """Finds and replaces specific text within a file safely with atomic write."""
    try:
        check = _active_path_policy().validate_write(str(path or ''))
        if not check.allowed:
            return f'Error editing file: {check.reason}'
        resolved = check.resolved_path
        if not os.path.exists(resolved):
            return f'File not found at path: {resolved}'
        content, enc = _read_text_with_encoding(resolved)
        if expected_original is not None and content != expected_original:
            return f'Error editing file: {resolved} changed since it was read (expected_original mismatch).'
        if find_text not in content:
            return f'The specified target text was not found inside {resolved}, Master.'
        if replace_all:
            count = content.count(find_text)
            new_content = content.replace(find_text, replace_text)
        else:
            count = 1
            new_content = content.replace(find_text, replace_text, 1)
        _atomic_write_text(resolved, new_content, encoding=enc)
        return f'File {resolved} updated successfully ({count} replacement(s)), Master.'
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
        check = _active_path_policy().validate_write(str(path or ''))
        if not check.allowed:
            return f'Error appending to file: {check.reason}'
        resolved = check.resolved_path
        parent = os.path.dirname(resolved)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(resolved, 'a', encoding='utf-8') as f:
            f.write(content + '\n')
        return f'Appended content to {resolved}, Master.'
    except Exception as e:
        return f'Error appending to file: {str(e)}'


_SKIP_SCAN_DIRS = frozenset({
    '.git', '.venv', 'venv', 'node_modules', '__pycache__',
    '.pytest_cache', '.mypy_cache', '.ruff_cache', '.vite', 'dist', 'build',
    '.ssh', '.gnupg', '.aws', '.kube', 'appdata',
})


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
    """Scans and searches for files matching query and/or extension while skipping sensitive folders."""
    policy = _active_path_policy()
    raw_dir = str(directory or '.').strip()
    target_candidate = policy.resolve_directory_alias(raw_dir) if raw_dir != '.' else '.'
    check = policy.validate_read(target_candidate)
    if not check.allowed:
        return f'Error scanning files: {check.reason}'

    target_dir = check.resolved_path
    if not os.path.exists(target_dir):
        return f'Directory not found: {directory}, Master.'

    matches = []
    q_lower = str(query or '').lower().strip()
    ext_lower = str(extension or '').lower().strip()
    if ext_lower and not ext_lower.startswith('.'):
        ext_lower = '.' + ext_lower

    for root, dirs, files in os.walk(target_dir, followlinks=False):
        dirs[:] = [
            d for d in dirs
            if d.lower() not in _SKIP_SCAN_DIRS and not os.path.islink(os.path.join(root, d))
        ]
        for f in files:
            f_lower = f.lower()
            if f_lower == '.env' or (f_lower.startswith('.env.') and f_lower not in ('.env.example', '.env.sample', '.env.template')):
                continue
            if ext_lower and not f_lower.endswith(ext_lower):
                continue
            if q_lower and q_lower not in f_lower:
                continue
            full_path = os.path.join(root, f)
            if not policy.validate_read(full_path).allowed:
                continue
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
        policy = _active_path_policy()
        raw_dir = str(path or '.').strip()
        target_candidate = policy.resolve_directory_alias(raw_dir) if raw_dir != '.' else '.'
        check = policy.validate_read(target_candidate)
        if not check.allowed:
            return f'Error: {check.reason}'
        resolved = check.resolved_path
        if not os.path.exists(resolved):
            return f'Error: Directory not found: {resolved}'
        items = os.listdir(resolved)
        result = []
        for item in sorted(items)[:100]:
            full = os.path.join(resolved, item)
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
