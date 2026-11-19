"""PyWebView desktop shell and JavaScript-Python bridge for J.A.R.V.I.S.

Exposes a narrow, validated bridge (`JarvisBridgeAPI`) to the local Vite
frontend (`frontend/dist/index.html` and `frontend/dist/floating.html`) while
reusing the existing Python agent, controller, voice engine, credential store,
and app catalog indexer without modification.
"""

import json
import logging
import os
import sys
import threading
import time

from jarvis import app_index
from jarvis.agent import JarvisAgent
from jarvis.agent_controller import AgentController, TaskSequence
from jarvis.audio_visualizer import AudioVisualizerTap
from jarvis.config import DATA_DIR, load_config, save_config
from jarvis.llm.credentials import CredentialStore, CredentialStoreError
from jarvis.llm.manager import PROVIDER_REGISTRY, apply_settings
from jarvis.ui.dialogs.settings_modal import PROVIDER_LABELS
from jarvis.voice import ButlerSpeaker, JarvisVoiceDaemon, MicrophoneManager

logger = logging.getLogger('jarvis.ui.webview')


def resolve_frontend_dist():
    """Return the absolute path to `frontend/dist` for both source and PyInstaller."""
    if getattr(sys, 'frozen', False):
        base = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(sys.executable)))
    else:
        base = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base, 'frontend', 'dist')


class JarvisBridgeAPI:
    """Narrow JS-exposed API surface (`window.pywebview.api`).

    Only the methods required by the frontend contract are public; internal
    helpers are prefixed with `_` so PyWebView does not expose them to JS.
    """

    def __init__(self, app):
        self._app = app

    def get_initial_state(self):
        return self._app.get_initial_state()

    def send_message(self, text, mode='Chat'):
        return self._app.send_message(text, mode)

    def stop_generation(self):
        return self._app.stop_generation()

    def push_to_talk(self):
        return self._app.push_to_talk()

    def set_mic_muted(self, muted):
        return self._app.set_mic_muted(muted)

    def test_microphone(self):
        return self._app.test_microphone()

    def set_speaker(self, name):
        return self._app.set_speaker(name)

    def test_voice(self):
        return self._app.test_voice()

    def set_mode(self, mode):
        return self._app.set_mode(mode)

    def set_placement(self, placement):
        return self._app.set_placement(placement)

    def get_service_settings(self):
        return self._app.get_service_settings()

    def save_service_settings(self, settings):
        return self._app.save_service_settings(settings)

    def test_connection(self, settings):
        return self._app.test_connection(settings)

    def scan_apps(self):
        return self._app.scan_apps()

    def activate_dashboard(self):
        return self._app.activate_dashboard()


