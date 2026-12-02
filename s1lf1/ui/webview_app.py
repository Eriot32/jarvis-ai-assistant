"""PyWebView desktop shell and JavaScript-Python bridge for S1LF1

Exposes a narrow, validated bridge (`S1LF1BridgeAPI`) to the local Vite
frontend (`frontend/dist/index.html` and `frontend/dist/floating.html`) while
reusing the existing Python agent, controller, voice engine, credential store,
and app catalog indexer without modification.
"""

import json
import logging
import os
import re
import sys
import threading
import time
import urllib.parse
import webbrowser
import urllib.error
import urllib.parse
import urllib.request

from s1lf1 import app_index
from s1lf1.agent import S1LF1Agent
from s1lf1.agent_controller import TaskSequence
from s1lf1.audio_visualizer import AudioVisualizerTap
from s1lf1.config import (
    APPROVAL_MODES, DATA_DIR, DEFAULT_APPEARANCE, load_config,
    normalize_appearance, normalize_approval_mode, save_config,
)
from s1lf1.history.store import ChatHistoryStore
from s1lf1.llm.credentials import (
    SEARCH_PROVIDERS,
    CredentialStore,
    CredentialStoreError,
    clear_search_key,
    search_key_status,
    set_search_key,
)
from s1lf1.llm.manager import PROVIDER_LABELS, PROVIDER_REGISTRY, apply_settings
from s1lf1.tools.registry import get_policy_engine
from s1lf1.tools.system import cancel_all_reminders
from s1lf1.translation import LANGUAGE_LABELS
from s1lf1.tts import clean_for_speech, split_sentences
from s1lf1.ui.native_window import NativeWindowController
from s1lf1.voice import ButlerSpeaker, S1LF1VoiceDaemon, MicrophoneManager

logger = logging.getLogger('s1lf1.ui.webview')

# Configure Win32 prototypes once: ctypes otherwise truncates 64-bit HWND values
# to a 32-bit int and loses the error code from DWM calls.
try:
    import ctypes as _ctypes
    from ctypes import wintypes as _wintypes

    _user32 = _ctypes.windll.user32
    _dwmapi = _ctypes.windll.dwmapi
    _user32.FindWindowW.argtypes = [_wintypes.LPCWSTR, _wintypes.LPCWSTR]
    _user32.FindWindowW.restype = _wintypes.HWND
    _user32.ShowWindow.argtypes = [_wintypes.HWND, _ctypes.c_int]
    _user32.ShowWindow.restype = _wintypes.BOOL
    _user32.SetForegroundWindow.argtypes = [_wintypes.HWND]
    _user32.SetForegroundWindow.restype = _wintypes.BOOL
    _dwmapi.DwmSetWindowAttribute.argtypes = [
        _wintypes.HWND, _wintypes.DWORD, _ctypes.c_void_p, _wintypes.DWORD,
    ]
    _dwmapi.DwmSetWindowAttribute.restype = _ctypes.c_long
    _dwmapi.DwmExtendFrameIntoClientArea.argtypes = [_wintypes.HWND, _ctypes.c_void_p]
    _dwmapi.DwmExtendFrameIntoClientArea.restype = _ctypes.c_long
except Exception:
    _user32 = None
    _dwmapi = None

# win -> (form, handler) for the floating window's transparency guard.
_transparency_guards = {}
_transparency_guards_lock = threading.Lock()


def _detach_theme_listener(form) -> None:
    """Detach PyWebView's static SystemEvents hook from a window form.

    PyWebView 6.x subscribes every ``BrowserForm`` to
    ``SystemEvents.UserPreferenceChanged`` and never unsubscribes. A closed form
    would otherwise stay alive through the static event and its handler could
    touch a disposed Handle from the SystemEvents thread.
    """
    if form is None:
        return
    try:
        from Microsoft.Win32 import SystemEvents

        handler = getattr(form, 'on_system_theme_changed', None)
        if handler is not None:
            SystemEvents.UserPreferenceChanged -= handler
    except Exception:
        pass


def _release_transparency_guard(win) -> None:
    """Remove transparency re-apply handlers installed for a floating window."""
    with _transparency_guards_lock:
        entry = _transparency_guards.pop(id(win), None)
    if entry is None:
        return
    form, handler = entry
    try:
        form.Shown -= handler
    except Exception:
        pass
    try:
        from Microsoft.Win32 import SystemEvents
    except Exception:
        return
    for event_name in ('UserPreferenceChanged', 'DisplaySettingsChanged'):
        try:
            event = getattr(SystemEvents, event_name)
            event -= handler
        except Exception:
            pass


def _install_transparency_guard(win) -> None:
    """Re-apply the transparent DWM style when Windows or the display changes.

    DWM attributes can be reset by theme changes, RDP sessions, display-mode
    switches, or WebView2 recovery. The handler hops to the UI thread and skips
    Refresh() so a re-apply never flickers the companion.
    """
    form = getattr(win, 'native', None)
    if form is None:
        return
    with _transparency_guards_lock:
        if id(win) in _transparency_guards:
            return
    try:
        from System import Action
        from Microsoft.Win32 import SystemEvents
    except Exception:
        return

    def _reapply(*_args):
        try:
            if getattr(form, 'IsDisposed', False):
                return
            if getattr(form, 'InvokeRequired', False):
                form.BeginInvoke(
                    Action(lambda: _apply_transparent_window_style(win, refresh=False))
                )
            else:
                _apply_transparent_window_style(win, refresh=False)
        except Exception as exc:
            logger.debug('Could not re-apply transparent window style: %s', exc)

    with _transparency_guards_lock:
        _transparency_guards[id(win)] = (form, _reapply)
    try:
        form.Shown += _reapply
        SystemEvents.UserPreferenceChanged += _reapply
        SystemEvents.DisplaySettingsChanged += _reapply
    except Exception as exc:
        logger.debug('Could not install transparency guard: %s', exc)
        _release_transparency_guard(win)


def resolve_frontend_dist():
    """Return the absolute path to `frontend/dist` for both source and PyInstaller."""
    if getattr(sys, 'frozen', False):
        base = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(sys.executable)))
    else:
        base = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base, 'frontend', 'dist')


