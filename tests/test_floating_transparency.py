"""Regression tests for the transparent floating companion window."""

import sys
import types
import unittest
from unittest.mock import patch

from s1lf1.ui import webview_app


class _FakeHandle:
    def ToInt32(self):
        return 12345


class _FakeForm:
    def __init__(self):
        self.TransparencyKey = None
        self.BackColor = None
        self.ShowInTaskbar = True
        self.Handle = _FakeHandle()
        self.InvokeRequired = False

    def Refresh(self):
        pass

    def on_system_theme_changed(self, sender, event):
        pass


class _FakePreferenceEvent:
    def __init__(self, subscribers=()):
        self.subscribers = list(subscribers)

    def __iadd__(self, handler):
        self.subscribers.append(handler)
        return self

    def __isub__(self, handler):
        self.subscribers.remove(handler)
        return self


def _patch_system_modules(event, display_event=None):
    system_mod = types.ModuleType('System')
    system_mod.Action = lambda fn: fn
    drawing_mod = types.ModuleType('System.Drawing')
    drawing_mod.Color = types.SimpleNamespace(Empty=object(), Black=object(), Transparent=object())
    win32_mod = types.ModuleType('Microsoft.Win32')
    win32_mod.SystemEvents = types.SimpleNamespace(
        UserPreferenceChanged=event,
        DisplaySettingsChanged=display_event or _FakePreferenceEvent(),
    )
    return {
        'System': system_mod,
        'System.Drawing': drawing_mod,
        'Microsoft': types.ModuleType('Microsoft'),
        'Microsoft.Win32': win32_mod,
    }


class FloatingTransparencyTest(unittest.TestCase):
    def test_detaches_pywebview_theme_listener(self):
        """Toggling Windows preferences must not re-enable the DWM Mica backdrop."""
        form = _FakeForm()
        event = _FakePreferenceEvent(subscribers=[form.on_system_theme_changed])

        with patch.dict(sys.modules, _patch_system_modules(event)):
            win = types.SimpleNamespace(native=form)
            ok = webview_app._apply_transparent_window_style(win)

        self.assertTrue(ok)
        self.assertEqual(event.subscribers, [])

    def test_guard_reapplies_and_releases_all_listeners(self):
        """Display/theme changes re-apply the style and leave no static subscriptions."""
        form = _FakeForm()
        form.Shown = _FakePreferenceEvent()
        form.IsDisposed = False
        preference_event = _FakePreferenceEvent()
        display_event = _FakePreferenceEvent()
        win = types.SimpleNamespace(native=form)

        with patch.dict(
            sys.modules, _patch_system_modules(preference_event, display_event)
        ):
            webview_app._install_transparency_guard(win)
            try:
                self.assertEqual(len(form.Shown.subscribers), 1)
                self.assertEqual(len(preference_event.subscribers), 1)
                self.assertEqual(len(display_event.subscribers), 1)
                form.Shown.subscribers[0](None, None)
            finally:
                webview_app._release_transparency_guard(win)

        self.assertEqual(form.Shown.subscribers, [])
        self.assertEqual(preference_event.subscribers, [])
        self.assertEqual(display_event.subscribers, [])

    def test_detach_theme_listener_accepts_no_form(self):
        webview_app._detach_theme_listener(None)


if __name__ == '__main__':
    unittest.main()
