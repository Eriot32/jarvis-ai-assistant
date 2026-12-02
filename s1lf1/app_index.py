"""Application catalog scanner: builds the machine app index inside data/.

Produces (all under the app's data directory):
  app_catalog.json      {"friendly name": "path (exe, .lnk or protocol)"} -
                        fed to the launcher's Tier 1.
  full_disk_apps.json   [{"name","filename","path"}] list produced by the
                        optional deep disk pass - launcher Tier 2.
  system_apps.json      editable override of built-in Windows app names -
                        launcher Tier 5 (falls back to SYSTEM_APPS_DEFAULT).

Everything here is stdlib; the module never imports anything outside config.
The UI runs scans on a background thread; updates flow through the progress
callback (which must marshal back to the Tk thread itself) and cancellation
through an threading.Event. A single writer lock protects the JSON files.
"""
import json
import os
import threading
import time
import winreg

from s1lf1.config import DATA_DIR

_lock = threading.Lock()

# Hook: tools.py assigns a cache-reset callback so freshly scanned catalogs
# become visible to the launcher without a restart. Kept as a plain module
# attribute to avoid an import cycle.
on_catalogs_changed = None

DEFAULT_SYSTEM_APPS = {
    'notepad': 'notepad.exe',
    'calc': 'calc.exe',
    'calculator': 'calc.exe',
    'cmd': 'cmd.exe',
    'terminal': 'wt.exe',
    'powershell': 'powershell.exe',
    'explorer': 'explorer.exe',
    'file explorer': 'explorer.exe',
    'task manager': 'taskmgr.exe',
    'taskmgr': 'taskmgr.exe',
    'paint': 'mspaint.exe',
    'snipping tool': 'snippingtool.exe',
    'control panel': 'control.exe',
    'settings': 'ms-settings:',
    'steam': 'steam:',
    'spotify': 'spotify:',
    'discord': 'discord:',
    'music': 'mswindowsmusic:',
    'store': 'ms-windows-store:',
    'edge': 'microsoft-edge:',
    'chrome': 'chrome.exe',
    'google chrome': 'chrome.exe',
    'brave': r'%ProgramFiles%\BraveSoftware\Brave-Browser\Application\brave.exe',
    'firefox': r'%ProgramFiles%\Mozilla Firefox\firefox.exe',
}

CATALOG_PATH = os.path.join(DATA_DIR, 'app_catalog.json')
FULL_DISK_PATH = os.path.join(DATA_DIR, 'full_disk_apps.json')
SYSTEM_APPS_PATH = os.path.join(DATA_DIR, 'system_apps.json')

# Deep scan guard rails so the optional disk pass stays bounded.
DEEP_TIME_BUDGET_SECONDS = 90.0
MAX_DEEP_EXES = 25000
_SKIP_DIR_TOKENS = (
    '$recycle.bin', 'system volume information', 'windowsapps',
    'node_modules', '__pycache__', '.git', '.venv', 'venv',
)
# Executables that are not the app the user would want to open.
_SKIP_EXE_TOKENS = ('uninstall', 'unins', 'instal', 'setup', 'crashreport',
                    'crash_report', 'elevation_service', 'crashhandler')


def _atomic_write_json(path, data):
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)


def _load_json(path, default):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return default


def ensure_system_apps_file():
    """Materialize the editable Tier-5 override once (never on import cost)."""
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        if not os.path.exists(SYSTEM_APPS_PATH):
            with _lock:
                if not os.path.exists(SYSTEM_APPS_PATH):
                    _atomic_write_json(SYSTEM_APPS_PATH, dict(DEFAULT_SYSTEM_APPS))
    except Exception:
        pass


def get_system_map():
    """Tier-5 name map: data/system_apps.json when present, else shipped defaults.

    The single file is read per launch; it is tiny, and this gives power users
    a live-editable override without touching code.
    """
    if os.path.exists(SYSTEM_APPS_PATH):
        data = _load_json(SYSTEM_APPS_PATH, None)
        if isinstance(data, dict) and data:
            return {str(k).lower().strip(): v for k, v in data.items() if v}
    return dict(DEFAULT_SYSTEM_APPS)


def _record_changed():
    hook = on_catalogs_changed
    if hook:
        try:
            hook()
        except Exception:
            pass


