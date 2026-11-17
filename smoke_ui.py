"""Headless smoke test: build the full UI deck and close it.

Run: .venv/Scripts/python.exe smoke_ui.py
Exercises real construction: load_config, agent construction,
ButlerSpeaker, MicrophoneManager, JarvisVoiceDaemon, avatar loops, and
module imports of jarvis_ui + config.DATA_DIR. Never shows errors from
the voice daemon; it must not abort the app build.
"""
import sys
sys.stdout.reconfigure(encoding='utf-8')

from jarvis.jarvis_ui import JarvisExecutiveDeck

results = []

deck = JarvisExecutiveDeck()
try:
    results.append(('construction', True, 'deck built'))
    results.append(('agent_constructed', deck.agent is not None, 'agent wired'))
    results.append(('data_dir_exists', __import__('os').path.isdir(__import__('jarvis.config', fromlist=['DATA_DIR']).DATA_DIR), 'data model live'))
    from jarvis.tools import registry as _registry
    results.append(('approver_registered', _registry._approver is not None, 'confirmation gate wired to UI'))
    results.append(('settings_button', hasattr(deck, 'btn_settings'), 'phase-3 button present'))
    results.append(('mic_autodetect', deck.mic_manager.device_index is not None, 'mic resolved'))
    results.append(('daemon_status', deck.voice_daemon._is_active, 'daemon started'))
    if deck.agent.configured is False:
        reply = deck.agent.process('open steam')
        results.append(('guarded_reply', 'not connected' in reply, 'friendly unconfigured reply'))

    deck.update()
    _n_before = len(deck.winfo_children())
    deck._open_settings_modal(initial=True)
    deck.update()
    _classes = [w.winfo_class() for w in deck.winfo_children()]
    results.append((
        'settings_modal_opened',
        len(deck.winfo_children()) > _n_before and any('toplevel' in str(c).lower() for c in _classes),
        f'classes after open: {_classes}',
    ))
    for child in list(deck.winfo_children()):
        try:
            child.destroy()
        except Exception:
            pass
    deck.update()

    _n_before = len(deck.winfo_children())
    deck._open_app_scan_modal()
    deck.update()
    _classes = [w.winfo_class() for w in deck.winfo_children()]
    results.append((
        'app_scan_modal_opened',
        len(deck.winfo_children()) > _n_before and any('toplevel' in str(c).lower() for c in _classes),
        'phase-7 scan dialog builds',
    ))
    for child in list(deck.winfo_children()):
        try:
            child.destroy()
        except Exception:
            pass
    deck.update()
except Exception as exc:
    results.append(('EXC', False, repr(exc)))
finally:
    try:
        deck.on_app_exit()
    except Exception:
        try:
            deck.destroy()
        except Exception:
            pass

fails = [r for r in results if r[1] is False]
for name, ok, note in results:
    print(('PASS' if ok else 'FAIL'), name, '-', note)
if fails or any(r[1] is False for r in results):
    sys.exit(1)
print('SMOKE UI: ALL PASS')
