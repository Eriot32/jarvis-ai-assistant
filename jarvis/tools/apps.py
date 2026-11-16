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
from jarvis.tools.registry import register, SAFE, CONFIRM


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


@register(
    {
        'type': 'function',
        'function': {
            'name': 'open_application',
            'description': 'Open or launch any Windows application or game (e.g. steam, spotify, discord, chrome, edge, code, notepad, calc, etc.)',
            'parameters': {
                'type': 'object',
                'properties': {
                    'app_name': {'type': 'string', 'description': 'Name or path of the application (e.g. "steam", "discord", "chrome", "notepad")'}
                },
                'required': ['app_name']
            }
        }
    },
    risk=SAFE,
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
    clean = app_name.lower().strip()
    for prefix in ['my ', 'the ', 'a ', 'an ', 'our ', 'please ']:
        if clean.startswith(prefix):
            clean = clean[len(prefix):].strip()
    if clean.endswith(' app') or clean.endswith(' application'):
        clean = clean.rsplit(' ', 1)[0].strip()

    sound_alikes = {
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
    if clean in sound_alikes:
        clean = sound_alikes[clean]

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



@register(
    {
        'type': 'function',
        'function': {
            'name': 'play_youtube',
            'description': 'Search YouTube for a video or song and open the results in the default browser. The user selects a result to start playback.',
            'parameters': {
                'type': 'object',
                'properties': {
                    'query': {'type': 'string', 'description': 'Video, song, or topic to search for on YouTube'}
                },
                'required': ['query']
            }
        }
    },
    risk=SAFE,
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
            'description': 'Open a saved WhatsApp contact chat by its configured name. Use when the user asks to call or message a named WhatsApp contact; opening the chat lets the user choose the call button.',
            'parameters': {
                'type': 'object',
                'properties': {'contact_name': {'type': 'string', 'description': 'Saved WhatsApp contact name'}},
                'required': ['contact_name']
            }
        }
    },
    risk=SAFE,
)
def _open_whatsapp_contact(contact_name):
    target = _configured_target('whatsapp_contacts', contact_name)
    if not target:
        return (f"No WhatsApp contact named '{contact_name}' is configured. Add its phone number "
                "in the whatsapp_contacts section of data/config.json (inside the app folder).")
    phone = ''.join(char for char in str(target) if char.isdigit())
    if not phone:
        return f"The saved WhatsApp number for '{contact_name}' is invalid."
    webbrowser.open(f'https://wa.me/{phone}')
    return f"Opened the WhatsApp chat for {contact_name}. Choose the voice or video call button to place the call."


@register(
    {
        'type': 'function',
        'function': {
            'name': 'open_discord_channel',
            'description': 'Open a saved Discord channel or server invite by its configured name.',
            'parameters': {
                'type': 'object',
                'properties': {'channel_name': {'type': 'string', 'description': 'Saved Discord channel or invite name'}},
                'required': ['channel_name']
            }
        }
    },
    risk=SAFE,
)
def _open_discord_channel(channel_name):
    target = _configured_target('discord_channels', channel_name)
    if not target:
        return (f"No Discord channel named '{channel_name}' is configured. Add its full Discord channel "
                "URL or server-invite URL in the discord_channels section of data/config.json.")
    url = str(target).strip()
    if not url.startswith(('https://', 'http://', 'discord://')):
        return f"The saved Discord location for '{channel_name}' must be a full URL."
    webbrowser.open(url)
    return f"Opened Discord location '{channel_name}', Master."


@register(
    {
        'type': 'function',
        'function': {
            'name': 'close_application',
            'description': 'Close or terminate a running application or process by name (e.g. steam, chrome, notepad, spotify, discord)',
            'parameters': {
                'type': 'object',
                'properties': {
                    'app_name': {'type': 'string', 'description': 'Name of the application or executable to close (e.g. "steam", "chrome")'}
                },
                'required': ['app_name']
            }
        }
    },
    risk=CONFIRM,
)
def _close_application(app_name):
    """Closes any running application matching app_name."""
    clean = app_name.lower().strip()
    if clean.endswith('.exe'):
        clean = clean[:-4]

    closed_pids = []
    closed_names = set()

    for p in psutil.process_iter(['pid', 'name']):
        try:
            p_name = p.info['name'].lower()
            if clean in p_name:
                p.terminate()
                closed_pids.append(p.info['pid'])
                closed_names.add(p.info['name'])
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass

    if closed_pids:
        names_str = ', '.join(closed_names)
        return f'Terminated {len(closed_pids)} process instance(s) for {names_str}, Master.'
    else:
        return f'No running processes matching "{app_name}" were found, Master.'


@register(
    {
        'type': 'function',
        'function': {
            'name': 'update_app_catalog',
            'description': ('Scan the installed applications on this machine so '
                            '"open <name>" works for apps on the user\'s system. '
                            'Fast scan (~few seconds, Start Menu + registry + '
                            'program roots) by default; set deep=true for a '
                            'slower bounded disk-wide pass.'),
            'parameters': {
                'type': 'object',
                'properties': {
                    'deep': {'type': 'boolean', 'description': 'Also walk Program Files recursively (bounded to ~90 s)', 'default': False}
                },
                'required': []
            }
        }
    },
    risk=SAFE,
)
def _update_app_catalog(deep=False):
    """Synchronous fast scan (seconds); deep is bounded. Runs in the caller thread."""
    try:
        return app_index.run_scan(deep=bool(deep))
    except Exception as e:
        return f'App catalog scan failed: {e}'