def record_launch(name, target):
    """Auto-learn one confirmed launch (name -> path) into app_catalog.json."""
    name = (name or '').lower().strip()
    if not name or not target or not os.path.isabs(target):
        return False
    try:
        with _lock:
            cat = _load_json(CATALOG_PATH, {})
            if not isinstance(cat, dict):
                cat = {}
            if cat.get(name.lower().strip()) == target:
                return False
            cat[name.lower().strip()] = target
            _atomic_write_json(CATALOG_PATH, cat)
        _record_changed()
        return True
    except Exception:
        return False


def foreground_exe_path():
    """Exe path of the current foreground window's process, or ''."""
    try:
        import win32gui
        import win32process
        import psutil
        hwnd = win32gui.GetForegroundWindow()
        if not hwnd:
            return ''
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        if not pid:
            return ''
        proc = psutil.Process(pid)
        return proc.exe() or ''
    except Exception:
        return ''


def name_matches(query, candidate):
    """True when query names candidate as a whole phrase, not a symbol fragment.

    '+' continues an app name, so "notepad" matches "Notepad" but not
    "Notepad++"; "chrome" still matches "Google Chrome".
    """
    q = (query or '').lower().strip()
    c = (candidate or '').lower().strip()
    if not q or not c:
        return False
    if q == c:
        return True
    start = 0
    while True:
        index = c.find(q, start)
        if index < 0:
            return False
        before = c[index - 1] if index else ''
        after = c[index + len(q):index + len(q) + 1]
        if not (before.isalnum() or before == '+') and not (after.isalnum() or after == '+'):
            return True
        start = index + 1


def looks_like(exe_path, term):
    """Plain heuristic: does a foreground exe belong to the requested app name."""
    try:
        lowered = (exe_path or '').lower()
        term = (term or '').lower().strip()
        base = os.path.splitext(os.path.basename(lowered))[0]
        if name_matches(term, base):
            return True
        pieces = lowered.replace('\\', '/').split('/')
        return any(name_matches(term, piece) for piece in pieces[:-1])
    except Exception:
        return False


def _expand(value):
    return os.path.expandvars(value) if '%' in value else value


def _registry_app_paths():
    """HKCU+HKLM App Paths: {name: exe} for entries whose target exists."""
    found = {}
    key_path = r'Software\Microsoft\Windows\CurrentVersion\App Paths'
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, key_path) as k:
                num = winreg.QueryInfoKey(k)[0]
                for i in range(num):
                    try:
                        sub = winreg.EnumKey(k, i)
                        if not sub.lower().endswith('.exe'):
                            continue
                        with winreg.OpenKey(k, sub) as sk:
                            val = winreg.QueryValue(sk, '')
                        val = _expand(str(val).strip().strip('"'))
                        if val and os.path.exists(val):
                            name = os.path.splitext(os.path.basename(sub))[0]
                            if name and 'uninstall' not in val.lower():
                                found.setdefault(name.lower(), val)
                    except OSError:
                        continue
        except OSError:
            continue
    return found


def _start_menu_lnks():
    """All Start Menu shortcut paths (resolved as startfile-valid .lnk)."""
    out = {}
    dirs = [
        os.path.expandvars(r'%ProgramData%\Microsoft\Windows\Start Menu\Programs'),
        os.path.expandvars(r'%APPDATA%\Microsoft\Windows\Start Menu\Programs'),
    ]
    for base in dirs:
        if not os.path.isdir(base):
            continue
        for root, _, files in os.walk(base):
            for f in files:
                if f.lower().endswith('.lnk'):
                    name = os.path.splitext(f)[0]
                    if name and 'uninstall' not in name.lower():
                        out.setdefault(name.lower(), os.path.join(root, f))
    return out


def _program_root_exes():
    """Fast heuristic on common install roots: top-level exe matching the dir."""
    out = {}
    roots = [os.path.expandvars(r'%ProgramFiles%'),
             os.path.expandvars(r'%ProgramFiles(x86)%'),
             os.path.expandvars(r'%LocalAppData%\Programs')]
    for base in roots:
        if not os.path.isdir(base):
            continue
        try:
            for sub in os.scandir(base):
                if not sub.is_dir(follow_symlinks=False):
                    continue
                dir_name = sub.name.lower()
                exe_path = os.path.join(sub.path, f'{dir_name}.exe')
                if os.path.isfile(exe_path):
                    out.setdefault(dir_name, exe_path)
        except OSError:
            continue
    return out


