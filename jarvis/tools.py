"""
J.A.R.V.I.S. Tool & Capability Execution Engine
================================================
Comprehensive Windows automation suite providing full local machine authority.
Supports process management, application launching, file I/O, web operations,
hardware inspection, audio control, timers/reminders, and persistent memory.
"""

import subprocess
import os
import sys
import json
import webbrowser
import shutil
import platform
import psutil
import pyperclip
import datetime
import time
import winreg
import urllib.parse
import threading

import logging
logger = logging.getLogger('jarvis.tools')

from jarvis import app_index
from jarvis.config import DATA_DIR

# ============================================================
# TOOL DEFINITIONS (OpenAI Function Calling Format)
# ============================================================

TOOLS = [
    {
        'type': 'function',
        'function': {
            'name': 'run_command',
            'description': 'Execute a shell command in PowerShell and return the output. Use for any advanced system or CLI operation.',
            'parameters': {
                'type': 'object',
                'properties': {
                    'command': {'type': 'string', 'description': 'The PowerShell command to execute'}
                },
                'required': ['command']
            }
        }
    },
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
    {
        'type': 'function',
        'function': {
            'name': 'open_url',
            'description': 'Open a specific URL in the default web browser',
            'parameters': {
                'type': 'object',
                'properties': {
                    'url': {'type': 'string', 'description': 'The URL to navigate to'}
                },
                'required': ['url']
            }
        }
    },
    {
        'type': 'function',
        'function': {
            'name': 'search_web',
            'description': 'Search the web using the default browser and Google',
            'parameters': {
                'type': 'object',
                'properties': {
                    'query': {'type': 'string', 'description': 'Search terms or query'}
                },
                'required': ['query']
            }
        }
    },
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
    {
        'type': 'function',
        'function': {
            'name': 'system_info',
            'description': 'Retrieve live system metrics (CPU load, RAM consumption, disk space, battery status, OS version)',
            'parameters': {
                'type': 'object',
                'properties': {},
                'required': []
            }
        }
    },
    {
        'type': 'function',
        'function': {
            'name': 'manage_process',
            'description': 'List active processes or kill a process by PID or name',
            'parameters': {
                'type': 'object',
                'properties': {
                    'action': {'type': 'string', 'enum': ['list', 'kill'], 'description': 'Action to perform'},
                    'target': {'type': 'string', 'description': 'Process name or PID (for kill action)'}
                },
                'required': ['action']
            }
        }
    },
    {
        'type': 'function',
        'function': {
            'name': 'clipboard',
            'description': 'Inspect or copy text to the Windows system clipboard',
            'parameters': {
                'type': 'object',
                'properties': {
                    'action': {'type': 'string', 'enum': ['get', 'set'], 'description': 'Get or set clipboard'},
                    'content': {'type': 'string', 'description': 'Content to copy (for set action)'}
                },
                'required': ['action']
            }
        }
    },
    {
        'type': 'function',
        'function': {
            'name': 'set_volume',
            'description': 'Set the Windows master audio volume level (0 to 100)',
            'parameters': {
                'type': 'object',
                'properties': {
                    'level': {'type': 'integer', 'description': 'Volume level from 0 to 100'}
                },
                'required': ['level']
            }
        }
    },
    {
        'type': 'function',
        'function': {
            'name': 'set_reminder',
            'description': 'Set a timer or reminder. When time expires, Jarvis will speak aloud and display a notification alert.',
            'parameters': {
                'type': 'object',
                'properties': {
                    'message': {'type': 'string', 'description': 'Reminder message (e.g. "Meeting with team", "Take break")'},
                    'seconds': {'type': 'integer', 'description': 'Time in seconds from now (e.g. 60 for 1m, 300 for 5m, 1800 for 30m)'}
                },
                'required': ['message', 'seconds']
            }
        }
    },
    {
        'type': 'function',
        'function': {
            'name': 'get_datetime',
            'description': 'Get the current local date, day of week, and time',
            'parameters': {
                'type': 'object',
                'properties': {},
                'required': []
            }
        }
    },
    {
        'type': 'function',
        'function': {
            'name': 'shutdown_system',
            'description': 'Shutdown, restart, sleep, or lock the computer',
            'parameters': {
                'type': 'object',
                'properties': {
                    'action': {'type': 'string', 'enum': ['shutdown', 'restart', 'sleep', 'lock'], 'description': 'Action to perform'}
                },
                'required': ['action']
            }
        }
    },
    {
        'type': 'function',
        'function': {
            'name': 'take_screenshot',
            'description': 'Capture a desktop screenshot and save it to disk',
            'parameters': {
                'type': 'object',
                'properties': {
                    'path': {'type': 'string', 'description': 'Save path (default: Desktop)', 'default': ''}
                },
                'required': []
            }
        }
    },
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
    }
]

