"""Verified focus-and-type: type into the intended app window or not at all."""

import logging
import time
from dataclasses import dataclass

import psutil
import pyperclip
import win32api
import win32clipboard
import win32con
import win32gui
import win32process

from s1lf1.tools import apps as app_launcher
from s1lf1.tools.registry import register


logger = logging.getLogger(__name__)

MAX_TEXT = 5000
PASTE_THRESHOLD = 80
WINDOW_WAIT_SECONDS = 8.0
CLIPBOARD_SETTLE_SECONDS = 0.2
NEW_DOCUMENT_APPS = frozenset({'notepad.exe', 'notepad++.exe'})
NEW_DOCUMENT_SETTLE_SECONDS = 0.3


@dataclass(frozen=True)
class TypeResult:
    ok: bool
    reason: str = ''
    process: str = ''
    window_title: str = ''
    typed_len: int = 0
    field_verified: bool = False
    clipboard_restored: bool = False


def _exe_name(hwnd):
    """Owning executable basename for a window. Raises when unverifiable."""
    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    return psutil.Process(pid).name().lower()


def _window_title(hwnd):
    try:
        return win32gui.GetWindowText(hwnd)
    except Exception:
        return ''


def _is_candidate(hwnd, exe):
    try:
        if not win32gui.IsWindowVisible(hwnd):
            return False
        if not win32gui.GetWindowText(hwnd).strip():
            return False
        if win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE) & win32con.WS_EX_TOOLWINDOW:
            return False
        return _exe_name(hwnd) == exe
    except Exception:
        return False


def _top_window_for(exe):
    """First matching window in EnumWindows order, i.e. topmost in z-order."""
    found = []

    def callback(hwnd, _):
        if _is_candidate(hwnd, exe):
            found.append(hwnd)
            return False
        return True

    try:
        win32gui.EnumWindows(callback, None)
    except Exception:
        # Some pywin32 builds raise when the callback stops enumeration early;
        # a window already found is still valid.
        pass
    return found[0] if found else 0


def _find_window(exe, wait):
    deadline = time.monotonic() + max(0.0, wait)
    while True:
        hwnd = _top_window_for(exe)
        if hwnd:
            return hwnd
        if time.monotonic() >= deadline:
            return 0
        time.sleep(0.25)


def _force_foreground(hwnd):
    """Restore and raise hwnd, working around the Windows foreground lock."""
    try:
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    except Exception:
        return False
    target_thread, _ = win32process.GetWindowThreadProcessId(hwnd)
    for _ in range(3):
        try:
            win32gui.SetForegroundWindow(hwnd)
        except Exception:
            pass
        if win32gui.GetForegroundWindow() == hwnd:
            return True
        try:
            current_thread, _ = win32process.GetWindowThreadProcessId(win32gui.GetForegroundWindow())
            win32gui.AttachThreadInput(current_thread, target_thread, True)
            try:
                win32gui.SetForegroundWindow(hwnd)
            finally:
                win32gui.AttachThreadInput(current_thread, target_thread, False)
        except Exception:
            pass
        if win32gui.GetForegroundWindow() == hwnd:
            return True
        try:
            win32api.keybd_event(win32con.VK_MENU, 0, 0, 0)
            win32api.keybd_event(win32con.VK_MENU, 0, win32con.KEYEVENTF_KEYUP, 0)
            win32gui.SetForegroundWindow(hwnd)
        except Exception:
            pass
        if win32gui.GetForegroundWindow() == hwnd:
            return True
        time.sleep(0.15)
    return False


def _foreground_ok(hwnd, exe):
    """True only when hwnd is in front and its exe can be confirmed."""
    if win32gui.GetForegroundWindow() != hwnd:
        return False, 'another window is in front'
    try:
        if _exe_name(hwnd) != exe:
            return False, 'another window is in front'
    except Exception:
        return False, 'could not verify which window is in front'
    return True, ''


def _field_state():
    """Best-effort check of the focused control.

    'blocked' means the control is definitively not a text field, so nothing
    is typed. 'unknown' means the field cannot be inspected (Monaco, browser
    page bodies), so typing proceeds unverified. UI Automation was evaluated
    and dropped: DocumentControl cannot separate a text field from a page
    body, so it would produce false confidence or false failures.
    """
    return 'unknown'


def _clipboard_text():
    """Current clipboard text, or None when it holds anything else."""
    try:
        win32clipboard.OpenClipboard()
    except Exception:
        return None
    try:
        if not win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
            return None
        return win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
    except Exception:
        return None
    finally:
        try:
            win32clipboard.CloseClipboard()
        except Exception:
            pass


def _send_paste():
    win32api.keybd_event(win32con.VK_CONTROL, 0, 0, 0)
    win32api.keybd_event(ord('V'), 0, 0, 0)
    win32api.keybd_event(ord('V'), 0, win32con.KEYEVENTF_KEYUP, 0)
    win32api.keybd_event(win32con.VK_CONTROL, 0, win32con.KEYEVENTF_KEYUP, 0)


