"""Centralized filesystem & path security policy for J.A.R.V.I.S.

Enforces:
- Consistent `%ENVVAR%` and `~` expansion across all file tools
- Rejection of UNC (`\\\\server\\share`), device (`\\\\?\\`, `\\\\.\\`), and DOS device names
- Symlink & parent-traversal resolution (`os.path.realpath`) on both link and target
- Hard protection of sensitive secrets (`.ssh`, `.env`, Windows Credentials, `data/config.json`)
- Hard write protection of system/application roots (`Windows`, `Program Files`, `Startup`, `APP_DIR`)
- Workspace boundary classification (`workspace` -> Tier 1, `outside_workspace` -> Tier 2)
"""

from dataclasses import dataclass
import os
import re

from jarvis.config import APP_DIR, DATA_DIR, load_config

_RESERVED_DOS_NAMES = frozenset({
    'con', 'prn', 'aux', 'nul',
    *(f'com{i}' for i in range(1, 10)),
    *(f'lpt{i}' for i in range(1, 10)),
})

_SENSITIVE_DIR_NAMES = frozenset({
    '.ssh', '.gnupg', '.aws', '.kube',
})

_SENSITIVE_FILE_NAMES = frozenset({
    '.env', '.netrc', '.npmrc', '.pypirc',
    'id_rsa', 'id_ed25519', 'id_ecdsa', 'id_dsa', 'authorized_keys',
})

_SAFE_ENV_TEMPLATES = frozenset({
    '.env.example', '.env.sample', '.env.template',
})

_PROTECTED_DATA_FILES = frozenset({
    'config.json',
    'security_audit.jsonl',
    'chat_history.sqlite3',
    'chat_history.sqlite3-wal',
    'chat_history.sqlite3-shm',
    'jarvis_memory.db',
    'jarvis_memory.db-wal',
    'jarvis_memory.db-shm',
    'jarvis_memory.db-journal',
})

EXECUTABLE_EXTENSIONS = frozenset({
    '.exe', '.bat', '.cmd', '.ps1', '.psm1', '.vbs', '.vbe', '.js', '.jse',
    '.wsf', '.wsh', '.hta', '.msi', '.msp', '.scr', '.pif', '.com', '.reg',
    '.cpl', '.msc', '.jar', '.lnk',
})


@dataclass(frozen=True)
class PathCheckResult:
    allowed: bool
    resolved_path: str
    zone: str  # 'workspace' | 'outside_workspace' | 'protected' | 'invalid'
    reason: str = ''


def _norm_case_slash(p: str) -> str:
    return os.path.normcase(os.path.normpath(p))


def _is_within(child: str, parent: str) -> bool:
    if not child or not parent:
        return False
    c = _norm_case_slash(child)
    p = _norm_case_slash(parent)
    try:
        return os.path.commonpath([c, p]) == p
    except ValueError:
        return False


