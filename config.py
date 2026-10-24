import os
import json
import tempfile

CONFIG_DIR = os.path.join(os.path.expanduser('~'), '.yae')
CONFIG_FILE = os.path.join(CONFIG_DIR, 'config.json')

DEFAULT_CONFIG = {
    'api_key': 'sk-2105e07474cef465-36f39a-d1c35d7b',
    'base_url': 'http://127.0.0.1:20128/v1',
    'model': 'openrouter/openai/gpt-4o-mini',
    'fallback_model': 'openrouter/meta-llama/llama-3.1-8b-instruct',
    'wake_words': ['jarvis', 'hey jarvis', 'hi jarvis', 'ya-e', 'yae', 'ya e'],
    'agent_name': 'JARVIS',
    'voice_rate': -2,
    'voice_volume': 1.0,
    'mic_muted': False,
    'mic_device_index': 2,  # Realtek Microphone Array
    'max_history': 50,
    # Add entries here (or ~/.yae/config.json) to enable voice commands such as
    # "open WhatsApp Sarah" and "open Discord gaming".
    'whatsapp_contacts': {},
    'discord_channels': {},
}

def load_config():
    os.makedirs(CONFIG_DIR, exist_ok=True)
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                user_config = json.load(f)
            merged = {**DEFAULT_CONFIG, **user_config}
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
