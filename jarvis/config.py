import os
import sys
import json
import tempfile


def _app_dir():
    """Directory of the running program itself.

    Frozen (PyInstaller): the folder holding Jarvis.exe. From source: the
    repo folder holding main.py. Every file the program owns - settings,
    memory database, logs, app catalogs - lives under this directory in
    data/, so the app folder is fully self-contained and portable.
    """
    if getattr(sys, 'frozen', False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


APP_DIR = _app_dir()
DATA_DIR = os.path.join(APP_DIR, 'data')
CONFIG_DIR = DATA_DIR  # legacy import name; everything lives in app_dir/data
CONFIG_FILE = os.path.join(DATA_DIR, 'config.json')

DEFAULT_APPEARANCE = {
    'mode': 'transparent',      # 'solid' | 'frosted' | 'transparent'
    'opacity': 50,              # 50..100 (%)
    'blur': 26,                 # 0..30 (px)
    'ambient_glow': True,
    'glass_border': True,
    'gradient_intensity': 100,  # 0..100 (%)
    'motion': 'full',           # 'full' | 'reduced' | 'minimal'
    'dashboard_avatar_size': 140,     # 70..140 (%)
    'floating_companion_size': 140,   # 70..140 (%)
}


def normalize_appearance(raw):
    """Clamp and sanitize appearance settings against DEFAULT_APPEARANCE."""
    base = DEFAULT_APPEARANCE.copy()
    if not isinstance(raw, dict):
        return base
    mode = str(raw.get('mode', base['mode'])).strip().lower()
    if mode in ('solid', 'frosted', 'transparent'):
        base['mode'] = mode
    try:
        base['opacity'] = max(50, min(100, int(round(float(raw.get('opacity', base['opacity']))))))
    except (TypeError, ValueError):
        pass
    try:
        base['blur'] = max(0, min(30, int(round(float(raw.get('blur', base['blur']))))))
    except (TypeError, ValueError):
        pass
    if 'ambient_glow' in raw:
        base['ambient_glow'] = bool(raw['ambient_glow'])
    if 'glass_border' in raw:
        base['glass_border'] = bool(raw['glass_border'])
    try:
        base['gradient_intensity'] = max(
            0, min(100, int(round(float(raw.get('gradient_intensity', base['gradient_intensity'])))))
        )
    except (TypeError, ValueError):
        pass
    motion = str(raw.get('motion', base['motion'])).strip().lower()
    if motion in ('full', 'reduced', 'minimal'):
        base['motion'] = motion
    for key in ('dashboard_avatar_size', 'floating_companion_size'):
        try:
            base[key] = max(70, min(140, int(round(float(raw.get(key, base[key]))))))
        except (TypeError, ValueError):
            pass
    return base


DEFAULT_CONFIG = {
    'provider': '',
    # M2.1: empty provider = explicit setup state. Nothing is preselected;
    # the API key lives in Windows Credential Manager, never in this file.
    'api_key': '',
    'base_url': '',
    'model': '',
    # Optional user override for model-level tool-calling capability
    # (True/False). None = consult the provider's documented capability
    # source; UNKNOWN capability behaves as enabled, with a clear
    # failure report when the provider rejects tool calls.
    'tools_supported': None,
    'wake_words': ['jarvis', 'hey jarvis', 'hi jarvis'],
    'agent_name': 'JARVIS',
    'voice_enabled': True,
    'voice_rate': -2,
    'voice_volume': 100,
    'mic_muted': False,
    # None means "auto-detect the system default input device". Set an index
    # in config.json only if auto-detection picks the wrong microphone.
    'mic_device_index': None,
    # Google Web Speech languages, tried in order with the best confidence
    # winning. Trim to just one code (e.g. ["en-US"]) for lower latency.
    'stt_languages': ['id-ID', 'en-US'],
    # Reply language for typed and voice input. 'auto' follows the language
    # of the user's message; 'id' or 'en' force Indonesian or English.
    'language': 'auto',
    # Speech engine: 'edge' (natural neural voices, needs internet) or
    # 'pyttsx3' (offline Windows voice). Neural voices are per language.
    'tts_engine': 'edge',
    'tts_voice_id': 'id-ID-GadisNeural',
    'tts_voice_en': 'en-US-JennyNeural',
    # Output budget per model call. On providers that bill reasoning tokens
    # inside the completion, thinking spends from this same budget.
    'max_output_tokens': 8192,
    # Vendor-specific request body merged into every model call. Use it for
    # thinking switches, e.g. {"chat_template_kwargs": {"enable_thinking": true}}.
    'extra_body': {},
    'max_history': 50,
    # Maximum autonomous steps (LLM rounds) per request before the
    # controller stops and reports. Raise in config.json for longer tasks.
    'agent_max_iterations': 10,
    # Off by default. When True and the model answers without a tool call,
    # AgentController makes one small structured routing call; if it names a
    # tool, that same turn is rerun with the tool forced. Never loops.
    'tool_router_fallback': False,
    # Add entries here (or in data/config.json inside the app folder) to
    # enable voice commands such as "open WhatsApp Sarah" and
    # "open Discord gaming".
    'whatsapp_contacts': {},
    'discord_channels': {},
    'approved_workspaces': [],
    # Tier-2 approval policy for privileged or destructive tools:
    # 'ask' shows the approval dialog, 'allow' runs without asking,
    # 'deny' blocks every Tier-2 tool.
    'approval_mode': 'ask',
    'browser_allowed_dev_hosts': [],
    'appearance': DEFAULT_APPEARANCE.copy(),
}

DATA_README_TEXT = '''data/ - everything J.A.R.V.I.S. owns
=====================================

This folder is the program's entire mutable state. Copy the whole app
folder anywhere; nothing is stored outside it.

config.json            Settings: provider, model, endpoint ("base_url"),
                       voice rate/volume, microphone device index (None =
                       auto-detect), WhatsApp contacts, Discord channels.
                       The API key is NOT here: it lives in the Windows
                       Credential Manager (service "J.A.R.V.I.S."), one
                       entry per provider.
jarvis_memory.db       SQLite conversation history and saved notes.
logs/jarvis.log        Rotating error log; the most useful triage file.
app_catalog.json       Optional. {"friendly name": "path or command"}.
                       Lets "open <name>" resolve instantly on this
                       machine. Editable with any text editor.
full_disk_apps.json    Optional. Deeper index produced by "scan my apps".
system_apps.json       Optional override of built-in Windows apps;
                       {"name": "exe or protocol"}.

Delete a file here and the app recreates a default for it. Your API key
lives only in the Windows Credential Manager; keep this folder private
(do not upload it).'''


def _write_data_readme():
    try:
        readme_path = os.path.join(DATA_DIR, 'README-CONFIG.txt')
        if not os.path.exists(readme_path):
            with open(readme_path, 'w', encoding='utf-8') as f:
                f.write(DATA_README_TEXT)
    except Exception:
        pass


APPROVAL_MODES = ('ask', 'allow', 'deny')


def normalize_approval_mode(value):
    """Coerce a stored Tier-2 approval policy to ask/allow/deny."""
    text = str(value or '').strip().lower()
    return text if text in APPROVAL_MODES else 'ask'


def load_config():
    os.makedirs(CONFIG_DIR, exist_ok=True)
    _write_data_readme()
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                user_config = json.load(f)
            merged = {**DEFAULT_CONFIG, **user_config}
            merged['appearance'] = normalize_appearance(user_config.get('appearance'))
            merged['approval_mode'] = normalize_approval_mode(merged.get('approval_mode'))
            # Always ensure base_url uses 127.0.0.1 to avoid localhost DNS delays
            if 'localhost' in merged.get('base_url', ''):
                merged['base_url'] = merged['base_url'].replace('localhost', '127.0.0.1')
            merged['agent_name'] = 'JARVIS'
            return merged
        except Exception:
            pass
    save_config(DEFAULT_CONFIG)
    return DEFAULT_CONFIG.copy()

def save_config(config):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    # Write alongside the destination, then atomically replace it. Directly
    # opening config.json for writing truncates it first and can fail when a
    # scanner briefly holds the file, leaving settings (including voice) lost.
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode='w', encoding='utf-8', dir=CONFIG_DIR,
            prefix='.config-', suffix='.tmp', delete=False
        ) as f:
            temp_path = f.name
            json.dump(config, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path, CONFIG_FILE)
        temp_path = None
    finally:
        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError:
                pass

def update_config(key, value):
    config = load_config()
    config[key] = value
    save_config(config)
    return config