def _apply_transparent_window_style(win) -> bool:
    """Apply native DWM per-pixel transparency so the floating companion is transparent AND clickable.

    PyWebView 6.x sets ``WebView2.DefaultBackgroundColor = Color.Transparent`` when
    ``transparent=True``, but leaves WinForms ``Form.BackColor`` as ``SystemColors.Control``
    (#F0F0F0) and enables Windows 11 DWM Mica backdrop. Using ``Form.TransparencyKey``
    punches out pixels via GDI colorkey but makes the entire WebView2 surface click-through
    (``WindowFromPoint`` misses the window). Instead, extending the DWM frame into the
    client area (``MARGINS(-1, -1, -1, -1)``) with a black WinForms backing color and
    disabling DWM backdrop/rounding/border gives true per-pixel WebView2 alpha while keeping
    clicks and drag-to-move working on the character, dock, and chat popover.
    """
    form = getattr(win, 'native', None)
    if form is None:
        return False
    try:
        import ctypes
        from System import Action
        from System.Drawing import Color
    except Exception:
        return False

    class _Margins(ctypes.Structure):
        _fields_ = [
            ('cxLeftWidth', ctypes.c_int),
            ('cxRightWidth', ctypes.c_int),
            ('cyTopHeight', ctypes.c_int),
            ('cyBottomHeight', ctypes.c_int),
        ]

    def _configure():
        form.TransparencyKey = Color.Empty
        form.BackColor = Color.Black
        try:
            form.ShowInTaskbar = False
        except Exception:
            pass
        try:
            wv = getattr(getattr(form, 'browser', None), 'webview', None)
            if wv is not None:
                wv.DefaultBackgroundColor = Color.Transparent
        except Exception:
            pass
        try:
            hwnd = form.Handle.ToInt32()
            dwmapi = ctypes.windll.dwmapi
            val_none = ctypes.c_int(1)
            # DWMWA_SYSTEMBACKDROP_TYPE (38) = DWMSBT_NONE (1)
            dwmapi.DwmSetWindowAttribute(hwnd, 38, ctypes.byref(val_none), 4)
            # DWMWA_WINDOW_CORNER_PREFERENCE (33) = DWMWCP_DONOTROUND (1)
            dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(val_none), 4)
            # DWMWA_BORDER_COLOR (34) = DWMWA_COLOR_NONE (0xFFFFFFFE)
            border_none = ctypes.c_uint(0xFFFFFFFE)
            dwmapi.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(border_none), 4)
            # Extend DWM glass sheet across entire client area for true per-pixel alpha
            margins = _Margins(-1, -1, -1, -1)
            dwmapi.DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(margins))
        except Exception:
            pass
        try:
            form.Refresh()
        except Exception:
            pass

    try:
        if getattr(form, 'InvokeRequired', False):
            form.Invoke(Action(_configure))
        else:
            _configure()
        return True
    except Exception as exc:
        logger.debug('Could not apply transparent window style: %s', exc)
        return False