class S1LF1BridgeAPI:
    """Narrow JS-exposed API surface (`window.pywebview.api`).

    Only the methods required by the frontend contract are public; internal
    helpers are prefixed with `_` so PyWebView does not expose them to JS.
    """

    def __init__(self, app):
        self._app = app

    def get_initial_state(self):
        return self._app.get_initial_state()

    def send_message(self, text, via_voice=False):
        return self._app.send_message(text, via_voice=via_voice)

    def stop_generation(self):
        return self._app.stop_generation()

    def push_to_talk(self):
        return self._app.push_to_talk()

    def speak_text(self, text, message_id=None):
        return self._app.speak_text(text, message_id)

    def stop_speech(self):
        return self._app.stop_speech()

    def set_voice_enabled(self, enabled):
        return self._app.set_voice_enabled(enabled)

    def set_mic_muted(self, muted):
        return self._app.set_mic_muted(muted)

    def test_microphone(self):
        return self._app.test_microphone()

    def set_speaker(self, name):
        return self._app.set_speaker(name)

    def test_voice(self):
        return self._app.test_voice()

    def set_placement(self, placement):
        return self._app.set_placement(placement)

    def get_service_settings(self):
        return self._app.get_service_settings()

    def save_service_settings(self, settings):
        return self._app.save_service_settings(settings)

    def set_approval_mode(self, mode):
        return self._app.set_approval_mode(mode)

    def save_language(self, language):
        return self._app.save_language(language)

    def save_search_keys(self, keys):
        return self._app.save_search_keys(keys)

    def test_search_key(self, provider):
        return self._app.test_search_key(provider)

    def test_connection(self, settings):
        return self._app.test_connection(settings)

    def scan_apps(self):
        return self._app.scan_apps()

    def activate_dashboard(self):
        return self._app.activate_dashboard()

    def get_appearance(self):
        return self._app.get_appearance()

    def preview_appearance(self, settings):
        return self._app.preview_appearance(settings)

    def save_appearance(self, settings):
        return self._app.save_appearance(settings)

    def reset_appearance(self):
        return self._app.reset_appearance()

    def create_conversation(self):
        return self._app.create_conversation()

    def list_conversations(self, query=None):
        return self._app.list_conversations(query)

    def get_conversation(self, conversation_id):
        return self._app.get_conversation(conversation_id)

    def rename_conversation(self, conversation_id, title):
        return self._app.rename_conversation(conversation_id, title)

    def pin_conversation(self, conversation_id, pinned):
        return self._app.pin_conversation(conversation_id, pinned)

    def delete_conversation(self, conversation_id):
        return self._app.delete_conversation(conversation_id)

    def search_conversations(self, query):
        return self._app.search_conversations(query)

    def open_external_url(self, url):
        return self._app.open_external_url(url)

    def window_minimize(self):
        return self._app.window_minimize()

    def window_toggle_maximize(self):
        return self._app.window_toggle_maximize()

    def window_close(self):
        return self._app.window_close()

    def window_set_max_button_rect(self, rect):
        return self._app.window_set_max_button_rect(rect)

    def resolve_tool_approval(self, request_id, approved):
        return self._app.resolve_tool_approval(request_id, approved)

    def qa_inject_approval(self, tool_name='run_command', arguments=None):
        """QA-only: inject a deterministic Tier 2 pending approval for UI testing.

        Only available when the S1LF1_QA_MODE environment variable is set to '1'
        and the app is not running as a frozen/packaged build.
        Returns immediately; the approval lifecycle runs in a daemon thread.
        """
        if getattr(sys, 'frozen', False) or os.environ.get('S1LF1_QA_MODE') != '1':
            return {'ok': False, 'message': 'QA mode is not enabled.'}
        return self._app.qa_inject_approval(
            tool_name=str(tool_name or 'run_command'),
            arguments=dict(arguments) if arguments else {'command': 'ipconfig'},
        )


def _apply_transparent_window_style(win, *, refresh: bool = True) -> bool:
    """Apply native DWM per-pixel transparency so the floating companion is transparent AND clickable.

    PyWebView 6.x sets ``WebView2.DefaultBackgroundColor = Color.Transparent`` when
    ``transparent=True``, but leaves WinForms ``Form.BackColor`` as ``SystemColors.Control``
    (#F0F0F0) and enables Windows 11 DWM Mica backdrop. Using ``Form.TransparencyKey``
    punches out pixels via GDI colorkey but makes the entire WebView2 surface click-through
    (``WindowFromPoint`` misses the window). Instead, extending the DWM frame into the
    client area (``MARGINS(-1, -1, -1, -1)``) with a black WinForms backing color and
    disabling DWM backdrop/rounding/border gives true per-pixel WebView2 alpha while keeping
    clicks and drag-to-move working on the character, dock, and chat popover.

    PyWebView also subscribes ``SystemEvents.UserPreferenceChanged`` to re-enable the DWM
    Mica backdrop whenever a system preference changes; that listener is detached here so
    toggling Windows settings (for example "Show desktop icons") cannot repaint a dark
    rectangle behind the companion.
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
        # PyWebView's theme listener re-applies DWMWA_SYSTEMBACKDROP_TYPE = DWMSBT_MAINWINDOW
        # (Mica) on every user-preference change, which paints a dark box behind the
        # transparent companion. Detach it; this window's DWM attributes are set below.
        _detach_theme_listener(form)
        try:
            wv = getattr(getattr(form, 'browser', None), 'webview', None)
            if wv is not None:
                wv.DefaultBackgroundColor = Color.Transparent
        except Exception:
            pass
        if _dwmapi is not None:
            try:
                hwnd = form.Handle.ToInt32()
                dwmapi = _dwmapi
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
        if refresh:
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


def _appearance_to_camel(raw) -> dict:
    a = normalize_appearance(raw)
    return {
        'mode': a['mode'],
        'opacity': a['opacity'],
        'blur': a['blur'],
        'ambientGlow': a['ambient_glow'],
        'glassBorder': a['glass_border'],
        'gradientIntensity': a['gradient_intensity'],
        'motion': a['motion'],
        'dashboardAvatarSize': a['dashboard_avatar_size'],
        'floatingCompanionSize': a['floating_companion_size'],
    }


def _appearance_from_camel(raw) -> dict:
    if not isinstance(raw, dict):
        return DEFAULT_APPEARANCE.copy()
    mapped = dict(raw)
    if 'ambientGlow' in mapped and 'ambient_glow' not in mapped:
        mapped['ambient_glow'] = mapped['ambientGlow']
    if 'glassBorder' in mapped and 'glass_border' not in mapped:
        mapped['glass_border'] = mapped['glassBorder']
    if 'gradientIntensity' in mapped and 'gradient_intensity' not in mapped:
        mapped['gradient_intensity'] = mapped['gradientIntensity']
    if 'dashboardAvatarSize' in mapped and 'dashboard_avatar_size' not in mapped:
        mapped['dashboard_avatar_size'] = mapped['dashboardAvatarSize']
    if 'floatingCompanionSize' in mapped and 'floating_companion_size' not in mapped:
        mapped['floating_companion_size'] = mapped['floatingCompanionSize']
    return normalize_appearance(mapped)


def _estimate_tokens(text) -> int:
    """Rough display estimate for a text length (~4 characters per token).

    Streaming never carries real usage, so the UI header shows an estimate;
    the authoritative counts stay in the logged model response.
    """
    return max(1, round(len(text or '') / 4))


_AUTO_SPEECH_WORDS = 100


def _auto_speech_text(text) -> str:
    """What the automatic read-aloud says for one reply.

    Short replies are read in full. For long replies only the opening
    paragraph is spoken; if there is no paragraph, the first sentence stands
    in.
    """
    cleaned = clean_for_speech(text)
    if not cleaned:
        return ''
    if len(cleaned.split()) <= _AUTO_SPEECH_WORDS:
        return cleaned
    opener = clean_for_speech(re.split(r'\n\s*\n', str(text or ''), 1)[0])
    if opener and len(opener.split()) < len(cleaned.split()):
        return opener
    sentences = split_sentences(cleaned)
    return sentences[0] if sentences else ''


def _floating_window_dimensions(scale_pct: int) -> tuple[int, int]:
    """Compute floating companion window (width, height) for a 70..140% character scale."""
    clamped = max(70, min(140, int(round(float(scale_pct or 100)))))
    scale = clamped / 100.0
    width = max(310, int(round(260 * scale)) + 80)
    height = max(380, int(round(390 * scale)) + 130)
    return width, height


def _resize_floating_window(win, scale_pct: int) -> bool:
    """Resize the floating companion window while preserving its bottom-center desktop anchor."""
    if win is None:
        return False
    target_w, target_h = _floating_window_dimensions(scale_pct)
    form = getattr(win, 'native', None)
    if form is None:
        if hasattr(win, 'resize'):
            try:
                win.resize(target_w, target_h)
                return True
            except Exception:
                return False
        return False
    try:
        from System import Action
        from System.Drawing import Point, Size
        import System.Windows.Forms as WinForms
    except Exception:
        return False

    def _apply():
        old_w = int(form.Width)
        old_h = int(form.Height)
        if old_w == target_w and old_h == target_h:
            return
        old_x = int(form.Left)
        old_y = int(form.Top)
        new_x = old_x + (old_w - target_w) // 2
        new_y = old_y + (old_h - target_h)
        try:
            screen = WinForms.Screen.FromControl(form)
            area = screen.WorkingArea
            new_x = max(int(area.Left), min(int(area.Right) - target_w, new_x))
            new_y = max(int(area.Top), min(int(area.Bottom) - target_h, new_y))
        except Exception:
            pass
        form.Size = Size(target_w, target_h)
        form.Location = Point(new_x, new_y)

    try:
        if getattr(form, 'InvokeRequired', False):
            form.Invoke(Action(_apply))
        else:
            _apply()
        return True
    except Exception as exc:
        logger.debug('Could not resize floating companion window: %s', exc)
        return False


def _apply_main_window_appearance(win, appearance: dict) -> bool:
    """Apply live Windows 11 DWM backdrop (Solid / Acrylic Frosted / Transparent) to the main window.

    Uses ``DwmSetWindowAttribute(DWMWA_SYSTEMBACKDROP_TYPE)`` and
    ``DwmExtendFrameIntoClientArea`` on the existing WinForms HWND without recreating
    the window. Returns False cleanly on non-Windows or headless test environments.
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

    cfg = normalize_appearance(appearance)
    mode = cfg['mode']
    blur = int(cfg['blur'])
    opacity = int(cfg['opacity'])

    class _Margins(ctypes.Structure):
        _fields_ = [
            ('cxLeftWidth', ctypes.c_int),
            ('cxRightWidth', ctypes.c_int),
            ('cyTopHeight', ctypes.c_int),
            ('cyBottomHeight', ctypes.c_int),
        ]

    def _configure():
        hwnd = form.Handle.ToInt32()
        dwmapi = ctypes.windll.dwmapi
        wv = getattr(getattr(form, 'browser', None), 'webview', None)
        if wv is not None:
            try:
                wv.DefaultBackgroundColor = Color.Transparent
            except Exception:
                pass
        try:
            dark_mode = ctypes.c_int(1)
            corners = ctypes.c_int(2)  # DWMWCP_ROUND
            dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark_mode), 4)
            dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(corners), 4)
        except Exception:
            pass

        if mode == 'solid' or (opacity >= 100 and blur == 0):
            form.BackColor = Color.FromArgb(255, 11, 9, 18)
            backdrop = ctypes.c_int(1)  # DWMSBT_NONE
            margins = _Margins(0, 0, 0, 0)
        elif mode == 'frosted' or blur > 0:
            form.BackColor = Color.Black
            backdrop = ctypes.c_int(3)  # DWMSBT_TRANSIENTWINDOW (Windows 11 Desktop Acrylic)
            margins = _Margins(-1, -1, -1, -1)
        else:
            form.BackColor = Color.Black
            backdrop = ctypes.c_int(1)  # DWMSBT_NONE
            margins = _Margins(-1, -1, -1, -1)

        try:
            dwmapi.DwmSetWindowAttribute(hwnd, 38, ctypes.byref(backdrop), 4)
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
        logger.debug('Could not apply main window DWM appearance: %s', exc)
        return False