# ============================================================
# TOOL EXECUTION IMPLEMENTATIONS
# ============================================================

_memory = None

def set_memory(mem):
    global _memory
    _memory = mem


def execute_tool(name, args):
    """Executes a tool by name with arguments and returns a clean result string."""
    try:
        fn = TOOL_FUNCTIONS.get(name)
        if not fn:
            return f'Error: Unknown tool "{name}"'
        return fn(**args)
    except Exception as e:
        return f'Error executing {name}: {str(e)}'


def _run_command(command):
    # argv-list with shell disabled: cmd.exe must not interpret the
    # command string before PowerShell sees it (the old shell=True path
    # mangled $_, pipes, and %VAR% substitution for the LLM's commands).
    try:
        result = subprocess.run(
            ['powershell', '-NoProfile', '-Command', command],
            capture_output=True, text=True, timeout=45, shell=False
        )
        output = result.stdout.strip()
        error = result.stderr.strip()
        if result.returncode != 0 and error:
            return f'Execution Notice (code {result.returncode}): {error}\n{output}'
        return output if output else '(Command executed successfully with zero stdout output, Master.)'
    except subprocess.TimeoutExpired:
        return 'Execution aborted: Command timed out after 45 seconds, Master.'
    except Exception as e:
        return f'Error executing command: {str(e)}'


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


app_index.on_catalogs_changed = _reset_catalog_caches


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
            query = app_name.lower().replace('in youtube', '').replace('on youtube', '').replace('play', '').replace('youtube', '').strip()
            webbrowser.open(f'https://www.youtube.com/results?search_query={urllib.parse.quote(query)}')
            return f"Playing '{query}' on YouTube, Master."
        else:
            webbrowser.open('https://www.youtube.com')
            return "YouTube opened in your browser, Master."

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

    for k, v in cat.items():
        if (clean in k or k in clean) and os.path.exists(v):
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


def _open_url(url):
    if not url.startswith(('http://', 'https://')):
        url = 'https://' + url
    webbrowser.open(url)
    return f'Navigating to {url}, Master.'


def _search_web(query):
    import urllib.parse
    url = f'https://www.google.com/search?q={urllib.parse.quote(query)}'
    webbrowser.open(url)
    return f'Dispatched search for "{query}" in your default browser, Master.'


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


