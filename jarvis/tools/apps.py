"""Application launching/closing, the 6-tier resolver, and chat/channel openers."""

import os
import json
import webbrowser
import psutil
import time
import winreg
import urllib.parse
import re
import threading
from jarvis import app_index
from jarvis.config import DATA_DIR
from jarvis.tools.registry import register


_app_launch_lock = threading.Lock()


_recent_app_launches = {}


APP_LAUNCH_COOLDOWN_SECONDS = 12.0


def _bring_app_to_front(term):
    """Restores and brings any existing window matching term to the foreground."""
    matched = False
    try:
        import win32gui, win32con
        def cb(hwnd, _):
            nonlocal matched
            if win32gui.IsWindowVisible(hwnd):
                txt = win32gui.GetWindowText(hwnd).lower()
                if term in txt:
                    win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
                    win32gui.SetForegroundWindow(hwnd)
                    matched = True
            return True
        win32gui.EnumWindows(cb, None)
    except Exception:
        pass
    return matched


def _confirm_launch_and_learn(term):
    """After a Tier-6 launch: bring to front; if a matching window is really
    in front, learn its exe path into app_catalog.json so Tier 1 covers it."""
    time.sleep(2.0)
    _bring_app_to_front(term)
    try:
        exe = app_index.foreground_exe_path()
        if exe and app_index.looks_like(exe, term):
            app_index.record_launch(term, exe)
    except Exception:
        pass


def _claim_app_launch(app_key):
    """Reserve one launch per app briefly, preventing duplicate model calls."""
    now = time.monotonic()
    with _app_launch_lock:
        last_launch = _recent_app_launches.get(app_key)
        if last_launch is not None and now - last_launch < APP_LAUNCH_COOLDOWN_SECONDS:
            return False
        _recent_app_launches[app_key] = now
        return True


_APP_CATALOG_CACHE = None


_FULL_DISK_CACHE = None