class JarvisWebviewApp:
    """Owns the backend services, conversation state, and PyWebView windows."""

    def __init__(self, start_voice=True, speaker_cls=ButlerSpeaker,
                 mic_cls=MicrophoneManager, daemon_cls=JarvisVoiceDaemon,
                 agent_cls=JarvisAgent, credential_store=None):
        self.config = load_config()
        self._lock = threading.Lock()
        self._msg_seq = 0
        self._closed = False
        self._start_voice = bool(start_voice)

        self._credential_notice = ''
        if self.config.get('api_key'):
            self._credential_notice = (
                "Master, your API key is still stored in config.json. "
                "Open Settings, pick your provider, and save to move it "
                "into Windows Credential Manager."
            )

        self._store = credential_store
        self.agent = agent_cls(
            provider=self.config.get('provider'),
            api_key=self.config.get('api_key') or None,
            base_url=self.config.get('base_url'),
            model=self.config.get('model'),
            credential_store=credential_store,
        )
        self.audio_tap = AudioVisualizerTap(on_frame=self._emit_audio_frame)
        self.speaker = speaker_cls(
            rate=self.config.get('voice_rate', 1),
            volume=self.config.get('voice_volume', 100),
            on_speech_state=self._on_speech_state_change,
            output_device_index=self.config.get('speaker_device_index'),
            output_device_name=self.config.get('speaker_device_name'),
            on_pcm_buffer=self._on_tts_pcm_buffer,
        )
        self.mic_manager = mic_cls(
            device_index=self.config.get('mic_device_index'),
            stt_languages=self.config.get('stt_languages'),
        )
        self.voice_daemon = daemon_cls(
            mic_manager=self.mic_manager,
            speaker=self.speaker,
            on_wake=self._on_wake_invoked,
            on_command=self._on_voice_command,
            on_status=self._on_status_change,
            on_meter=self._on_audio_meter,
            muted=self.config.get('mic_muted', False),
            wake_words=self.config.get('wake_words'),
            on_chunk=self._on_mic_chunk,
        )

        self.agent_controller = AgentController(self.agent)
        self.task_sequence = TaskSequence()
        self._agent_cancel = None
        self._is_busy = False
        self._ptt_busy = False
        self._scan_busy = False
        self._mode = 'Chat'
        self._placement = 'center'
        self._status = 'MIC_MUTED' if self.voice_daemon.is_muted else 'IDLE_LISTENING'

        # Resolve initial speaker list and selection (matches legacy MenuBar).
        self._speakers, self._selected_speaker = self._resolve_speakers()
        self.speaker.set_output_device(self._selected_speaker)

        self._messages = [
            {
                'id': self._next_id(),
                'role': 'jarvis',
                'text': "Hi, Master. I’m here and ready whenever you are.",
            }
        ]

        # Windows and external subscribers (used by unit tests & smoke probes).
        self._main_window = None
        self._floating_window = None
        self._subscribers = []
        self.bridge = JarvisBridgeAPI(self)

    # ------------------------------------------------------------------
    # Event bus & window synchronization
    # ------------------------------------------------------------------

    def _next_id(self):
        with self._lock:
            self._msg_seq += 1
            return f'm{self._msg_seq}'

    def subscribe(self, callback):
        """Subscribe a Python listener to bridge events (returns unsubscribe fn)."""
        self._subscribers.append(callback)
        return lambda: self._subscribers.remove(callback) if callback in self._subscribers else None

    def _emit(self, event):
        if self._closed:
            return
        for sub in list(self._subscribers):
            try:
                sub(event)
            except Exception:
                pass
        payload = json.dumps(event, ensure_ascii=False)
        script = f'window.__jarvisDispatch && window.__jarvisDispatch({payload});'
        for win in (self._main_window, self._floating_window):
            if win is None:
                continue
            try:
                win.evaluate_js(script)
            except Exception:
                pass

    def _resting_status(self):
        if getattr(self.speaker, 'is_speaking', False):
            return 'SPEAKING'
        return 'MIC_MUTED' if self.voice_daemon.is_muted else 'IDLE_LISTENING'

    def _set_status(self, status):
        status_str = str(status or 'IDLE_LISTENING')
        with self._lock:
            self._status = status_str
        self._emit({'type': 'status', 'status': status_str})

    def _append_message(self, role, text, pending=False):
        msg = {'id': self._next_id(), 'role': role, 'text': text}
        if pending:
            msg['pending'] = True
        with self._lock:
            self._messages.append(msg)
        self._emit({'type': 'message', 'message': dict(msg)})
        return msg['id']

    def _resolve_speakers(self):
        try:
            out_devices = self.speaker.get_output_devices()
        except Exception:
            out_devices = []
        options = ['Windows Default'] + [
            d['name'] for d in out_devices if isinstance(d, dict) and d.get('name')
        ]
        saved = self.config.get('speaker_device_name') or 'Windows Default'
        if saved not in options:
            for opt in options:
                if saved.lower() in opt.lower() or opt.lower() in saved.lower():
                    saved = opt
                    break
            else:
                saved = 'Windows Default'
        return options, saved

    # ------------------------------------------------------------------
    # Bridge operations
    # ------------------------------------------------------------------

    def get_initial_state(self):
        self._speakers, self._selected_speaker = self._resolve_speakers()
        with self._lock:
            messages = [dict(m) for m in self._messages]
            status = self._status
            mode = self._mode
            placement = self._placement
        return {
            'status': status,
            'micMuted': bool(self.voice_daemon.is_muted),
            'speakers': list(self._speakers),
            'selectedSpeaker': self._selected_speaker,
            'mode': mode,
            'placement': placement,
            'messages': messages,
            'configured': bool(self.agent.configured),
        }

    def set_mode(self, mode):
        clean = str(mode or '').strip()
        if clean not in ('Chat', 'Agent'):
            return {'ok': False, 'message': 'Invalid operating mode.'}
        with self._lock:
            self._mode = clean
        return {'ok': True, 'message': f'{clean} mode.'}

    def send_message(self, text, mode=None):
        clean = str(text or '').strip()
        if not clean:
            return {'ok': False, 'message': 'Empty instruction.'}
        if mode in ('Chat', 'Agent'):
            with self._lock:
                self._mode = mode
        return self._dispatch_instruction(clean, is_voice_command=False)

    def _dispatch_instruction(self, text, is_voice_command=False):
        with self._lock:
            if self._is_busy:
                return {'ok': False, 'message': 'A response is already running.'}
            self._is_busy = True
            agent_mode = self._mode == 'Agent'
            seq = self.task_sequence.next()
            cancel_event = threading.Event()
            self._agent_cancel = cancel_event

        self._append_message('master', text)
        self._emit({'type': 'generating', 'active': True})
        pending_id = self._append_message('jarvis', '', pending=True)
        self._set_status('AGENT_THINKING')

        def _on_tool(tool_name, _args):
            if self.task_sequence.is_current(seq):
                self._set_status(f'EXECUTING: {tool_name}')

        def _on_status(status):
            if self.task_sequence.is_current(seq):
                self._set_status(status)

        def _worker():
            start_time = time.time()
            try:
                if agent_mode:
                    response = self.agent_controller.run(
                        text,
                        on_status=_on_status,
                        on_tool_callback=_on_tool,
                        cancel_event=cancel_event,
                        max_iterations=int(self.config.get('agent_max_iterations', 20)),
                        is_voice_command=is_voice_command,
                    )
                    spoken_response = response
                else:
                    response = self.agent.process(
                        text,
                        on_tool_callback=_on_tool,
                        is_voice_command=is_voice_command,
                        on_status=_on_status,
                    )
                    spoken_response = self.agent.last_spoken_response or response
            except Exception as exc:
                logger.warning('Command processing error: %s', exc)
                response = f'I ran into an unexpected issue, Master: {exc}'
                spoken_response = 'I ran into an unexpected issue, Master.'
            duration = time.time() - start_time
            self._render_resolution(seq, pending_id, response, duration, spoken_response)

        threading.Thread(target=_worker, daemon=True).start()
        return {'ok': True, 'message': 'Sent.'}

    def _render_resolution(self, seq, pending_id, response, duration, spoken_response=None):
        if not self.task_sequence.is_current(seq):
            return
        formatted = f'{response}  ({duration:.1f}s)'
        with self._lock:
            for msg in self._messages:
                if msg['id'] == pending_id:
                    msg['text'] = formatted
                    msg.pop('pending', None)
                    break
            self._is_busy = False
            self._agent_cancel = None

        self._emit({'type': 'message_delta', 'id': pending_id, 'text': formatted})
        self._emit({'type': 'message_done', 'id': pending_id})
        self._emit({'type': 'generating', 'active': False})
        self._set_status(self._resting_status())
        try:
            self.speaker.speak_async(spoken_response or response)
        except Exception:
            pass

    def stop_generation(self):
        with self._lock:
            if not self._is_busy:
                return {'ok': False, 'message': 'Nothing to stop.'}
            cancel = self._agent_cancel
            self.task_sequence.next()
            self._is_busy = False
            self._agent_cancel = None
            pending_ids = [m['id'] for m in self._messages if m.get('pending')]
            self._messages = [m for m in self._messages if not m.get('pending') or m.get('text')]
            for m in self._messages:
                m.pop('pending', None)

        if cancel is not None:
            cancel.set()
        self._set_status('AGENT_STOPPING')
        for pid in pending_ids:
            self._emit({'type': 'message_done', 'id': pid})
        self._append_message('jarvis', 'Task stopped, Master.')
        self._emit({'type': 'generating', 'active': False})
        self._set_status(self._resting_status())
        return {'ok': True, 'message': 'Task stopped, Master.'}

    # ------------------------------------------------------------------
    # Voice, microphone & speaker controls
    # ------------------------------------------------------------------

    def push_to_talk(self):
        with self._lock:
            if self._is_busy or self._ptt_busy:
                return {'ok': False, 'message': 'Already busy, Master.'}
            self._ptt_busy = True

        self._set_status('LISTENING_COMMAND')
        try:
            self.speaker.speak_async('Listening, Master.')
        except Exception:
            pass

        try:
            audio = self.mic_manager.capture_utterance(
                max_seconds=8.0,
                silence_timeout=1.4,
                meter_callback=self._on_audio_meter,
                chunk_callback=self._on_mic_chunk,
            )
            transcript = self.mic_manager.transcribe(audio)
        finally:
            with self._lock:
                self._ptt_busy = False

        if transcript and transcript.strip():
            self._dispatch_instruction(transcript.strip(), is_voice_command=True)
            return {'ok': True, 'message': f'Heard: "{transcript.strip()}"'}

        try:
            self.speaker.speak_async('I failed to catch that, Master.')
        except Exception:
            pass
        self._set_status(self._resting_status())
        return {'ok': False, 'message': 'No speech detected, Master.'}

    def set_mic_muted(self, muted):
        want = bool(muted)
        self.voice_daemon.set_muted(want)
        actual = bool(self.voice_daemon.is_muted)
        self.config['mic_muted'] = actual
        save_config(self.config)
        self._emit({'type': 'mic_muted', 'muted': actual})
        if not self._is_busy:
            self._set_status(self._resting_status())
        return {
            'ok': True,
            'muted': actual,
            'message': 'Microphone muted.' if actual else 'Microphone live.',
        }

    def test_microphone(self):
        try:
            self.mic_manager.ensure_valid_device()
            rms, peak, max_val = self.mic_manager.test_microphone_level(duration=0.8)
        except Exception as exc:
            return {'ok': False, 'message': f'Microphone test failed: {exc}'}
        status_label = (
            'Loud & Clear' if rms > 150 else ('Faint sound detected' if rms > 30 else 'Silent / Ambient')
        )
        pct = min(100, int(round((peak / float(max_val or 32767)) * 100)))
        return {
            'ok': True,
            'message': f'Mic #{self.mic_manager.device_index}: {status_label} (RMS {rms:.0f}, peak {pct}%).',
        }

    def set_speaker(self, name):
        selected = str(name or 'Windows Default').strip() or 'Windows Default'
        self.speaker.set_output_device(selected)
        self.config['speaker_device_name'] = selected
        self.config['speaker_device_index'] = self.speaker.output_device_index
        save_config(self.config)
        self._selected_speaker = selected
        try:
            self.speaker.speak_async('Audio output switched, Master.')
        except Exception:
            pass
        return {'ok': True, 'message': f'Output set to {selected}.'}

    def test_voice(self):
        self._speakers, self._selected_speaker = self._resolve_speakers()
        try:
            self.speaker.speak_async('My voice is online and crystal clear, Master.')
        except Exception as exc:
            return {'ok': False, 'message': f'Voice test failed: {exc}'}
        return {'ok': True, 'message': 'Testing voice output.'}

    # ------------------------------------------------------------------
    # Avatar placement & floating window
    # ------------------------------------------------------------------

    def set_placement(self, placement):
        want = 'floating' if str(placement).strip().lower() in ('floating', 'floating window') else 'center'
        with self._lock:
            self._placement = want
        if want == 'floating':
            self._open_floating_window()
        else:
            self._close_floating_window()
        self._emit({'type': 'placement', 'placement': want})
        return {
            'ok': True,
            'message': 'Avatar moved to floating window.' if want == 'floating' else 'Avatar docked.',
        }

    def activate_dashboard(self):
        """Bring the main dashboard window to the foreground on the Home view.

        Preserves the floating companion window (does not destroy or dock it)
        so both windows continue to coexist independently.
        """
        win = self._main_window
        if win is not None:
            try:
                win.restore()
            except Exception:
                pass
            try:
                win.show()
            except Exception:
                pass
            try:
                import ctypes
                user32 = ctypes.windll.user32
                hwnd = user32.FindWindowW(None, 'J.A.R.V.I.S. — Executive Terminal')
                if hwnd:
                    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                    user32.SetForegroundWindow(hwnd)
            except Exception:
                pass
        self._emit({'type': 'navigate', 'view': 'home'})
        return {'ok': True, 'message': 'Dashboard activated.'}

    def _open_floating_window(self):
        if self._floating_window is not None or self._main_window is None:
            return
        try:
            import webview
            dist = resolve_frontend_dist()
            floating_url = os.path.join(dist, 'floating.html')
            win = webview.create_window(
                'J.A.R.V.I.S. — Avatar',
                floating_url,
                js_api=self.bridge,
                width=340,
                height=520,
                min_size=(260, 380),
                resizable=False,
                frameless=True,
                easy_drag=False,
                transparent=True,
                on_top=True,
                background_color='#010203',
            )
            self._floating_window = win

            def _on_apply_transparency():
                _apply_transparent_window_style(win)

            def _on_closed():
                self._floating_window = None
                if not self._closed and self._placement != 'center':
                    with self._lock:
                        self._placement = 'center'
                    self._emit({'type': 'placement', 'placement': 'center'})

            win.events.loaded += _on_apply_transparency
            win.events.closed += _on_closed
        except Exception as exc:
            logger.warning('Could not open floating avatar window: %s', exc)
            self._floating_window = None

    def _close_floating_window(self):
        win = self._floating_window
        self._floating_window = None
        if win is not None:
            try:
                win.destroy()
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Settings, credentials & app catalog scan
    # ------------------------------------------------------------------

    def _get_store(self):
        if self._store is not None:
            return self._store
        return CredentialStore()

    def get_service_settings(self):
        saved_provider = (self.config.get('provider') or '').strip().lower()
        store = None
        try:
            store = self._get_store()
        except CredentialStoreError:
            store = None

        providers = []
        for pid, label in PROVIDER_LABELS.items():
            has_key = False
            if store is not None:
                try:
                    has_key = bool(store.get_key(pid))
                except CredentialStoreError:
                    has_key = False
            providers.append({'id': pid, 'label': label, 'hasKey': has_key})

        current_has_key = any(p['id'] == saved_provider and p['hasKey'] for p in providers)
        return {
            'provider': saved_provider if saved_provider in PROVIDER_REGISTRY else '',
            'model': self.config.get('model') or '',
            'endpoint': self.config.get('base_url') or '',
            'hasApiKey': current_has_key,
            'providers': providers,
            'dataDir': DATA_DIR,
        }

    def save_service_settings(self, settings):
        if not isinstance(settings, dict):
            return {'ok': False, 'message': 'Invalid settings payload.'}
        was_configured = bool(self.agent.configured)
        provider = str(settings.get('provider') or '').strip().lower()
        model = str(settings.get('model') or '').strip()
        endpoint = str(settings.get('endpoint') or '').strip()
        api_key = str(settings.get('apiKey') or '').strip()

        try:
            store = self._get_store()
        except CredentialStoreError as exc:
            return {'ok': False, 'message': f'Credential storage unavailable: {exc}'}

        ok, message = apply_settings(self.config, store, provider, model, endpoint, api_key)
        if not ok:
            return {'ok': False, 'message': message}

        self.agent.reconfigure(base_url=endpoint, model=model, provider=provider)
        try:
            if not was_configured:
                self.speaker.speak_async('Connection saved, Master. All systems online. Time to wake up.')
                jars = os.path.join(DATA_DIR, 'app_catalog.json')
                disk_index = os.path.join(DATA_DIR, 'full_disk_apps.json')
                if not os.path.exists(jars) and not os.path.exists(disk_index):
                    self.speaker.speak_async(
                        'By the way: I can map every app installed on this machine. '
                        'Use "Scan my apps" in the settings whenever you like.'
                    )
            else:
                self.speaker.speak_async('Settings saved, Master.')
        except Exception:
            pass
        return {'ok': True, 'message': message}

    def test_connection(self, settings):
        if not isinstance(settings, dict):
            return {'ok': False, 'message': 'Invalid settings payload.'}
        provider = str(settings.get('provider') or '').strip().lower()
        model = str(settings.get('model') or '').strip()
        endpoint = str(settings.get('endpoint') or '').strip()
        api_key = str(settings.get('apiKey') or '').strip()

        if not provider:
            return {'ok': False, 'message': 'Select a provider before testing.'}
        if not model:
            return {'ok': False, 'message': 'A model ID is required to test.'}
        if not api_key:
            try:
                api_key = self._get_store().get_key(provider) or ''
            except CredentialStoreError:
                api_key = ''
        if not api_key:
            return {
                'ok': False,
                'message': 'An API key is required to test (type one, or save it first).',
            }

        ok, msg = self.agent.test_connection(
            api_key=api_key,
            base_url=endpoint,
            model=model,
            provider=provider,
        )
        return {'ok': bool(ok), 'message': str(msg)}

    def scan_apps(self):
        with self._lock:
            if self._scan_busy:
                return {'ok': False, 'message': 'App scan is already running.'}
            self._scan_busy = True
        try:
            summary = app_index.run_scan(deep=False)
            try:
                self.speaker.speak_async('App catalog updated, Master.')
            except Exception:
                pass
            return {'ok': True, 'message': str(summary)}
        except Exception as exc:
            return {'ok': False, 'message': f'Scan failed: {exc}'}
        finally:
            with self._lock:
                self._scan_busy = False

    # ------------------------------------------------------------------
    # Callbacks from ButlerSpeaker / JarvisVoiceDaemon
    # ------------------------------------------------------------------

    def _emit_audio_frame(self, frame):
        if self._closed:
            return
        for sub in list(self._subscribers):
            try:
                sub({'type': 'audio_frame', 'frame': frame})
            except Exception:
                pass
        payload = json.dumps(frame, ensure_ascii=False)
        script = f'window.__jarvisAudio && window.__jarvisAudio({payload});'
        for win in (self._main_window, self._floating_window):
            if win is None:
                continue
            try:
                win.evaluate_js(script)
            except Exception:
                pass

    def _on_status_change(self, status):
        self._set_status(status)

    def _on_audio_meter(self, _rms):
        pass

    def _on_mic_chunk(self, chunk, sample_rate=44100):
        if self.voice_daemon.is_muted or getattr(self.speaker, 'is_speaking', False):
            return
        self.audio_tap.push_mic_chunk(chunk, sample_rate=sample_rate)

    def _on_tts_pcm_buffer(self, pcm_bytes, sample_rate=44100, channels=1, bits=16):
        self.audio_tap.stream_tts_pcm(pcm_bytes, sample_rate=sample_rate, channels=channels, bits=bits)

    def _on_speech_state_change(self, is_speaking):
        if is_speaking:
            self._set_status('SPEAKING')
        else:
            self.audio_tap.stop_tts_stream()
            if not self._is_busy:
                self._set_status('MIC_MUTED' if self.voice_daemon.is_muted else 'IDLE_LISTENING')

    def _on_wake_invoked(self):
        self._set_status('WAKE_TRIGGERED')

    def _on_voice_command(self, text):
        if text and str(text).strip():
            self._dispatch_instruction(str(text).strip(), is_voice_command=True)

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def start_background_services(self):
        if self._start_voice:
            self.voice_daemon.start()
        try:
            if self.agent.configured:
                self.speaker.speak_async("Everything is ready, Master. I’m here for you.")
            else:
                self.speaker.speak_async(
                    "Welcome, Master. One moment: I need your AI service details to wake up fully."
                )
            if self._credential_notice:
                self.speaker.speak_async(self._credential_notice)
        except Exception:
            pass

    def shutdown(self):
        if self._closed:
            return
        self._closed = True
        with self._lock:
            cancel = self._agent_cancel
        if cancel is not None:
            cancel.set()
        self.audio_tap.stop_tts_stream()
        self._close_floating_window()
        try:
            self.voice_daemon.stop()
        except Exception:
            pass
        try:
            self.agent.close()
        except Exception:
            pass


def run_webview_app(start_voice=True):
    """Launch the primary PyWebView desktop interface."""
    import webview

    dist = resolve_frontend_dist()
    index_html = os.path.join(dist, 'index.html')
    if not os.path.isfile(index_html):
        raise FileNotFoundError(
            f'Compiled frontend not found at {index_html}. '
            'Run "npm run build" inside frontend/ first.'
        )

    app = JarvisWebviewApp(start_voice=start_voice)
    win = webview.create_window(
        'J.A.R.V.I.S. — Executive Terminal',
        index_html,
        js_api=app.bridge,
        width=1180,
        height=800,
        min_size=(820, 600),
        background_color='#0b0912',
    )
    app._main_window = win
    win.events.shown += lambda: threading.Thread(
        target=app.start_background_services, daemon=True
    ).start()
    win.events.closed += app.shutdown
    webview.start(gui='edgechromium', http_server=True)