class S1LF1WebviewApp:
    """Owns the backend services, conversation state, and PyWebView windows."""

    def __init__(self, start_voice=True, speaker_cls=ButlerSpeaker,
                 mic_cls=MicrophoneManager, daemon_cls=S1LF1VoiceDaemon,
                 agent_cls=S1LF1Agent, credential_store=None,
                 history_store=None):
        self.config = load_config()
        self.history = history_store if history_store is not None else ChatHistoryStore()
        self._active_conversation_id = None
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
            output_cap=self.config.get('max_output_tokens') or 8192,
            extra_body=self.config.get('extra_body') or {},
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

        self.task_sequence = TaskSequence()
        self._agent_cancel = None
        self._is_busy = False
        self._ptt_busy = False
        self._scan_busy = False
        self._messages: list = self._default_greeting_messages()
        self._speech_message_id = None
        self._placement = 'center'
        self._voice_lock = threading.Lock()
        # --no-voice (start_voice=False) is an explicit runtime override and never
        # mutates the user's saved config['voice_enabled'] preference.
        self._voice_enabled = bool(self._start_voice) and bool(self.config.get('voice_enabled', True))
        if not self._voice_enabled:
            self._status = 'VOICE_OFF'
        else:
            self._status = 'MIC_MUTED' if self.voice_daemon.is_muted else 'IDLE_LISTENING'

        # Resolve initial speaker list and selection (matches legacy MenuBar).
        self._speakers, self._selected_speaker = self._resolve_speakers()
        self.speaker.set_output_device(self._selected_speaker)

        # Windows and external subscribers (used by unit tests & smoke probes).
        self._main_window = None
        self._floating_window = None
        self._subscribers = []
        self._native_win = NativeWindowController(on_state_changed=self._on_window_state_changed)
        self._policy_engine = get_policy_engine()
        self._policy_engine.approval_manager.set_prompt_callback(self._on_approval_requested)
        self._policy_engine.approval_manager.set_resolved_callback(self._on_approval_resolved)
        self.bridge = S1LF1BridgeAPI(self)

    def _on_approval_requested(self, req):
        self._emit({'type': 'approval_request', 'request': req.to_dict()})

    def _on_approval_resolved(self, request_id, approved, decision, reason):
        self._emit({
            'type': 'approval_resolved',
            'requestId': request_id,
            'approved': bool(approved),
            'decision': str(decision),
            'reason': str(reason),
        })

    def resolve_tool_approval(self, request_id, approved):
        want = approved is True
        resolved = self._policy_engine.approval_manager.resolve(
            str(request_id or ''),
            want,
            reason='Approved by user.' if want else 'Denied by user.',
        )
        if not resolved:
            return {'ok': False, 'message': 'Approval request is no longer active.'}
        return {
            'ok': True,
            'approved': want,
            'message': 'Operation approved.' if want else 'Operation denied.',
        }

    def qa_inject_approval(self, tool_name='run_command', arguments=None):
        """QA-only: inject a deterministic Tier 2 pending approval for UI testing.

        Runs the approval lifecycle in a daemon thread so the bridge call returns
        immediately.  The frontend receives the same ``approval_request`` event as
        a real Tier 2 operation.  Gated by S1LF1_QA_MODE=1 (enforced at the
        bridge layer, but checked here too for defence-in-depth).
        """
        if getattr(sys, 'frozen', False) or os.environ.get('S1LF1_QA_MODE') != '1':
            return {'ok': False, 'message': 'QA mode is not enabled.'}

        args = dict(arguments) if arguments else {'command': 'ipconfig'}

        req_id_ref: list[str] = []

        def _fire():
            # Temporarily override the prompt callback to capture the request_id
            # before it blocks waiting for a human decision.
            original_cb = None

            def _intercepting_cb(req):
                req_id_ref.append(req.request_id)
                # Call the real callback so the event is emitted to the frontend.
                if original_cb is not None:
                    original_cb(req)

            with self._policy_engine.approval_manager._lock:
                original_cb = self._policy_engine.approval_manager._prompt_cb
                self._policy_engine.approval_manager._prompt_cb = _intercepting_cb

            try:
                self._policy_engine.execute(
                    str(tool_name),
                    args,
                    lambda **kw: f'QA_EXECUTED:{tool_name}({kw})',
                )
            finally:
                with self._policy_engine.approval_manager._lock:
                    self._policy_engine.approval_manager._prompt_cb = original_cb

        t = threading.Thread(target=_fire, daemon=True)
        t.start()
        # Give the thread a moment to register the request and store the id.
        t.join(timeout=0.5)

        return {
            'ok': True,
            'message': f'QA approval injected for {tool_name}.',
            'request_id': req_id_ref[0] if req_id_ref else None,
        }

    def _on_window_state_changed(self, patch):
        if isinstance(patch, dict):
            self._emit({'type': 'window_state', **patch})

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
        script = f'window.__S1LF1Dispatch && window.__S1LF1Dispatch({payload});'
        for win in (self._main_window, self._floating_window):
            if win is None:
                continue
            try:
                win.evaluate_js(script)
            except Exception:
                pass

    def _resting_status(self):
        if not self._voice_enabled:
            return 'VOICE_OFF'
        if getattr(self.speaker, 'is_speaking', False):
            return 'SPEAKING'
        return 'MIC_MUTED' if self.voice_daemon.is_muted else 'IDLE_LISTENING'

    def _speak_if_enabled(self, text):
        if not self._voice_enabled or not text:
            return
        try:
            self.speaker.speak_async(text)
        except Exception:
            pass

    def _speak_reminder_serialized(self, text):
        """Speak a due reminder synchronously on the scheduler's voice lock without interrupting active TTS."""
        if not self._voice_enabled or not text or self._closed:
            return False, 'voice_disabled'
        deadline = time.monotonic() + 15.0
        while getattr(self.speaker, 'is_speaking', False) is True and time.monotonic() < deadline:
            if self._closed:
                return False, 'closed'
            time.sleep(0.15)
        self.speaker.speak(text, timeout=15.0)
        return True, 'spoken_via_butler_speaker'

    def _set_status(self, status):
        status_str = str(status or 'IDLE_LISTENING')
        with self._lock:
            self._status = status_str
        self._emit({'type': 'status', 'status': status_str})

    def _append_message(self, role, text, pending=False, message_id=None, status=None):
        msg = {'id': message_id or self._next_id(), 'role': role, 'text': text}
        if pending:
            msg['pending'] = True
        if status:
            msg['status'] = status
        with self._lock:
            self._messages.append(msg)
        self._emit({'type': 'message', 'message': dict(msg)})
        if role == 's1lf1':
            self._maybe_emit_search_hint()
        return msg['id']

    def _maybe_emit_search_hint(self):
        """One subtle, non-blocking hint per session when no search key is set."""
        try:
            from s1lf1.tools.search_backends import take_keyless_notice

            if take_keyless_notice():
                self._emit({
                    'type': 'toast',
                    'level': 'info',
                    'text': 'Search quality is limited without a key',
                })
        except Exception:
            pass

    def _default_greeting_messages(self):
        return [
            {
                'id': self._next_id(),
                'role': 's1lf1',
                'text': "Hi, Master. I’m here and ready whenever you are.",
            }
        ]

    def _sync_agent_context(self, messages):
        """Rebuild agent conversation_history strictly from the active conversation's messages."""
        if not hasattr(self.agent, 'conversation_history'):
            return
        rebuilt = []
        for m in messages:
            role = m.get('role')
            text = str(m.get('text') or '').strip()
            if not text or m.get('pending'):
                continue
            if role == 'master':
                rebuilt.append({'role': 'user', 'content': text})
            elif role == 's1lf1':
                rebuilt.append({'role': 'assistant', 'content': text})
        self.agent.conversation_history = rebuilt

    def _emit_conversations_changed(self):
        try:
            items = self.history.list_conversations()
        except Exception:
            items = []
        with self._lock:
            active_id = self._active_conversation_id
        self._emit({
            'type': 'conversations',
            'conversations': items,
            'activeConversationId': active_id,
        })

    def _cancel_inflight_for_switch(self):
        """Safely cancel any running generation or pending Tier 2 approval before switching."""
        try:
            self._policy_engine.approval_manager.cancel_all('conversation_switched')
        except Exception:
            pass
        with self._lock:
            if not self._is_busy:
                return
            cancel = self._agent_cancel
            self.task_sequence.next()
            self._is_busy = False
            self._agent_cancel = None
            pending_msgs = [dict(m) for m in self._messages if m.get('pending')]
        if cancel is not None:
            cancel.set()
        for pm in pending_msgs:
            try:
                if pm.get('text'):
                    self.history.update_message(pm['id'], pm['text'], status='interrupted')
                else:
                    self.history.delete_message(pm['id'])
            except Exception:
                pass
        self._emit({'type': 'generating', 'active': False})
        self._set_status(self._resting_status())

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
            placement = self._placement
            active_conv_id = self._active_conversation_id
        pending_list = self._policy_engine.approval_manager.pending_requests()
        return {
            'status': status,
            'voiceEnabled': bool(self._voice_enabled),
            'micMuted': bool(self.voice_daemon.is_muted),
            'speakers': list(self._speakers),
            'selectedSpeaker': self._selected_speaker,
            'placement': placement,
            'messages': messages,
            'configured': bool(self.agent.configured),
            'appearance': self.get_appearance(),
            'conversations': self.history.list_conversations(),
            'activeConversationId': active_conv_id,
            'windowMaximized': bool(self._native_win.is_maximized()),
            'pendingApproval': pending_list[0].to_dict() if pending_list else None,
        }

    # ------------------------------------------------------------------
    # Persistent Chat History operations
    # ------------------------------------------------------------------

    def create_conversation(self):
        self._cancel_inflight_for_switch()
        greeting = self._default_greeting_messages()
        with self._lock:
            self._active_conversation_id = None
            self._messages = greeting
        self._sync_agent_context([])
        self._emit({
            'type': 'conversation_loaded',
            'conversationId': None,
            'messages': [dict(m) for m in greeting],
            'view': 'home',
        })
        self._emit_conversations_changed()
        return {
            'ok': True,
            'message': 'Started a new conversation.',
            'conversationId': None,
            'messages': [dict(m) for m in greeting],
        }

    def list_conversations(self, query=None):
        return self.history.list_conversations(query=query)

    def search_conversations(self, query):
        return self.history.search_conversations(query=str(query or ''))

    def open_external_url(self, url):
        raw = str(url or '').strip()
        if not raw:
            return {'ok': False, 'message': 'Empty URL.'}
        try:
            parsed = urllib.parse.urlsplit(raw)
        except Exception:
            return {'ok': False, 'message': 'Invalid URL.'}
        scheme = (parsed.scheme or '').lower()
        if scheme not in ('http', 'https', 'mailto'):
            return {'ok': False, 'message': 'Blocked unsafe URL scheme.'}
        if scheme in ('http', 'https') and not parsed.netloc:
            return {'ok': False, 'message': 'Invalid URL host.'}
        try:
            webbrowser.open(raw, new=2)
            return {'ok': True, 'message': 'Opened in external browser.'}
        except Exception as exc:
            return {'ok': False, 'message': f'Could not open URL: {exc}'}

    def window_minimize(self):
        ok = self._native_win.minimize()
        return {'ok': bool(ok), 'message': 'Window minimized.'}

    def window_toggle_maximize(self):
        maximized = self._native_win.toggle_maximize()
        return {
            'ok': True,
            'maximized': bool(maximized),
            'message': 'Window maximized.' if maximized else 'Window restored.',
        }

    def window_close(self):
        ok = self._native_win.close()
        return {'ok': bool(ok), 'message': 'Closing window.'}

    def window_set_max_button_rect(self, rect):
        ok = self._native_win.set_max_button_rect(rect)
        return {'ok': bool(ok), 'message': 'Maximize hit region updated.' if ok else 'Invalid rect.'}

    def get_conversation(self, conversation_id):
        conv = self.history.get_conversation(str(conversation_id or ''))
        if conv is None:
            return {'ok': False, 'message': 'Conversation not found.'}
        self._cancel_inflight_for_switch()
        loaded_msgs = conv.get('messages') or []
        with self._lock:
            self._active_conversation_id = conv['id']
            self._messages = [dict(m) for m in loaded_msgs]
        self._sync_agent_context(loaded_msgs)
        self._emit({
            'type': 'conversation_loaded',
            'conversationId': conv['id'],
            'messages': [dict(m) for m in loaded_msgs],
            # Opening an existing conversation always lands in the chat view so
            # the sidebar list stays consistent: every listed entry is openable.
            'view': 'chat',
        })
        self._emit_conversations_changed()
        return {'ok': True, 'message': 'Conversation loaded.', 'conversation': conv}

    def rename_conversation(self, conversation_id, title):
        updated = self.history.rename_conversation(str(conversation_id or ''), str(title or ''))
        if updated is None:
            return {'ok': False, 'message': 'Conversation not found.'}
        self._emit_conversations_changed()
        return {'ok': True, 'message': 'Conversation renamed.', 'conversation': updated}

    def pin_conversation(self, conversation_id, pinned):
        updated = self.history.pin_conversation(str(conversation_id or ''), bool(pinned))
        if updated is None:
            return {'ok': False, 'message': 'Conversation not found.'}
        self._emit_conversations_changed()
        return {'ok': True, 'message': 'Conversation updated.', 'conversation': updated}

    def delete_conversation(self, conversation_id):
        target_id = str(conversation_id or '')
        with self._lock:
            deleting_active = self._active_conversation_id == target_id
        if deleting_active:
            self._cancel_inflight_for_switch()
        deleted = self.history.delete_conversation(target_id)
        if not deleted:
            return {'ok': False, 'message': 'Conversation not found.'}
        if deleting_active:
            greeting = self._default_greeting_messages()
            with self._lock:
                self._active_conversation_id = None
                self._messages = greeting
            self._sync_agent_context([])
            self._emit({
                'type': 'conversation_loaded',
                'conversationId': None,
                'messages': [dict(m) for m in greeting],
                'view': 'home',
            })
        self._emit_conversations_changed()
        return {'ok': True, 'message': 'Conversation deleted.'}

    def send_message(self, text, via_voice=False):
        clean = str(text or '').strip()
        if not clean:
            return {'ok': False, 'message': 'Empty instruction.'}
        return self._dispatch_instruction(clean, is_voice_command=bool(via_voice))

    def _dispatch_instruction(self, text, is_voice_command=False):
        with self._lock:
            if self._is_busy:
                return {'ok': False, 'message': 'A response is already running.'}
            self._is_busy = True
            seq = self.task_sequence.next()
            cancel_event = threading.Event()
            self._agent_cancel = cancel_event
            conv_id = self._active_conversation_id

        # A new turn always silences whatever is still being spoken.
        try:
            self.speaker.stop()
        except Exception:
            pass

        if conv_id is None:
            created = self.history.create_conversation(
                provider=self.config.get('provider') or None,
                model=self.config.get('model') or None,
            )
            conv_id = created['id']
            with self._lock:
                self._active_conversation_id = conv_id

        saved_user = self.history.append_message(conv_id, 'master', text, status='complete')
        self._append_message('master', text, message_id=saved_user['id'], status='complete')
        self._emit({'type': 'generating', 'active': True})

        saved_pending = self.history.append_message(conv_id, 's1lf1', '', status='streaming')
        pending_id = self._append_message(
            's1lf1', '', pending=True, message_id=saved_pending['id'], status='streaming'
        )
        self._emit_conversations_changed()
        self._set_status('AGENT_THINKING')

        def _on_tool(tool_name, _args):
            if self.task_sequence.is_current(seq):
                self._set_status(f'EXECUTING: {tool_name}')

        def _on_status(status):
            if self.task_sequence.is_current(seq):
                self._set_status(status)

        # Thinking and answer text stream separately. Thinking is display-only:
        # it is never written to history, so it disappears on restart.
        answer_parts = []
        thinking_parts = []
        state = {'thinking_done': False, 'last_flush': 0.0,
                 'last_answer': 0.0, 'last_answer_text': ''}

        def _emit_thinking(done=False):
            if not self.task_sequence.is_current(seq):
                return
            body = ''.join(thinking_parts)
            self._emit({
                'type': 'message_thinking',
                'id': pending_id,
                'text': body,
                'done': bool(done),
                'tokens': _estimate_tokens(body) if done else None,
            })

        def _on_reasoning(piece):
            if not piece:
                return
            thinking_parts.append(piece)
            now = time.monotonic()
            if now - state['last_flush'] >= 0.12:
                state['last_flush'] = now
                _emit_thinking()

        def _on_delta(piece):
            if not piece or not self.task_sequence.is_current(seq):
                return
            if not state['thinking_done']:
                state['thinking_done'] = True
                if thinking_parts:
                    _emit_thinking(done=True)
            with self._lock:
                is_still_active = self._active_conversation_id == conv_id
            answer_parts.append(piece)
            if not is_still_active:
                return
            now = time.monotonic()
            if now - state['last_answer'] >= 0.08:
                state['last_answer'] = now
                state['last_answer_text'] = ''.join(answer_parts)
                self._emit({
                    'type': 'message_delta',
                    'id': pending_id,
                    'text': state['last_answer_text'],
                })

        def _worker():
            start_time = time.time()
            failed = False
            self._policy_engine.set_execution_context(
                cancel_event=cancel_event,
                conversation_id=conv_id,
            )
            try:
                response = self.agent.process(
                    text,
                    on_tool_callback=_on_tool,
                    is_voice_command=is_voice_command,
                    on_status=_on_status,
                    cancel_event=cancel_event,
                    max_iterations=int(self.config.get('agent_max_iterations', 20)),
                    on_delta=_on_delta,
                    on_reasoning=_on_reasoning,
                )
                spoken_response = self.agent.last_spoken_response or response
            except Exception as exc:
                failed = True
                logger.warning('Command processing error: %s', exc)
                response = f'I ran into an unexpected issue, Master: {exc}'
                spoken_response = 'I ran into an unexpected issue, Master.'
            finally:
                self._policy_engine.clear_execution_context()
            if thinking_parts and not state['thinking_done']:
                state['thinking_done'] = True
                _emit_thinking(done=True)
            # Flush text the 80 ms throttle held back, so the last chunk is not
            # swallowed when the reply ends right after it.
            if answer_parts:
                pending_text = ''.join(answer_parts)
                if pending_text != state['last_answer_text']:
                    state['last_answer_text'] = pending_text
                    self._emit({'type': 'message_delta', 'id': pending_id,
                                'text': pending_text})
            duration = time.time() - start_time
            self._render_resolution(
                seq, conv_id, pending_id, response, duration, spoken_response,
                failed=failed, auto_speak=is_voice_command,
            )

        threading.Thread(target=_worker, daemon=True).start()
        return {'ok': True, 'message': 'Sent.', 'conversationId': conv_id}

    def _render_resolution(self, seq, conv_id, pending_id, response, duration, spoken_response=None, failed=False, auto_speak=False):
        if not self.task_sequence.is_current(seq):
            return
        formatted = f'{response}  ({duration:.1f}s)'
        msg_status = 'failed' if failed else 'complete'
        try:
            self.history.update_message(pending_id, formatted, status=msg_status)
        except Exception:
            pass

        with self._lock:
            is_still_active = self._active_conversation_id == conv_id
            if is_still_active:
                for msg in self._messages:
                    if msg['id'] == pending_id:
                        msg['text'] = formatted
                        msg['status'] = msg_status
                        msg.pop('pending', None)
                        break
            self._is_busy = False
            self._agent_cancel = None

        if is_still_active:
            self._emit({'type': 'message_delta', 'id': pending_id, 'text': formatted})
            self._emit({'type': 'message_done', 'id': pending_id})
        self._set_status(self._resting_status())
        self._emit_conversations_changed()
        self._emit({'type': 'generating', 'active': False})
        if auto_speak and self._voice_enabled and not self.voice_daemon.is_muted:
            try:
                started = self.speaker.speak_async(_auto_speech_text(spoken_response or response))
                if started is not False:
                    self._speech_message_id = pending_id
                    self._emit({'type': 'speech', 'id': pending_id, 'active': True})
            except Exception:
                pass

    def stop_generation(self):
        try:
            self._policy_engine.approval_manager.cancel_all('user_stopped')
        except Exception:
            pass
        with self._lock:
            if not self._is_busy:
                return {'ok': False, 'message': 'Nothing to stop.'}
            cancel = self._agent_cancel
            self.task_sequence.next()
            self._is_busy = False
            self._agent_cancel = None
            conv_id = self._active_conversation_id
            pending_msgs = [dict(m) for m in self._messages if m.get('pending')]
            pending_ids = [m['id'] for m in pending_msgs]
            self._messages = [m for m in self._messages if not m.get('pending') or m.get('text')]
            for m in self._messages:
                if m.get('pending'):
                    m['status'] = 'interrupted'
                m.pop('pending', None)

        if cancel is not None:
            cancel.set()
        try:
            self.speaker.stop()
        except Exception:
            pass
        for pm in pending_msgs:
            try:
                if pm.get('text'):
                    self.history.update_message(pm['id'], pm['text'], status='interrupted')
                else:
                    self.history.delete_message(pm['id'])
            except Exception:
                pass
        self._set_status('AGENT_STOPPING')
        for pid in pending_ids:
            self._emit({'type': 'message_done', 'id': pid})
        stopped_id = None
        if conv_id is not None:
            try:
                saved_stop = self.history.append_message(
                    conv_id, 's1lf1', 'Task stopped, Master.', status='interrupted'
                )
                stopped_id = saved_stop['id']
            except Exception:
                pass
        self._append_message('s1lf1', 'Task stopped, Master.', message_id=stopped_id, status='interrupted')
        self._emit({'type': 'generating', 'active': False})
        self._emit_conversations_changed()
        self._set_status(self._resting_status())
        return {'ok': True, 'message': 'Task stopped, Master.'}

    # ------------------------------------------------------------------
    # Voice, microphone & speaker controls
    # ------------------------------------------------------------------

    def speak_text(self, text, message_id=None):
        """Speak one completed reply on demand, whatever the mic state is."""
        payload = re.sub(r'\s*\(\d+(?:\.\d+)?s\)\s*$', '', str(text or '')).strip()
        if not payload:
            return {'ok': False, 'message': 'Nothing to speak.'}
        try:
            started = self.speaker.speak_async(payload)
        except Exception as exc:
            return {'ok': False, 'message': f'Could not speak: {exc}'}
        if started is False:
            return {'ok': False, 'message': 'Nothing to speak.'}
        self._speech_message_id = message_id
        self._emit({'type': 'speech', 'id': message_id, 'active': True})
        return {'ok': True, 'message': 'Speaking.'}

    def stop_speech(self):
        try:
            self.speaker.stop()
        except Exception:
            pass
        finally:
            # The icon must always come back, even if the engine choked.
            if self._speech_message_id:
                self._emit({'type': 'speech', 'id': self._speech_message_id, 'active': False})
                self._speech_message_id = None
        return {'ok': True, 'message': 'Speech stopped.'}

    def push_to_talk(self):
        if not self._voice_enabled:
            return {'ok': False, 'message': 'Voice Assistant is turned off.'}
        with self._lock:
            if self._is_busy or self._ptt_busy:
                return {'ok': False, 'message': 'Already busy, Master.'}
            if self.voice_daemon.is_muted:
                return {'ok': False, 'message': 'Microphone is muted, Master.'}
            self._ptt_busy = True

        self._set_status('LISTENING_COMMAND')
        self._speak_if_enabled('Listening, Master.')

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

        if not self._voice_enabled:
            self._set_status(self._resting_status())
            return {'ok': False, 'message': 'Voice Assistant is turned off.'}

        if transcript and transcript.strip():
            self._dispatch_instruction(transcript.strip(), is_voice_command=True)
            return {'ok': True, 'message': f'Heard: "{transcript.strip()}"'}

        self._speak_if_enabled('I failed to catch that, Master.')
        self._set_status(self._resting_status())
        return {'ok': False, 'message': 'No speech detected, Master.'}

    def set_voice_enabled(self, enabled):
        want = bool(enabled)
        with self._voice_lock:
            self._voice_enabled = want
            self.config['voice_enabled'] = want
            save_config(self.config)
            if want:
                try:
                    self.voice_daemon.start()
                except Exception as exc:
                    logger.warning('Could not start voice daemon: %s', exc)
            else:
                try:
                    self.voice_daemon.stop()
                except Exception as exc:
                    logger.warning('Could not stop voice daemon: %s', exc)
                try:
                    self.speaker.stop()
                except Exception as exc:
                    logger.warning('Could not stop speaker: %s', exc)
                try:
                    self.audio_tap.stop_tts_stream()
                except Exception:
                    pass

        self._emit({'type': 'voice_enabled', 'enabled': want})
        if not self._is_busy:
            self._set_status(self._resting_status())
        return {
            'ok': True,
            'enabled': want,
            'message': 'Voice Assistant enabled.' if want else 'Voice Assistant disabled.',
        }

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
        self._speak_if_enabled('Audio output switched, Master.')
        return {'ok': True, 'message': f'Output set to {selected}.'}

    def test_voice(self):
        if not self._voice_enabled:
            return {'ok': False, 'message': 'Voice Assistant is turned off.'}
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
                if _user32 is not None:
                    hwnd = _user32.FindWindowW(None, 'S1LF1 — Executive Terminal')
                    if hwnd:
                        _user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                        _user32.SetForegroundWindow(hwnd)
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
            app_cfg = normalize_appearance(self.config.get('appearance'))
            fw, fh = _floating_window_dimensions(app_cfg['floating_companion_size'])
            win = webview.create_window(
                'S1LF1 — Avatar',
                floating_url,
                js_api=self.bridge,
                width=fw,
                height=fh,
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
                _install_transparency_guard(win)

            def _on_closed():
                _release_transparency_guard(win)
                _detach_theme_listener(getattr(win, 'native', None))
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
            _release_transparency_guard(win)
            _detach_theme_listener(getattr(win, 'native', None))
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
            'language': self.config.get('language') or 'auto',
            'languages': [{'id': key, 'label': label} for key, label in LANGUAGE_LABELS.items()],
            'dataDir': DATA_DIR,
            'searchKeys': self._search_key_status(),
            'approvalMode': normalize_approval_mode(self.config.get('approval_mode')),
        }

    def set_approval_mode(self, mode):
        value = str(mode or '').strip().lower()
        if value not in APPROVAL_MODES:
            return {'ok': False, 'message': 'Unknown approval mode.'}
        self.config['approval_mode'] = value
        save_config(self.config)
        return {'ok': True, 'mode': value}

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

        self.agent.reconfigure(
            base_url=endpoint, model=model, provider=provider,
            output_cap=self.config.get('max_output_tokens') or 8192,
            extra_body=self.config.get('extra_body') or {},
        )
        language = str(settings.get('language') or 'auto').strip().lower()
        if language not in LANGUAGE_LABELS:
            language = 'auto'
        self.config['language'] = language
        self.agent.language = language
        save_config(self.config)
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

    def save_language(self, language):
        clean = str(language or 'auto').strip().lower()
        if clean not in LANGUAGE_LABELS:
            return {'ok': False, 'message': 'Invalid language selection.'}
        self.config['language'] = clean
        self.agent.language = clean
        save_config(self.config)
        return {
            'ok': True,
            'message': f'Language saved ({LANGUAGE_LABELS[clean]}).',
            'language': clean,
        }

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

    def _search_key_status(self):
        status = {}
        for provider in SEARCH_PROVIDERS:
            try:
                status[provider] = search_key_status(provider)
            except Exception:
                status[provider] = {'set': False, 'source': ''}
        return status

    def _reset_search_cache(self):
        try:
            from s1lf1.tools.search_backends import clear_cache

            clear_cache()
        except Exception:
            pass

    def save_search_keys(self, keys):
        if not isinstance(keys, dict):
            return {'ok': False, 'message': 'Invalid settings payload.'}
        changed = []
        for provider in SEARCH_PROVIDERS:
            if provider not in keys:
                continue
            value = keys.get(provider)
            if value is None:
                try:
                    clear_search_key(provider)
                except Exception:
                    return {'ok': False, 'message': f'Could not remove the {provider} key.'}
                changed.append(f'{provider} key removed')
                continue
            text = str(value).strip()
            if not text:
                continue
            try:
                where = set_search_key(provider, text)
            except CredentialStoreError:
                return {'ok': False, 'message': f'Could not store the {provider} key.'}
            place = 'Windows Credential Manager' if where == 'keyring' else 'the config file'
            changed.append(f'{provider} key saved to {place}')
        if not changed:
            return {'ok': False, 'message': 'Type a key to save, or use Remove.'}
        self._reset_search_cache()
        return {
            'ok': True,
            'message': '; '.join(changed) + '.',
            'searchKeys': self._search_key_status(),
        }

    def test_search_key(self, provider):
        name = str(provider or '').strip().lower()
        if name not in SEARCH_PROVIDERS:
            return {'ok': False, 'state': 'invalid', 'message': 'Unknown search provider.'}
        from s1lf1.tools.search_backends import test_key

        state, message = test_key(name)
        return {'ok': state == 'valid', 'state': state, 'message': message}

    def get_appearance(self):
        return _appearance_to_camel(self.config.get('appearance'))

    def preview_appearance(self, settings):
        cfg = _appearance_from_camel(settings)
        native_applied = False
        if self._main_window is not None:
            native_applied = _apply_main_window_appearance(self._main_window, cfg)
        if self._floating_window is not None:
            _resize_floating_window(self._floating_window, cfg['floating_companion_size'])
        camel = _appearance_to_camel(cfg)
        self._emit({'type': 'appearance', 'appearance': camel})
        return {
            'ok': True,
            'message': 'Appearance preview updated.',
            'appearance': camel,
            'nativeBackdrop': native_applied,
        }

    def save_appearance(self, settings):
        cfg = _appearance_from_camel(settings)
        self.config['appearance'] = cfg
        save_config(self.config)
        native_applied = False
        if self._main_window is not None:
            native_applied = _apply_main_window_appearance(self._main_window, cfg)
        if self._floating_window is not None:
            _resize_floating_window(self._floating_window, cfg['floating_companion_size'])
        camel = _appearance_to_camel(cfg)
        self._emit({'type': 'appearance', 'appearance': camel})
        return {
            'ok': True,
            'message': 'Appearance saved.',
            'appearance': camel,
            'nativeBackdrop': native_applied,
        }

    def reset_appearance(self):
        return self.save_appearance(DEFAULT_APPEARANCE.copy())

    def scan_apps(self):
        with self._lock:
            if self._scan_busy:
                return {'ok': False, 'message': 'App scan is already running.'}
            self._scan_busy = True
        try:
            summary = app_index.run_scan(deep=False)
            self._speak_if_enabled('App catalog updated, Master.')
            return {'ok': True, 'message': str(summary)}
        except Exception as exc:
            return {'ok': False, 'message': f'Scan failed: {exc}'}
        finally:
            with self._lock:
                self._scan_busy = False

    # ------------------------------------------------------------------
    # Callbacks from ButlerSpeaker / S1LF1VoiceDaemon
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
        script = f'window.__S1LF1Audio && window.__S1LF1Audio({payload});'
        for win in (self._main_window, self._floating_window):
            if win is None:
                continue
            try:
                win.evaluate_js(script)
            except Exception:
                pass

    def _on_status_change(self, status):
        if not self._voice_enabled and status in ('IDLE_LISTENING', 'MIC_MUTED', 'PROCESSING_AUDIO', 'WAKE_TRIGGERED', 'LISTENING_COMMAND'):
            return
        self._set_status(status)

    def _on_audio_meter(self, _rms):
        pass

    def _on_mic_chunk(self, chunk, sample_rate=44100):
        if not self._voice_enabled or self.voice_daemon.is_muted or getattr(self.speaker, 'is_speaking', False):
            return
        self.audio_tap.push_mic_chunk(chunk, sample_rate=sample_rate)

    def _on_tts_pcm_buffer(self, pcm_bytes, sample_rate=44100, channels=1, bits=16):
        if not self._voice_enabled:
            return
        self.audio_tap.stream_tts_pcm(pcm_bytes, sample_rate=sample_rate, channels=channels, bits=bits)

    def _on_speech_state_change(self, is_speaking):
        if is_speaking and self._voice_enabled:
            self._set_status('SPEAKING')
        else:
            self.audio_tap.stop_tts_stream()
            if self._speech_message_id:
                self._emit({'type': 'speech', 'id': self._speech_message_id, 'active': False})
                self._speech_message_id = None
            if not self._is_busy:
                self._set_status(self._resting_status())

    def _on_wake_invoked(self):
        if not self._voice_enabled:
            return
        self._set_status('WAKE_TRIGGERED')

    def _on_voice_command(self, text):
        if not self._voice_enabled:
            return
        if text and str(text).strip():
            self._dispatch_instruction(str(text).strip(), is_voice_command=True)

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def start_background_services(self):
        try:
            from s1lf1.reminders import configure_reminder_runtime
            configure_reminder_runtime(
                speaker_fn=self._speak_reminder_serialized,
                voice_enabled_fn=lambda: bool(self._voice_enabled) and not self._closed,
                start=True,
            )
        except Exception as exc:
            logger.warning('Could not start ReminderScheduler: %s', exc)
        if not self._voice_enabled:
            return
        self.voice_daemon.start()
        if self.agent.configured:
            self._speak_if_enabled("Everything is ready, Master. I’m here for you.")
        else:
            self._speak_if_enabled(
                "Welcome, Master. One moment: I need your AI service details to wake up fully."
            )
        if self._credential_notice:
            self._speak_if_enabled(self._credential_notice)

    def shutdown(self):
        if self._closed:
            return
        self._closed = True
        with self._lock:
            cancel = self._agent_cancel
            self._agent_cancel = None
            self._is_busy = False
            self.task_sequence.next()
            pending_msgs = [dict(m) for m in self._messages if m.get('pending')]
            for msg in self._messages:
                if msg.get('pending'):
                    msg['status'] = 'failed'
                msg.pop('pending', None)
        if cancel is not None:
            cancel.set()
        try:
            self.speaker.stop()
        except Exception:
            pass
        for pm in pending_msgs:
            try:
                self.history.update_message(pm['id'], pm.get('text', ''), status='failed')
            except Exception:
                pass
        try:
            self._policy_engine.approval_manager.cancel_all('application_shutdown')
            self._policy_engine.approval_manager.set_prompt_callback(None)
            self._policy_engine.approval_manager.set_resolved_callback(None)
        except Exception:
            pass
        try:
            cancel_all_reminders()
        except Exception:
            pass
        try:
            from s1lf1.reminders import shutdown_reminder_runtime
            shutdown_reminder_runtime()
        except Exception:
            pass
        self.audio_tap.stop_tts_stream()
        try:
            self._native_win.detach()
        except Exception:
            pass
        _detach_theme_listener(getattr(self._main_window, 'native', None))
        self._close_floating_window()
        try:
            self.voice_daemon.stop()
        except Exception:
            pass
        try:
            from s1lf1.tools.browser import get_browser_manager
            get_browser_manager().shutdown()
        except Exception:
            pass
        try:
            self.agent.close()
        except Exception:
            pass