def _get_app_catalogs():
    """Loads and caches the user-editable catalogs inside the app's data folder."""
    global _APP_CATALOG_CACHE, _FULL_DISK_CACHE
    if _APP_CATALOG_CACHE is None:
        _APP_CATALOG_CACHE = {}
        cat_path = os.path.join(DATA_DIR, 'app_catalog.json')
        if os.path.exists(cat_path):
            try:
                with open(cat_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    for k, v in data.items():
                        k_low = k.lower().strip()
                        if 'uninstall' not in k_low and 'installer' not in k_low:
                            _APP_CATALOG_CACHE[k_low] = v
            except Exception:
                pass

    if _FULL_DISK_CACHE is None:
        _FULL_DISK_CACHE = {}
        disk_path = os.path.join(DATA_DIR, 'full_disk_apps.json')
        if os.path.exists(disk_path):
            try:
                with open(disk_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    for item in data:
                        name = item.get('name', '').lower().strip()
                        fn = item.get('filename', '').lower().strip()
                        path = item.get('path', '')
                        if name and name not in _FULL_DISK_CACHE:
                            _FULL_DISK_CACHE[name] = path
                        if fn and fn not in _FULL_DISK_CACHE:
                            _FULL_DISK_CACHE[fn] = path
            except Exception:
                pass

    return _APP_CATALOG_CACHE, _FULL_DISK_CACHE


def _reset_catalog_caches():
    """Called by app_index after a scan/learn so the next launch sees fresh data."""
    global _APP_CATALOG_CACHE, _FULL_DISK_CACHE
    _APP_CATALOG_CACHE = None
    _FULL_DISK_CACHE = None


def _catalog_candidates(query, catalog):
    """Return deterministic partial matches, preferring the closest name.

    Exact matches are handled by the caller. Partial matches require whole
    token phrases (not arbitrary character substrings). Prefer a catalog name
    beginning with the requested phrase, then the closest token-count match;
    alphabetical tie-breaking makes results independent of JSON insertion order.
    """
    wanted = query.casefold().strip()
    if not wanted:
        return []

    wanted_tokens = tuple(re.findall(r'[a-z0-9]+', wanted))
    if not wanted_tokens:
        return []

    def contains_phrase(haystack, needle):
        width = len(needle)
        return any(haystack[i:i + width] == needle
                   for i in range(len(haystack) - width + 1))

    matches = []
    for name, target in catalog.items():
        candidate = str(name).casefold().strip()
        candidate_tokens = tuple(re.findall(r'[a-z0-9]+', candidate))
        if not candidate_tokens or candidate_tokens == wanted_tokens:
            continue  # Exact names are handled before this partial-match pass.
        request_in_name = contains_phrase(candidate_tokens, wanted_tokens)
        name_in_request = contains_phrase(wanted_tokens, candidate_tokens)
        if request_in_name or name_in_request:
            if not request_in_name:
                match_type = 2  # The catalog name is a phrase inside the request.
            elif candidate_tokens[:len(wanted_tokens)] == wanted_tokens:
                match_type = 0  # Prefer a leading phrase match.
            else:
                match_type = 1  # Then allow a phrase within a longer name.
            matches.append((match_type,
                            abs(len(wanted_tokens) - len(candidate_tokens)),
                            candidate, name, target))

    matches.sort(key=lambda item: (item[0], item[1], item[2]))
    return [(name, target) for _, _, _, name, target in matches]


app_index.on_catalogs_changed = _reset_catalog_caches


_SOUND_ALIKES = {
    'brick browser': 'brave',
    'kitchen brave': 'brave',
    'brave browser': 'brave',
    'web browser': 'brave',
    'main browser': 'brave',
    'browser': 'brave',
    'cape cod': 'capcut',
    'cap cut': 'capcut',
    'whats app': 'whatsapp',
    'whatsap': 'whatsapp',
    'wa': 'whatsapp',
    'yt': 'youtube',
    'service': 'jarvis',
    'steam library': 'steam://open/games',
    'steam game': 'steam://open/games',
    'steam games': 'steam://open/games',
    'moana': 'https://www.google.com/search?q=moana',
}


def _normalize_app_name(app_name):
    """Lowercase an app request and resolve prefixes and speech aliases."""
    clean = app_name.lower().strip()
    for prefix in ['my ', 'the ', 'a ', 'an ', 'our ', 'please ']:
        if clean.startswith(prefix):
            clean = clean[len(prefix):].strip()
    if clean.endswith(' app') or clean.endswith(' application'):
        clean = clean.rsplit(' ', 1)[0].strip()
    return _SOUND_ALIKES.get(clean, clean)


@register(
    {
        'type': 'function',
        'function': {
            'name': 'open_application',
            'description': "Use when asked to open or launch a desktop app or game. Don't use when asked to open a URL or play a song. EN: 'Open Notepad.' ID: 'Buka Notepad.'",
            'parameters': {
                'type': 'object',
                'properties': {
                    'app_name': {'type': 'string', 'description': 'Name or path of the application (e.g. "steam", "discord", "chrome", "notepad")'}
                },
                'required': ['app_name']
            }
        }
    },
)
def _open_application(app_name):
    """
    Supercharged Windows application launcher using:
    1. Direct Speech Sound-Alikes & Aliases
    2. User catalog (data/app_catalog.json inside the app folder)
    3. Machine disk index (data/full_disk_apps.json)
    4. Start Menu Shortcuts (.lnk)
    5. Windows Registry (App Paths)
    6. Built-in System Executables & Protocols (data/system_apps.json once the
       scanner or first run has materialized it)
    """
    clean = _normalize_app_name(app_name)

    # Do this before any launcher path.  It protects every catalog, shortcut,
    # registry, protocol, and executable route, not only Brave.
    if _bring_app_to_front(clean):
        return f"{clean.title()} is already open and has been brought to the foreground, Master."
    if not _claim_app_launch(clean):
        return f"Skipped a duplicate launch of {clean.title()} for this command, Master."

    # Special Direct Handlers
    if 'whatsapp' in clean or clean == 'wa':
        try:
            os.startfile('whatsapp:')
            return "WhatsApp opened for you, Master."
        except Exception:
            pass

    if 'youtube' in clean or clean == 'yt':
        if 'play ' in app_name.lower():
            query = app_name.lower().replace('in youtube', '').replace('on youtube', '')
            query = query.replace('youtube', '').replace('play', '').strip()
            if not query:
                return "Please tell me what you'd like to search for on YouTube, Master."
            opened = webbrowser.open(
                f'https://www.youtube.com/results?search_query={urllib.parse.quote(query)}'
            )
            if opened:
                return f"YouTube search opened for '{query}', Master. Select a result to play it."
            return "I couldn't open the YouTube search in your browser, Master."
        else:
            opened = webbrowser.open('https://www.youtube.com')
            return ("YouTube opened in your browser, Master." if opened
                    else "I couldn't open YouTube in your browser, Master.")

    if 'spotify' in clean and 'play' in app_name.lower():
        query = (app_name.lower().replace('on spotify', '').replace('in spotify', '')
                 .replace('spotify', '').replace('play', '').strip())
        try:
            target = f"spotify:search:{urllib.parse.quote(query)}" if query else 'spotify:'
            os.startfile(target)
            return f"Spotify search opened for '{query}', Master." if query else "Spotify opened, Master."
        except Exception:
            pass

    if clean.startswith('http://') or clean.startswith('https://'):
        webbrowser.open(clean)
        return f"Opened {app_name} in your browser, Master."

    # Tier 1: Query the user's data/app_catalog.json
    cat, disk = _get_app_catalogs()
    if clean in cat:
        target = cat[clean]
        if os.path.exists(target):
            try:
                os.startfile(target)
                threading.Thread(target=lambda: (time.sleep(1.0), _bring_app_to_front(clean)), daemon=True).start()
                return f"Successfully opened {clean.capitalize()} for you, Master."
            except Exception:
                pass

    for k, v in _catalog_candidates(clean, cat):
        if os.path.exists(v):
            try:
                os.startfile(v)
                threading.Thread(target=lambda: (time.sleep(1.0), _bring_app_to_front(clean)), daemon=True).start()
                return f"Successfully opened {k.title()} for you, Master."
            except Exception:
                pass

    # Tier 2: Query data/full_disk_apps.json
    if clean in disk and os.path.exists(disk[clean]):
        try:
            os.startfile(disk[clean])
            threading.Thread(target=lambda: (time.sleep(1.0), _bring_app_to_front(clean)), daemon=True).start()
            return f"Successfully launched {clean} from disk repository, Master."
        except Exception:
            pass

    for k, v in disk.items():
        if (clean == k or clean in k) and os.path.exists(v):
            try:
                os.startfile(v)
                threading.Thread(target=lambda: (time.sleep(1.0), _bring_app_to_front(clean)), daemon=True).start()
                return f"Successfully launched {k} from disk repository, Master."
            except Exception:
                pass

    # Tier 3: Start Menu Shortcuts (.lnk)
    start_dirs = [
        os.path.expandvars(r'%ProgramData%\Microsoft\Windows\Start Menu\Programs'),
        os.path.expandvars(r'%APPDATA%\Microsoft\Windows\Start Menu\Programs')
    ]
    for s_dir in start_dirs:
        if os.path.exists(s_dir):
            for root, _, files in os.walk(s_dir):
                for f in files:
                    if f.lower().endswith('.lnk') and clean in f.lower():
                        lnk_path = os.path.join(root, f)
                        try:
                            os.startfile(lnk_path)
                            threading.Thread(target=lambda: (time.sleep(1.0), _bring_app_to_front(clean)), daemon=True).start()
                            return f"Successfully opened {app_name} via Start Menu, Master."
                        except Exception:
                            pass

    # Tier 4: Windows Registry (App Paths)
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        key_path = r'Software\Microsoft\Windows\CurrentVersion\App Paths'
        try:
            with winreg.OpenKey(hive, key_path) as k:
                num = winreg.QueryInfoKey(k)[0]
                for i in range(num):
                    sub = winreg.EnumKey(k, i)
                    sub_low = sub.lower()
                    if clean in sub_low or sub_low.startswith(clean):
                        with winreg.OpenKey(k, sub) as sk:
                            # QueryValue returns the value STRING itself
                            # (unpacking it into two variables iterates the
                            # path and always raised, silently disabling
                            # this tier).
                            val = winreg.QueryValue(sk, '')
                            if val and os.path.exists(val):
                                os.startfile(val)
                                threading.Thread(target=lambda: (time.sleep(1.0), _bring_app_to_front(clean)), daemon=True).start()
                                return f"Successfully opened {app_name} via Registry, Master."
        except Exception:
            pass

    # Tier 5: Direct Windows Protocols & Built-in System Executables.
    # Editable in data/system_apps.json (materialized by the app scanner;
    # the shipped defaults below are the fallback when that file is absent).
    # Values may contain environment variables; they are expanded before use.
    system_map = app_index.get_system_map()
    if clean in system_map:
        target = os.path.expandvars(system_map[clean])
        try:
            os.startfile(target)
            threading.Thread(target=lambda: (time.sleep(1.0), _bring_app_to_front(clean)), daemon=True).start()
            return f"Successfully opened {app_name}, Master."
        except Exception:
            pass

    # Tier 6: Shell Execution Fallback. On a confirmed foreground window the
    # resolved exe path is auto-learned into app_catalog.json, so the next
    # "open <name>" resolves through Tier 1 directly.
    try:
        os.startfile(clean)
        threading.Thread(target=_confirm_launch_and_learn, args=(clean,), daemon=True).start()
        return f"Successfully opened {app_name}, Master."
    except Exception:
        pass

    return f"Unable to locate application matching '{app_name}', Master. You may specify the exact executable path if required."


def _exe_from_target(target):
    """Best-effort executable basename for a catalog or shortcut value."""
    if not target:
        return ''
    path = os.path.expandvars(str(target).strip().strip('"'))
    if path.lower().endswith('.lnk'):
        try:
            import win32com.client
            resolved = win32com.client.Dispatch('WScript.Shell').CreateShortCut(path).TargetPath
        except Exception:
            return ''
        path = os.path.expandvars(str(resolved).strip().strip('"'))
    name = os.path.basename(path).lower()
    return name if name.endswith('.exe') else ''


def _app_paths_exe(clean):
    """Look up an exe name in the Windows App Paths registry keys."""
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, r'Software\Microsoft\Windows\CurrentVersion\App Paths') as k:
                for i in range(winreg.QueryInfoKey(k)[0]):
                    sub_low = winreg.EnumKey(k, i).lower()
                    if clean in sub_low or sub_low.startswith(clean):
                        with winreg.OpenKey(k, sub_low) as sk:
                            exe = _exe_from_target(winreg.QueryValue(sk, ''))
                        if exe:
                            return exe
        except Exception:
            pass
    return ''


def resolve_app_exe(app_name):
    """Map an app name to its executable basename without launching it."""
    clean = _normalize_app_name(app_name)
    if clean.endswith('.exe'):
        return os.path.basename(clean)
    cat, disk = _get_app_catalogs()
    if clean in cat:
        exe = _exe_from_target(cat[clean])
        if exe:
            return exe
    # The curated system map outranks partial disk matches: for example the
    # disk index contains chrome_proxy.exe but browser windows belong to
    # chrome.exe, so a fuzzy hit there would never match a window.
    exe = _exe_from_target(app_index.get_system_map().get(clean, ''))
    if exe:
        return exe
    for _, target in _catalog_candidates(clean, cat):
        exe = _exe_from_target(target)
        if exe:
            return exe
    if clean in disk:
        exe = _exe_from_target(disk[clean])
        if exe:
            return exe
    for key in sorted(disk):
        if clean in key:
            exe = _exe_from_target(disk[key])
            if exe:
                return exe
    return _app_paths_exe(clean)



@register(
    {
        'type': 'function',
        'function': {
            'name': 'play_youtube',
            'description': "Use when asked to play a song or video on YouTube. Don't use when asked to open YouTube itself or a web page. EN: 'Play lo-fi jazz.' ID: 'Putar lagu jazz.'",
            'parameters': {
                'type': 'object',
                'properties': {
                    'query': {'type': 'string', 'description': 'Video, song, or topic to search for on YouTube'}
                },
                'required': ['query']
            }
        }
    },
)
def _play_youtube(query):
    query = str(query or '').strip()
    if not query:
        return 'Please provide something to search for on YouTube, Master.'

    url = 'https://www.youtube.com/results?' + urllib.parse.urlencode({'search_query': query})
    try:
        if webbrowser.open(url):
            return f"YouTube search opened for '{query}', Master. Select a result to play it."
        return "I couldn't open the YouTube search in your browser, Master."
    except Exception as exc:
        return f"Error opening YouTube: {exc}"


def _configured_target(section, requested_name):
    """Resolve a user-owned name from the local configuration file."""
    try:
        from jarvis.config import load_config
        entries = load_config().get(section, {})
        wanted = requested_name.lower().strip()
        if wanted in entries:
            return entries[wanted]
        for name, value in entries.items():
            if wanted == name.lower().strip():
                return value
    except Exception:
        pass
    return None


@register(
    {
        'type': 'function',
        'function': {
            'name': 'open_whatsapp_contact',
            'description': "Use when asked to open a saved WhatsApp contact chat. Don't use when the contact is not saved or for other messaging apps. EN: 'Message Sarah on WhatsApp.' ID: 'Buka chat Sarah.'",
            'parameters': {
                'type': 'object',
                'properties': {'contact_name': {'type': 'string', 'description': 'Saved WhatsApp contact name'}},
                'required': ['contact_name']
            }
        }
    },
)
def _open_whatsapp_contact(contact_name):
    target = _configured_target('whatsapp_contacts', contact_name)
    if not target:
        return (f"No WhatsApp contact named '{contact_name}' is configured. Add its phone number "
                "in the whatsapp_contacts section of data/config.json (inside the app folder).")
    phone = ''.join(char for char in str(target) if char.isdigit())
    if not phone:
        return f"The saved WhatsApp number for '{contact_name}' is invalid."
    if not webbrowser.open(f'https://wa.me/{phone}'):
        return f"FAILED: Could not open browser for WhatsApp contact '{contact_name}'."
    return f"Browser launch requested for WhatsApp chat '{contact_name}' (link opened; message delivery is not verified)."


@register(
    {
        'type': 'function',
        'function': {
            'name': 'open_discord_channel',
            'description': "Use when asked to open a saved Discord channel or invite. Don't use when the channel is not configured or for other apps. EN: 'Open Discord gaming.' ID: 'Buka kanal Discord gaming.'",
            'parameters': {
                'type': 'object',
                'properties': {'channel_name': {'type': 'string', 'description': 'Saved Discord channel or invite name'}},
                'required': ['channel_name']
            }
        }
    },
)
def _open_discord_channel(channel_name):
    target = _configured_target('discord_channels', channel_name)
    if not target:
        return (f"No Discord channel named '{channel_name}' is configured. Add its full Discord channel "
                "URL or server-invite URL in the discord_channels section of data/config.json.")
    url = str(target).strip()
    if not url.startswith(('https://', 'http://', 'discord://')):
        return f"The saved Discord location for '{channel_name}' must be a full URL."
    if not webbrowser.open(url):
        return f"FAILED: Could not open Discord location '{channel_name}'."
    return f"Launch requested for Discord location '{channel_name}' (link opened; channel load is not verified)."


_PROTECTED_APP_STEMS = frozenset({
    'system', 'idle', 'registry', 'smss', 'csrss', 'wininit', 'services',
    'lsass', 'svchost', 'winlogon', 'dwm', 'fontdrvhost', 'sihost',
    'taskhostw', 'explorer',
})


@register(
    {
        'type': 'function',
        'function': {
            'name': 'close_application',
            'description': "Use when asked to close or terminate a running app. Don't use when asked how to close an app or to close a browser tab. EN: 'Close Chrome.' ID: 'Tutup Chrome.'",
            'parameters': {
                'type': 'object',
                'properties': {
                    'app_name': {'type': 'string', 'description': 'Name of the application or executable to close (e.g. "steam", "chrome")'}
                },
                'required': ['app_name']
            }
        }
    },
)
def _close_application(app_name):
    """Closes running application instances matching exact executable stem."""
    clean = str(app_name or '').lower().strip()
    if clean.endswith('.exe'):
        clean = clean[:-4]
    if not clean:
        return 'Error: Please specify an application name to close, Master.'
    if clean in _PROTECTED_APP_STEMS:
        return f'Error: "{app_name}" is a protected Windows system process and cannot be closed, Master.'

    terminated_procs = []
    closed_names = set()
    denied_count = 0

    for p in psutil.process_iter(['pid', 'name']):
        try:
            raw_name = p.info.get('name') or ''
            p_stem = raw_name.lower()[:-4] if raw_name.lower().endswith('.exe') else raw_name.lower()
            if p_stem == clean:
                p.terminate()
                terminated_procs.append(p)
                closed_names.add(raw_name)
        except psutil.AccessDenied:
            denied_count += 1
        except psutil.NoSuchProcess:
            pass

    if terminated_procs:
        gone, alive = psutil.wait_procs(terminated_procs, timeout=2.0)
        names_str = ', '.join(sorted(closed_names))
        if alive and not gone:
            return f'FAILED: {len(alive)} process instance(s) for {names_str} did not exit within 2.0s.'
        if alive and gone:
            return f'PARTIAL: Terminated {len(gone)} instance(s) for {names_str}, but {len(alive)} instance(s) remained alive.'
        return f'SUCCESS: Terminated {len(gone)} process instance(s) for {names_str}.'
    if denied_count:
        return f'Error: Access denied when attempting to close "{app_name}", Master.'
    return f'No running processes matching "{app_name}" were found, Master.'


@register(
    {
        'type': 'function',
        'function': {
            'name': 'update_app_catalog',
            'description': "Use when asked to rescan installed apps so names resolve. Don't use when asked to launch an app or scan user files. EN: 'Scan my installed apps.' ID: 'Pindai aplikasi terpasang.'",
            'parameters': {
                'type': 'object',
                'properties': {
                    'deep': {'type': 'boolean', 'description': 'Also walk Program Files recursively (bounded to ~90 s)', 'default': False}
                },
                'required': []
            }
        }
    },
)
def _update_app_catalog(deep=False):
    """Synchronous fast scan (seconds); deep is bounded. Runs in the caller thread."""
    try:
        return app_index.run_scan(deep=bool(deep))
    except Exception as e:
        return f'App catalog scan failed: {e}'