def _write_file(path, content):
    try:
        path = os.path.expanduser(path)
        os.makedirs(os.path.dirname(path) if os.path.dirname(path) else '.', exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(content)
        return f'File saved successfully: {path}, Master.'
    except Exception as e:
        return f'Error writing file: {str(e)}'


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


def _system_info():
    try:
        info = []
        info.append(f'OS: {platform.system()} {platform.release()} (Build {platform.version()})')
        info.append(f'Machine: {platform.machine()}')
        info.append(f'Processor: {platform.processor()}')

        cpu_percent = psutil.cpu_percent(interval=0.5)
        info.append(f'CPU Utilization: {cpu_percent}% ({psutil.cpu_count(logical=False)} cores, {psutil.cpu_count()} threads)')

        mem = psutil.virtual_memory()
        info.append(f'RAM Usage: {_format_size(mem.used)} / {_format_size(mem.total)} ({mem.percent}%)')

        for part in psutil.disk_partitions():
            try:
                usage = psutil.disk_usage(part.mountpoint)
                info.append(f'Drive {part.device}: {_format_size(usage.used)} / {_format_size(usage.total)} ({usage.percent}% full)')
            except:
                pass

        battery = psutil.sensors_battery()
        if battery:
            plugged = 'Plugged In (Charging)' if battery.power_plugged else 'On Battery'
            info.append(f'Battery: {battery.percent}% ({plugged})')

        return '\n'.join(info)
    except Exception as e:
        return f'Error querying system info: {str(e)}'


def _manage_process(action, target=None):
    if action == 'list':
        procs = []
        for p in psutil.process_iter(['pid', 'name', 'cpu_percent', 'memory_percent']):
            try:
                pi = p.info
                if pi['cpu_percent'] and pi['cpu_percent'] > 0:
                    procs.append(pi)
            except:
                pass
        procs.sort(key=lambda x: x.get('cpu_percent', 0), reverse=True)
        lines = [f"{'PID':<8} {'Name':<30} {'CPU%':<8} {'MEM%':<8}"]
        for p in procs[:20]:
            lines.append(f"{p['pid']:<8} {p['name']:<30} {p['cpu_percent']:<8.1f} {p.get('memory_percent', 0):<8.1f}")
        return '\n'.join(lines)
    elif action == 'kill':
        if not target:
            return 'Error: Please specify a process name or PID to terminate, Master.'
        try:
            pid = int(target)
            p = psutil.Process(pid)
            p.terminate()
            return f'Terminated process {p.name()} (PID: {pid}), Master.'
        except ValueError:
            killed = []
            for p in psutil.process_iter(['name']):
                if target.lower() in p.info['name'].lower():
                    try:
                        p.terminate()
                        killed.append(p.info['name'])
                    except:
                        pass
            return f'Terminated: {", ".join(killed)}, Master.' if killed else f'No process found matching "{target}", Master.'
    return 'Unknown action'


def _clipboard(action, content=None):
    if action == 'get':
        try:
            return pyperclip.paste() or '(Clipboard is currently empty, Master.)'
        except:
            return '(Could not read clipboard)'
    elif action == 'set':
        if content:
            pyperclip.copy(content)
            return 'Content successfully placed on clipboard, Master.'
        return 'No content provided to copy, Master.'
    return 'Unknown action'


def _set_volume(level):
    """Sets or steps Windows master audio volume level."""
    try:
        import win32api, win32con
        s_val = str(level).lower().strip()
        if 'down' in s_val or '-' in s_val:
            steps = 3
            for token in s_val.split():
                if token.replace('-', '').isdigit():
                    steps = int(token.replace('-', ''))
            for _ in range(max(1, min(30, steps))):
                win32api.keybd_event(0xAE, 0, 0, 0)
                win32api.keybd_event(0xAE, 0, win32con.KEYEVENTF_KEYUP, 0)
                time.sleep(0.04)
            return f'Audio master volume lowered by {steps} steps, Master.'
        elif 'up' in s_val or '+' in s_val:
            steps = 3
            for token in s_val.split():
                if token.replace('+', '').isdigit():
                    steps = int(token.replace('+', ''))
            for _ in range(max(1, min(30, steps))):
                win32api.keybd_event(0xAF, 0, 0, 0)
                win32api.keybd_event(0xAF, 0, win32con.KEYEVENTF_KEYUP, 0)
                time.sleep(0.04)
            return f'Audio master volume increased by {steps} steps, Master.'

        val = int(float(s_val))
        val = max(0, min(100, val))
        ps_cmd = f'''
Add-Type -TypeDefinition @"
using System.Runtime.InteropServices;
[Guid("5CDF2C82-841E-4546-9722-0CF74078229A")] [InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IAudioEndpointVolume {{
    int _0(); int _1(); int _2(); int _3();
    int SetMasterVolumeLevelScalar(float fLevel, System.Guid pguidEventContext);
}}
[Guid("D666063F-1587-4E43-81F1-B948E807363F")] [InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IMMDevice {{ int Activate(ref System.Guid id, int clsCtx, int activationParams, out IAudioEndpointVolume aev); }}
[Guid("A95664D2-9614-4F35-A746-DE8DB63617E6")] [InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IMMDeviceEnumerator {{ int GetDefaultAudioEndpoint(int dataFlow, int role, out IMMDevice endpoint); }}
[ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")] class MMDeviceEnumeratorComObject {{ }}
"@
$e = New-Object MMDeviceEnumeratorComObject
$de = [IMMDeviceEnumerator]$e
$d = $null
$de.GetDefaultAudioEndpoint(0, 1, [ref]$d)
$aid = [Guid]"5CDF2C82-841E-4546-9722-0CF74078229A"
$v = $null
$d.Activate([ref]$aid, 1, 0, [ref]$v)
$v.SetMasterVolumeLevelScalar({val/100}, [Guid]::Empty)
'''
        subprocess.run(['powershell', '-NoProfile', '-Command', ps_cmd], capture_output=True, timeout=8)
        return f'Audio master volume adjusted to {val}%, Master.'
    except Exception:
        return f'Audio volume command executed, Master.'


def _set_reminder(message, seconds):
    """Sets a background timer with vocal SAPI alert and Windows notification."""
    import threading
    def _fire():
        # 1. Vocal speech alert
        try:
            import win32com.client, pythoncom
            pythoncom.CoInitialize()
            sp = win32com.client.Dispatch('SAPI.SpVoice')
            sp.Rate = 1
            sp.Volume = 100
            for v in sp.GetVoices():
                if 'david' in v.GetDescription().lower():
                    sp.Voice = v
                    break
            sp.Speak(f'Master, your reminder has arrived: {message}', 1)
        except Exception:
            pass
        # 2. Windows visual notification
        try:
            safe_msg = message.replace('"', '`"')
            subprocess.run(
                ['powershell', '-NoProfile', '-Command',
                 f'[System.Reflection.Assembly]::LoadWithPartialName("System.Windows.Forms"); '
                 f'[System.Windows.Forms.MessageBox]::Show("{safe_msg}", "J.A.R.V.I.S. Reminder", 0, 64)'],
                timeout=180
            )
        except Exception:
            pass

    t = threading.Timer(float(seconds), _fire)
    t.daemon = True
    t.start()

    mins = seconds / 60.0
    time_str = f'{mins:.1f} minutes' if mins >= 1 else f'{seconds} seconds'
    return f'Reminder scheduled for {time_str} from now: "{message}", Master.'


def _get_datetime():
    now = datetime.datetime.now()
    return now.strftime('%A, %B %d, %Y at %I:%M:%S %p')


def _shutdown_system(action):
    commands = {
        'shutdown': 'shutdown /s /t 5',
        'restart': 'shutdown /r /t 5',
        'sleep': 'rundll32.exe powrprof.dll,SetSuspendState 0,1,0',
        'lock': 'rundll32.exe user32.dll,LockWorkStation'
    }
    cmd = commands.get(action)
    if cmd:
        subprocess.Popen(cmd, shell=True)
        return f'System will proceed to {action} in 5 seconds, Master.'
    return f'Unknown action: {action}'


def _take_screenshot(path=''):
    try:
        from PIL import ImageGrab
        if not path:
            desktop = os.path.join(os.path.expanduser('~'), 'Desktop')
            timestamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
            path = os.path.join(desktop, f'screenshot_{timestamp}.png')
        screenshot = ImageGrab.grab()
        screenshot.save(path)
        return f'Screenshot captured and archived to: {path}, Master.'
    except Exception as e:
        return f'Screenshot error: {str(e)}'


def _remember(key, value):
    if _memory:
        _memory.save_note(key, value)
        return f'Archived to permanent memory: "{key}" -> "{value}", Master.'
    return 'Persistent memory subsystem is unavailable.'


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


def _update_app_catalog(deep=False):
    """Synchronous fast scan (seconds); deep is bounded. Runs in the caller thread."""
    try:
        return app_index.run_scan(deep=bool(deep))
    except Exception as e:
        return f'App catalog scan failed: {e}'


# Tool function dispatch table
TOOL_FUNCTIONS = {
    'run_command': _run_command,
    'open_application': _open_application,
    'close_application': _close_application,
    'open_whatsapp_contact': _open_whatsapp_contact,
    'open_discord_channel': _open_discord_channel,
    'open_url': _open_url,
    'search_web': _search_web,
    'read_file': _read_file,
    'write_file': _write_file,
    'edit_file': _edit_file,
    'append_file': _append_file,
    'scan_files': _scan_files,
    'list_directory': _list_directory,
    'system_info': _system_info,
    'manage_process': _manage_process,
    'clipboard': _clipboard,
    'set_volume': _set_volume,
    'set_reminder': _set_reminder,
    'get_datetime': _get_datetime,
    'shutdown_system': _shutdown_system,
    'take_screenshot': _take_screenshot,
    'remember': _remember,
    'recall': _recall,
    'update_app_catalog': _update_app_catalog,
}

# Fail loudly at import time if the schema list and the dispatch table drift
# apart (a name typo in TOOLS used to fail only at runtime, mid-conversation).
_schema_names = {tool['function']['name'] for tool in TOOLS}
_table_names = set(TOOL_FUNCTIONS)
if _schema_names != _table_names:
    raise ImportError(
        ' TOOL table drift: schema-only='
        f'{sorted(_schema_names - _table_names)} dispatch-only='
        f'{sorted(_table_names - _schema_names)}'
    )