def _dev_server_url():
    """Return `S1LF1_DEV_URL` when it names a reachable http(s) dev server."""
    if getattr(sys, 'frozen', False):
        return None
    url = (os.environ.get('S1LF1_DEV_URL') or '').strip()
    if not url:
        return None

    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ('http', 'https') or not parsed.netloc:
        raise ValueError(
            f'S1LF1_DEV_URL must be an http:// or https:// URL, got {url!r}.'
        )

    try:
        with urllib.request.urlopen(url, timeout=2):
            pass
    except urllib.error.HTTPError:
        pass  # any HTTP response proves the server is listening
    except (urllib.error.URLError, OSError) as exc:
        raise RuntimeError(
            f'Dev server not reachable at {url}. '
            'Run "npm run dev" inside frontend/ first.'
        ) from exc

    logger.info('Dev mode: loading %s', url)
    return url


def _start_qa_rpc_server(s1lf1_app) -> None:
    """QA-only: start a local JSON-RPC socket server for the test harness.

    Listens on 127.0.0.1:59321.  Only started when S1LF1_QA_MODE=1.
    Supports: ping, inject_approval, eval_js, dispatch_key, get_pending, get_audit.
    """
    import json as _json
    import socket as _socket
    import pathlib as _pathlib

    _QA_PORT = 59_321

    def _handle(conn):
        try:
            data = b''
            while b'\n' not in data:
                chunk = conn.recv(4096)
                if not chunk:
                    break
                data += chunk
            if not data.strip():
                return
            req = _json.loads(data.split(b'\n')[0])
            method = req.get('method', '')
            result: dict = {}

            if method == 'ping':
                result = {'pong': True}

            elif method == 'inject_approval':
                r = s1lf1_app.qa_inject_approval(
                    tool_name=req.get('tool_name', 'run_command'),
                    arguments=req.get('arguments', {'command': 'ipconfig'}),
                )
                result = r

            elif method == 'eval_js':
                win = s1lf1_app._main_window
                if win is not None:
                    try:
                        win.evaluate_js(req.get('js', ''))
                        result = {'ok': True}
                    except Exception as exc:
                        result = {'ok': False, 'error': str(exc)}
                else:
                    result = {'ok': False, 'error': 'no window'}

            elif method == 'dispatch_key':
                key = req.get('key', 'Escape')
                code = req.get('code', key)
                key_code = int(req.get('keyCode', 27))
                ctrl = bool(req.get('ctrlKey', False))
                js = (
                    f"document.dispatchEvent(new KeyboardEvent('keydown', {{"
                    f" key: {_json.dumps(key)}, code: {_json.dumps(code)},"
                    f" keyCode: {key_code}, which: {key_code},"
                    f" ctrlKey: {'true' if ctrl else 'false'},"
                    f" bubbles: true, cancelable: true, composed: true }}) );"
                )
                win = s1lf1_app._main_window
                if win is not None:
                    try:
                        win.evaluate_js(js)
                        result = {'ok': True, 'js': js}
                    except Exception as exc:
                        result = {'ok': False, 'error': str(exc)}
                else:
                    result = {'ok': False, 'error': 'no window'}

            elif method == 'get_pending':
                reqs = s1lf1_app._policy_engine.approval_manager.pending_requests()
                result = {'pending': [r.to_dict() for r in reqs]}

            elif method == 'get_audit':
                audit_path = _pathlib.Path('data/security_audit.jsonl')
                after = float(req.get('after', 0.0))
                tool = req.get('tool_name')
                records = []
                if audit_path.exists():
                    with audit_path.open(encoding='utf-8') as f:
                        for line in f:
                            line = line.strip()
                            if not line:
                                continue
                            try:
                                r = _json.loads(line)
                                if r.get('timestamp', 0) >= after:
                                    if tool is None or r.get('tool_name') == tool:
                                        records.append(r)
                            except Exception:
                                pass
                result = {'records': records, 'latest': records[-1] if records else None}

            else:
                result = {'error': f'unknown method: {method}'}

            conn.sendall((_json.dumps(result) + '\n').encode())
        except Exception as exc:
            try:
                conn.sendall((_json.dumps({'error': str(exc)}) + '\n').encode())
            except Exception:
                pass
        finally:
            conn.close()

    def _serve():
        try:
            srv = _socket.socket(_socket.AF_INET, _socket.SOCK_STREAM)
            srv.setsockopt(_socket.SOL_SOCKET, _socket.SO_REUSEADDR, 1)
            srv.bind(('127.0.0.1', _QA_PORT))
            srv.listen(8)
            srv.settimeout(1.0)
            logger.info('QA RPC server listening on 127.0.0.1:%d', _QA_PORT)
            while True:
                try:
                    conn, _ = srv.accept()
                    threading.Thread(target=_handle, args=(conn,), daemon=True).start()
                except _socket.timeout:
                    continue
                except Exception:
                    break
        except Exception as exc:
            logger.error('QA RPC server failed: %s', exc)

    threading.Thread(target=_serve, daemon=True, name='qa-rpc-server').start()