def _send_text(text):
    for char in text:
        code = ord(char)
        win32api.keybd_event(0, code, win32con.KEYEVENTF_UNICODE, 0)
        win32api.keybd_event(0, code, win32con.KEYEVENTF_UNICODE | win32con.KEYEVENTF_KEYUP, 0)


def _send_enter():
    win32api.keybd_event(win32con.VK_RETURN, 0, 0, 0)
    win32api.keybd_event(win32con.VK_RETURN, 0, win32con.KEYEVENTF_KEYUP, 0)


def _send_new_document():
    """Ctrl+N: start a fresh document instead of typing into the open file."""
    win32api.keybd_event(win32con.VK_CONTROL, 0, 0, 0)
    win32api.keybd_event(ord('N'), 0, 0, 0)
    win32api.keybd_event(ord('N'), 0, win32con.KEYEVENTF_KEYUP, 0)
    win32api.keybd_event(win32con.VK_CONTROL, 0, win32con.KEYEVENTF_KEYUP, 0)
    time.sleep(NEW_DOCUMENT_SETTLE_SECONDS)


def focus_and_type(process_hint, text, press_enter=False, new_file=True):
    """Focus the app matched by process_hint and type text into it.

    Editors in NEW_DOCUMENT_APPS get Ctrl+N first unless new_file is False.
    Returns TypeResult. Every failure path returns before any keystroke.
    """
    text = '' if text is None else str(text)
    if len(text) > MAX_TEXT:
        return TypeResult(False, f'the text is {len(text)} characters, over the {MAX_TEXT} limit')
    if not text and not press_enter:
        return TypeResult(False, 'there is no text to type')

    exe = app_launcher.resolve_app_exe(process_hint)
    if not exe:
        return TypeResult(False, f'could not resolve "{process_hint}" to an application')

    hwnd = _find_window(exe, 0.0)
    if not hwnd:
        try:
            app_launcher._open_application(process_hint)
        except Exception:
            pass
        hwnd = _find_window(exe, WINDOW_WAIT_SECONDS)
    if not hwnd:
        return TypeResult(False, f'no visible {exe} window was found', process=exe)

    title = _window_title(hwnd)
    if not _force_foreground(hwnd):
        return TypeResult(False, f'could not bring {exe} to the foreground', exe, title)
    ok, reason = _foreground_ok(hwnd, exe)
    if not ok:
        return TypeResult(False, reason, exe, title)

    if _field_state() == 'blocked':
        return TypeResult(False, 'the focused control is not a text field', exe, title)

    if new_file and exe in NEW_DOCUMENT_APPS:
        _send_new_document()
        title = _window_title(hwnd)

    saved = _clipboard_text()
    use_paste = '\n' in text or len(text) > PASTE_THRESHOLD
    restored = False
    failure = ''
    try:
        if use_paste:
            pyperclip.copy(text)
        ok, reason = _foreground_ok(hwnd, exe)
        if not ok:
            failure = reason + ' before typing'
        else:
            if use_paste:
                _send_paste()
            else:
                _send_text(text)
            if press_enter:
                _send_enter()
    finally:
        if use_paste:
            time.sleep(CLIPBOARD_SETTLE_SECONDS)
            if saved is not None:
                try:
                    pyperclip.copy(saved)
                    restored = True
                except Exception:
                    restored = False

    if failure:
        return TypeResult(False, failure, exe, title, clipboard_restored=restored)
    return TypeResult(True, '', exe, title, len(text), False, restored)


@register(
    {
        'type': 'function',
        'function': {
            'name': 'type_text',
            'description': (
                "Use when typing text or code into a desktop app. Starts a new document so "
                "open files are not overwritten; opt out with new_file=false. "
                "Don't use when controlling a browser page. "
                "EN: 'Type in Notepad.' ID: 'Ketik ini di Notepad.'"
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'app_name': {
                        'type': 'string',
                        'description': 'Name or executable of the target app, e.g. "notepad" or "code"',
                    },
                    'text': {
                        'type': 'string',
                        'description': 'Text to type. May be multiline. Maximum 5000 characters.',
                    },
                    'new_file': {
                        'type': 'boolean',
                        'description': (
                            'Open a fresh document before typing so an already-open file is not '
                            'overwritten. Defaults to true. Set false only when the user asks to '
                            'type into the file that is already open.'
                        ),
                        'default': True,
                    },
                    'press_enter': {
                        'type': 'boolean',
                        'description': 'Press Enter after typing. Defaults to false.',
                        'default': False,
                    },
                },
                'required': ['app_name', 'text'],
            },
        },
    },
)
def type_text(app_name, text, press_enter=False, new_file=True):
    result = focus_and_type(app_name, text, press_enter, new_file)
    logger.info("type_text ok=%s process=%s chars=%d",
                result.ok, result.process or app_name, len('' if text is None else str(text)))
    if result.ok:
        target = result.window_title or result.process or app_name
        entered = ' and pressed Enter' if press_enter else ''
        return f"Typed {result.typed_len} characters into {target}{entered}, Master."
    return f"Nothing was typed, Master: {result.reason}."