class PathPolicy:
    """Centralized path validator and workspace classifier."""

    def __init__(
        self,
        approved_workspaces=None,
        app_dir: str | None = None,
        data_dir: str | None = None,
        user_home: str | None = None,
    ):
        self.app_dir = os.path.realpath(os.path.abspath(app_dir or APP_DIR))
        self.data_dir = os.path.realpath(os.path.abspath(data_dir or DATA_DIR))
        self.user_home = os.path.realpath(os.path.abspath(user_home or os.path.expanduser('~')))
        self._explicit_workspaces = approved_workspaces

    def get_approved_workspaces(self) -> list[str]:
        raw_list = self._explicit_workspaces
        if raw_list is None:
            try:
                cfg = load_config()
                raw_list = cfg.get('approved_workspaces') or []
            except Exception:
                raw_list = []
        if not raw_list:
            raw_list = [os.path.join(self.user_home, 'Documents', 'JarvisWorkspace')]

        resolved = []
        for item in raw_list:
            if not item or not str(item).strip():
                continue
            exp = os.path.expanduser(os.path.expandvars(str(item).strip()))
            resolved.append(os.path.realpath(os.path.abspath(exp)))
        return resolved

    def resolve_directory_alias(self, raw_dir: str) -> str:
        """Resolve human aliases ('downloads', 'desktop', 'documents') or standard paths."""
        clean = str(raw_dir or '').strip().strip('"').strip("'")
        if not clean:
            ws = self.get_approved_workspaces()
            return ws[0] if ws else self.user_home

        key = clean.lower().rstrip('/\\')
        aliases = {
            'downloads': 'Downloads',
            'download': 'Downloads',
            'desktop': 'Desktop',
            'documents': 'Documents',
            'docs': 'Documents',
            'pictures': 'Pictures',
            'photos': 'Pictures',
            'music': 'Music',
            'videos': 'Videos',
            'home': '',
            'user': '',
            '~': '',
        }
        if key in aliases:
            sub = aliases[key]
            if not sub:
                return self.user_home
            standard = os.path.join(self.user_home, sub)
            if os.path.isdir(standard):
                return standard
            for env_var in ('OneDrive', 'OneDriveConsumer', 'OneDriveCommercial'):
                od = os.environ.get(env_var)
                if od:
                    od_sub = os.path.join(od, sub)
                    if os.path.isdir(od_sub):
                        return od_sub
            return standard

        return os.path.expanduser(os.path.expandvars(clean))

    @staticmethod
    def _reject_raw_syntax(raw_path: str) -> str | None:
        if not isinstance(raw_path, str) or not raw_path.strip():
            return 'A non-empty local file path is required.'
        if '\x00' in raw_path:
            return 'Invalid file path (NUL character).'
        stripped = raw_path.strip().strip('"').strip("'")
        if not stripped:
            return 'A non-empty local file path is required.'
        if stripped.startswith('\\\\') or stripped.startswith('//'):
            return 'Blocked unsafe path: UNC network and Windows device paths are not permitted.'

        expanded = os.path.expanduser(os.path.expandvars(stripped))
        if expanded.startswith('\\\\') or expanded.startswith('//'):
            return 'Blocked unsafe path: UNC network and Windows device paths are not permitted.'

        # Check every path segment for reserved DOS device names (e.g. CON, NUL.txt)
        norm = expanded.replace('/', '\\')
        parts = [p for p in norm.split('\\') if p and not re.match(r'^[A-Za-z]:$', p)]
        for seg in parts:
            stem = seg.split('.', 1)[0].strip().lower()
            if stem in _RESERVED_DOS_NAMES:
                return f'Blocked unsafe path: reserved Windows device name "{seg}".'
        return None

    def _is_sensitive_secret_path(self, candidate: str) -> str | None:
        """Return reason string if `candidate` touches credentials, keys, `.env`, or Jarvis config."""
        norm = _norm_case_slash(candidate)
        parts = [p.lower() for p in norm.replace('/', '\\').split('\\') if p]
        base = parts[-1] if parts else ''

        for seg in parts:
            if seg in _SENSITIVE_DIR_NAMES:
                return f'Access denied: "{seg}" is a protected credential/key directory.'

        if base in _SENSITIVE_FILE_NAMES:
            return f'Access denied: "{base}" is a protected secret/configuration file.'
        if base.startswith('.env.') and base not in _SAFE_ENV_TEMPLATES:
            return f'Access denied: "{base}" is a protected environment secret file.'
        if base.startswith('.config-') and base.endswith('.tmp') and _is_within(candidate, self.data_dir):
            return 'Access denied: protected application configuration file.'

        if _is_within(candidate, self.data_dir) and base in _PROTECTED_DATA_FILES:
            return f'Access denied: "data/{base}" is a protected J.A.R.V.I.S. internal file.'

        # Windows Credential Manager / DPAPI / Vault directories
        cred_roots = [
            os.path.join(self.user_home, 'AppData', 'Local', 'Microsoft', 'Credentials'),
            os.path.join(self.user_home, 'AppData', 'Roaming', 'Microsoft', 'Credentials'),
            os.path.join(self.user_home, 'AppData', 'Local', 'Microsoft', 'Vault'),
            os.path.join(self.user_home, 'AppData', 'Roaming', 'Microsoft', 'Vault'),
            os.path.join(self.user_home, 'AppData', 'Roaming', 'Microsoft', 'Protect'),
        ]
        prog_data = os.environ.get('ProgramData')
        if prog_data:
            cred_roots.append(os.path.join(prog_data, 'Microsoft', 'Crypto'))
        for cr in cred_roots:
            if _is_within(candidate, cr):
                return 'Access denied: Windows Credential/DPAPI storage is protected.'
        return None

    def _is_protected_system_or_app_write(self, candidate: str, workspaces: list[str]) -> str | None:
        """Return reason string if `candidate` is a system, Program Files, Startup, or app code path."""
        sys_roots = []
        for env_key in ('SystemRoot', 'windir', 'ProgramFiles', 'ProgramFiles(x86)', 'ProgramW6432', 'ProgramData'):
            val = os.environ.get(env_key)
            if val:
                sys_roots.append(os.path.realpath(os.path.abspath(val)))
        # Ensure standard Windows defaults are always guarded even if env vars are stripped
        sys_roots.extend([r'C:\Windows', r'C:\Program Files', r'C:\Program Files (x86)', r'C:\ProgramData'])

        for sr in sys_roots:
            if _is_within(candidate, sr):
                return f'Write blocked: "{sr}" is a protected Windows system directory.'

        startup_dirs = [
            os.path.join(self.user_home, 'AppData', 'Roaming', 'Microsoft', 'Windows', 'Start Menu', 'Programs', 'Startup'),
        ]
        for sd in startup_dirs:
            if _is_within(candidate, sd):
                return 'Write blocked: Windows Startup folder is protected.'

        # Protect J.A.R.V.I.S. application code and data directory unless an explicit approved workspace is nested
        in_explicit_ws = any(_is_within(candidate, ws) for ws in workspaces)
        if not in_explicit_ws and (_is_within(candidate, self.app_dir) or _is_within(candidate, self.data_dir)):
            return 'Write blocked: J.A.R.V.I.S. application and data directories are protected.'

        return None

    def _resolve_pair(self, raw_path: str, for_write: bool = False) -> tuple[str, str]:
        stripped = raw_path.strip().strip('"').strip("'")
        expanded = os.path.expanduser(os.path.expandvars(stripped))
        if for_write and not os.path.isabs(expanded):
            # Block relative attempts targeting app data/config directly (e.g. "data/config.json")
            cwd_abs = os.path.abspath(expanded)
            if self._is_sensitive_secret_path(cwd_abs):
                return cwd_abs, os.path.realpath(cwd_abs)
            ws = self.get_approved_workspaces()
            base_root = ws[0] if ws else os.getcwd()
            lexical_abs = os.path.abspath(os.path.join(base_root, expanded))
        else:
            lexical_abs = os.path.abspath(expanded)
        real_abs = os.path.realpath(lexical_abs)
        return lexical_abs, real_abs

    def validate_read(self, raw_path: str) -> PathCheckResult:
        err = self._reject_raw_syntax(raw_path)
        if err:
            return PathCheckResult(False, '', 'invalid', err)

        lexical_abs, real_abs = self._resolve_pair(raw_path)
        if real_abs.startswith('\\\\') or real_abs.startswith('//'):
            return PathCheckResult(
                False, real_abs, 'invalid',
                'Blocked unsafe path: symlink resolves to a network or device path.',
            )

        for candidate in (lexical_abs, real_abs):
            secret_err = self._is_sensitive_secret_path(candidate)
            if secret_err:
                return PathCheckResult(False, real_abs, 'protected', secret_err)

        workspaces = self.get_approved_workspaces()
        in_ws = any(_is_within(real_abs, ws) for ws in workspaces)
        zone = 'workspace' if in_ws else 'outside_workspace'
        return PathCheckResult(True, real_abs, zone, '')

    def validate_write(self, raw_path: str) -> PathCheckResult:
        err = self._reject_raw_syntax(raw_path)
        if err:
            return PathCheckResult(False, '', 'invalid', err)

        lexical_abs, real_abs = self._resolve_pair(raw_path, for_write=True)
        if real_abs.startswith('\\\\') or real_abs.startswith('//'):
            return PathCheckResult(
                False, real_abs, 'invalid',
                'Blocked unsafe path: symlink resolves to a network or device path.',
            )

        workspaces = self.get_approved_workspaces()
        for candidate in (lexical_abs, real_abs):
            secret_err = self._is_sensitive_secret_path(candidate)
            if secret_err:
                return PathCheckResult(False, real_abs, 'protected', secret_err)
            sys_err = self._is_protected_system_or_app_write(candidate, workspaces)
            if sys_err:
                return PathCheckResult(False, real_abs, 'protected', sys_err)

        # Both the requested lexical path and resolved realpath must be inside an approved workspace
        # to qualify as a Tier 1 workspace write (prevents workspace symlink -> outside write bypass).
        in_ws = (
            any(_is_within(real_abs, ws) for ws in workspaces)
            and any(_is_within(lexical_abs, ws) for ws in workspaces)
        )
        zone = 'workspace' if in_ws else 'outside_workspace'
        return PathCheckResult(True, real_abs, zone, '')

    @staticmethod
    def is_Sensitive_dir_name(name: str) -> bool:
        return str(name or '').strip().lower() in _SENSITIVE_DIR_NAMES

    @staticmethod
    def is_executable_path(path: str) -> bool:
        ext = os.path.splitext(str(path or ''))[1].lower()
        return ext in EXECUTABLE_EXTENSIONS