def run_webview_app(start_voice=True):
    """Launch the primary PyWebView desktop interface."""
    import webview

    dev_url = _dev_server_url()
    if dev_url:
        page = dev_url
    else:
        index_html = os.path.join(resolve_frontend_dist(), 'index.html')
        if not os.path.isfile(index_html):
            raise FileNotFoundError(
                f'Compiled frontend not found at {index_html}. '
                'Run "npm run build" inside frontend/ first.'
            )
        page = index_html

    app = S1LF1WebviewApp(start_voice=start_voice)
    win = webview.create_window(
        'S1LF1 — Executive Terminal',
        page,
        js_api=app.bridge,
        width=1180,
        height=800,
        min_size=(820, 600),
        frameless=False,
        easy_drag=False,
        background_color='#0b0912',
    )
    app._main_window = win

    def _on_main_shown():
        app._native_win.attach(win)
        _apply_main_window_appearance(win, app.config.get('appearance'))
        threading.Thread(target=app.start_background_services, daemon=True).start()
        # QA-only: start the JSON-RPC socket server so the test harness can inject
        # approvals and dispatch synthetic keyboard events without touching the LLM.
        if not getattr(sys, 'frozen', False) and os.environ.get('S1LF1_QA_MODE') == '1':
            _start_qa_rpc_server(app)

    def _on_main_loaded():
        app._native_win.attach(win)
        _apply_main_window_appearance(win, app.config.get('appearance'))

    win.events.shown += _on_main_shown
    win.events.loaded += _on_main_loaded
    win.events.closed += app.shutdown
    webview.start(gui='edgechromium', http_server=True, debug=bool(dev_url))