def run_fast_scan():
    """Seconds-fast catalog build: App Paths + program roots + Start Menu."""
    cat = {}
    for source in (_registry_app_paths(), _program_root_exes(), _start_menu_lnks()):
        for name, path in source.items():
            cat.setdefault(name, path)
    return cat


def run_deep_scan(cancel=None, progress=None, base_catalog=None):
    """Optional disk pass over Program Files roots -> full_disk_apps.json list.

    Bounded by a time budget and exe count; every item is {name, filename,
    path} matching the loader in tools.py. Never overwashes catalog entries.
    """
    cat = dict(base_catalog or {})
    disk = list(_load_json(FULL_DISK_PATH, []))
    if not isinstance(disk, list):
        disk = []
    known = set()
    for item in disk:
        for value in (item.get('name'), item.get('filename')):
            if value:
                known.add(str(value).lower().strip())
    for existing_name in cat:
        known.add(existing_name)

    found = 0
    timed_out = False
    roots = [os.path.expandvars(r'%ProgramFiles%'),
             os.path.expandvars(r'%ProgramFiles(x86)%'),
             os.path.expandvars(r'%LocalAppData%\Programs')]
    deadline = time.monotonic() + DEEP_TIME_BUDGET_SECONDS
    dirs_scanned = 0
    for base in roots:
        if not os.path.isdir(base) or (cancel is not None and cancel.is_set()):
            continue
        stack = [base]
        while stack:
            if cancel is not None and cancel.is_set():
                break
            if time.monotonic() > deadline or found >= MAX_DEEP_EXES:
                timed_out = True
                break
            current = stack.pop()
            dirs_scanned += 1
            try:
                entries = list(os.scandir(current))
            except OSError:
                continue
            dirs = []
            for entry in entries:
                try:
                    if entry.is_dir(follow_symlinks=False):
                        if not any(tok in entry.name.lower() for tok in _SKIP_DIR_TOKENS):
                            dirs.append(entry.path)
                        continue
                    if not entry.name.lower().endswith('.exe'):
                        continue
                    stem_low = os.path.splitext(entry.name)[0].lower()
                    if any(tok in stem_low for tok in _SKIP_EXE_TOKENS):
                        continue
                    full = entry.path
                    if stem_low and stem_low not in known:
                        known.add(stem_low)
                        disk.append({'name': stem_low, 'filename': '.exe', 'path': full})
                        found += 1
                except OSError:
                    continue
            stack.extend(reversed(dirs))
            if progress and dirs_scanned % 25 == 0:
                progress(f'Indexing: {found} apps found ({dirs_scanned} folders)...')

    return found, disk, timed_out


def _write_catalogs(fast_catalog, disk, deep_note=''):
    with _lock:
        os.makedirs(DATA_DIR, exist_ok=True)
        merged = _load_json(CATALOG_PATH, {})
        if not isinstance(merged, dict):
            merged = {}
        additions = 0
        for name, path in fast_catalog.items():
            if merged.get(name) != path:
                additions += 1
            merged.setdefault(name, path)
        _atomic_write_json(CATALOG_PATH, merged)
        disk_count = 0
        if disk is not None:
            _atomic_write_json(FULL_DISK_PATH, disk)
            disk_count = len(disk)
    _record_changed()
    summary = (f'Catalog refreshed: {len(merged)} named apps in app_catalog.json '
               f'({additions} new).')
    if disk is not None:
        summary += f' Disk index: {disk_count} executables in full_disk_apps.json{deep_note}.'
    return summary


def run_scan(deep=False, cancel=None, progress=None, ensure_system_file=True):
    """Public entry: fast by default, optional deep pass. Returns a summary str."""
    if ensure_system_file:
        ensure_system_apps_file()
    fast = run_fast_scan()
    disk = None
    note = ''
    if deep:
        found, disk, timed_out = run_deep_scan(cancel=cancel, progress=progress,
                                               base_catalog=fast)
        if timed_out:
            note = ' (stopped at the time/app budget)'
        if progress:
            progress(f'Disk pass done: {found} new executables indexed.')
    summary = ''
    if progress:
        progress('Writing catalog...')
    summary = _write_catalogs(fast, disk, note)
    return summary


def catalogs_present():
    """True once the user has at least one scanned catalog file on disk."""
    return os.path.exists(CATALOG_PATH) or os.path.exists(FULL_DISK_PATH)
