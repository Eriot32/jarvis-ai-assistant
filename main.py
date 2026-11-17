"""
J.A.R.V.I.S. Main Entry Point
==============================
Supports:
1. Full Desktop UI/UX (Default):
   python main.py
2. Console-only interactive mode:
   python main.py --cli
3. Headless voice background service:
   python main.py --headless
"""

import sys
import os
import ctypes
import logging
from logging.handlers import RotatingFileHandler
import argparse

from version import __version__

from jarvis.config import load_config, DATA_DIR


def setup_logging():
    """Rotating file log inside data/logs; console too when run from source."""
    try:
        logs_dir = os.path.join(DATA_DIR, 'logs')
        os.makedirs(logs_dir, exist_ok=True)
        fmt = logging.Formatter('%(asctime)s %(levelname)s %(name)s: %(message)s')
        handler = RotatingFileHandler(
            os.path.join(logs_dir, 'jarvis.log'),
            maxBytes=1_000_000, backupCount=3, encoding='utf-8'
        )
        handler.setFormatter(fmt)
        root = logging.getLogger()
        root.setLevel(logging.INFO)
        root.addHandler(handler)
        if not getattr(sys, 'frozen', False):
            console = logging.StreamHandler(sys.stdout)
            console.setFormatter(fmt)
            root.addHandler(console)
        logging.getLogger().info('Jarvis starting, version %s', __version__)
    except Exception:
        # Logging must never prevent the app from starting.
        pass


# Hide the console window automatically when running in GUI mode so Windows
# console subsystem (which prevents 0xc0000142 DLL init errors) stays invisible.
if "--cli" not in sys.argv:
    try:
        _hwnd = ctypes.windll.kernel32.GetConsoleWindow()
        if _hwnd:
            ctypes.windll.user32.ShowWindow(_hwnd, 0)
    except Exception:
        pass

# PyInstaller's windowed build has no attached console. Keep legacy print calls
# harmless without writing conversations, credentials, or transcripts to disk.
if sys.stdout is None:
    sys.stdout = open(os.devnull, 'w', encoding='utf-8', errors='replace')
if sys.stderr is None:
    sys.stderr = open(os.devnull, 'w', encoding='utf-8', errors='replace')

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from jarvis.config import load_config
from jarvis.agent import JarvisAgent
from jarvis.tools import set_approver, describe_call


def _cli_approver(tool_name, args):
    """Terminal yes/no prompt for CONFIRM tools. Anything but 'y'/'yes' denies."""
    try:
        answer = input(f"\n[Jarvis] Allow this action?\n  {describe_call(tool_name, args)}\n  [y/N] > ")
    except (EOFError, KeyboardInterrupt):
        return False
    return answer.strip().lower() in ('y', 'yes')


def run_cli_mode():
    """Continuous terminal interactive console without freeze bug."""
    config = load_config()
    if not (config.get('api_key') and config.get('base_url')):
        print("\n[JARVIS is not configured yet]")
        print("Add your own API endpoint and key in data/config.json (create 'api_key'")
        print("and 'base_url' entries), or run the GUI once and fill in the settings dialog.")
        return
    agent = JarvisAgent(
        api_key=config['api_key'],
        base_url=config['base_url'],
        model=config.get('model', 'openrouter/openai/gpt-4o-mini')
    )
    
    set_approver(_cli_approver)
    print("\n=======================================================")
    print("      J.A.R.V.I.S.  |  Autonomous Desktop Console     ")
    print("=======================================================")
    print("  Type your commands naturally. Type 'exit' to quit.\n")
    
    while True:
        try:
            user_input = input("\nYou > ").strip()
            if not user_input:
                continue
            if user_input.lower() in ('exit', 'quit', 'bye'):
                print("[Jarvis] Powering down console. Have a pleasant day, sir.")
                break
            if user_input.lower() == 'clear':
                print(f"[Jarvis] {agent.clear_history()}")
                continue
            
            response = agent.process(user_input)
            print(f"\n[Jarvis] {response}")
        except KeyboardInterrupt:
            print("\n[Jarvis] Terminated by user.")
            break
        except Exception as e:
            print(f"\n[Jarvis Error] {e}")


def _ensure_single_instance():
    """Terminate any lingering older Jarvis.exe instance so two voice daemons never overlap."""
    try:
        import psutil
        my_pid = os.getpid()
        parent_pid = os.getppid()
        for proc in psutil.process_iter(['pid', 'name']):
            pid = proc.info.get('pid')
            name = (proc.info.get('name') or '').lower()
            if pid not in (my_pid, parent_pid) and name == 'jarvis.exe':
                try:
                    proc.kill()
                except Exception:
                    pass
    except Exception:
        pass


def main():
    setup_logging()
    parser = argparse.ArgumentParser(description="J.A.R.V.I.S. Desktop Assistant")
    parser.add_argument("--cli", action="store_true", help="Run in command line interface mode")
    parser.add_argument("--no-voice", action="store_true", help="Launch UI without microphone voice loop")
    args = parser.parse_args()

    if args.cli:
        run_cli_mode()
    else:
        _ensure_single_instance()
        from jarvis.jarvis_ui import run_executive_deck
        run_executive_deck()


if __name__ == "__main__":
    main()
