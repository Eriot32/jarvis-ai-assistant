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
from jarvis.observability import JsonFormatter, log_event


def setup_logging():
    """Rotating file log inside data/logs; console too when run from source."""
    try:
        logs_dir = os.path.join(DATA_DIR, 'logs')
        os.makedirs(logs_dir, exist_ok=True)
        fmt = JsonFormatter()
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
        log_event(logging.getLogger(), 'app.start', version=__version__)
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
from jarvis.agent_controller import AgentController
from jarvis.llm.manager import is_configured


def run_cli_mode():
    """Continuous terminal interactive console without freeze bug."""
    import json
    import threading
    from jarvis.tools.registry import get_policy_engine
    from jarvis.tools.system import cancel_all_reminders

    config = load_config()
    if not is_configured(config):
        print("\n[JARVIS is not configured yet]")
        print("Run the GUI once and fill in the Settings dialog: pick a provider,")
        print("enter your model ID and API key. The key is stored in the Windows")
        print("Credential Manager; config.json keeps provider/model/endpoint only.")
        return

    policy_engine = get_policy_engine()

    def _cli_approval_prompt(req):
        def _ask():
            print("\n" + "=" * 60)
            print(f"[SECURITY APPROVAL REQUIRED — TIER 2 ({req.tier})]")
            print(f"Tool:      {req.tool_name}")
            print(f"Impact:    {req.impact}")
            print(f"Arguments: {json.dumps(req.arguments, ensure_ascii=False)}")
            print(f"Timeout:   {int(req.timeout_seconds)}s (defaults to Deny)")
            try:
                ans = input("Approve execution? [y/N]: ").strip().lower()
            except Exception:
                ans = "n"
            policy_engine.approval_manager.resolve(req.request_id, ans in ("y", "yes"))

        threading.Thread(target=_ask, daemon=True).start()

    policy_engine.approval_manager.set_prompt_callback(_cli_approval_prompt)

    agent = JarvisAgent(
        provider=config.get('provider'),
        base_url=config.get('base_url'),
        model=config.get('model'),
        tool_router_fallback=config.get('tool_router_fallback', False),
    )
    
    print("\n=======================================================")
    print("      J.A.R.V.I.S.  |  Autonomous Desktop Console     ")
    print("=======================================================")
    print("  Type your commands naturally. Type 'exit' to quit.\n")
    
    try:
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
                
                response = AgentController(agent).run(user_input)
                print(f"\n[Jarvis] {response}")
            except KeyboardInterrupt:
                print("\n[Jarvis] Terminated by user.")
                break
            except Exception as e:
                print(f"\n[Jarvis Error] {e}")
    finally:
        policy_engine.approval_manager.cancel_all('application_shutdown')
        policy_engine.approval_manager.set_prompt_callback(None)
        cancel_all_reminders()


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


def _migrate_legacy_credentials():
    """Move a legacy plaintext API key into Windows Credential Manager (M2.1).

    Runs once per launch, before any mode builds an agent. The plaintext key
    is deleted only after the secure copy read back identical; any failure
    keeps the key in place. Custom (non-official) endpoints are never
    auto-inferred — they need user confirmation in Settings.
    """
    try:
        from jarvis.llm.credentials import migrate_plaintext_key
        result = migrate_plaintext_key()
        if result.status != 'none' and result.reason:
            logging.getLogger('jarvis.credentials').info(
                'Credential migration (%s): %s', result.status, result.reason)
    except Exception:
        logging.getLogger('jarvis.credentials').exception(
            'Credential migration failed; plaintext key kept')


def main():
    setup_logging()
    parser = argparse.ArgumentParser(description="J.A.R.V.I.S. Desktop Assistant")
    parser.add_argument("--cli", action="store_true", help="Run in command line interface mode")
    parser.add_argument("--no-voice", action="store_true", help="Launch UI without microphone voice loop")
    args = parser.parse_args()

    _migrate_legacy_credentials()

    if args.cli:
        run_cli_mode()
    else:
        _ensure_single_instance()
        from jarvis.ui.webview_app import run_webview_app
        run_webview_app(start_voice=not args.no_voice)


if __name__ == "__main__":
    main()
