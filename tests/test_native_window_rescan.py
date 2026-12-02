"""Regression tests for WebView2 child HWND rescanning in the native controller."""

import sys
import types
import unittest
from unittest.mock import patch

from s1lf1.ui.native_window import (
    NativeWindowController,
    WM_DESTROY,
    WM_PARENTNOTIFY,
)


class _FakeForm:
    def __init__(self):
        self.IsDisposed = False
        self.calls = []

    def BeginInvoke(self, action):
        self.calls.append(action)


def _patch_action():
    system_mod = types.ModuleType('System')
    system_mod.Action = lambda fn: fn
    return patch.dict(sys.modules, {'System': system_mod})


class NativeWindowRescanTest(unittest.TestCase):
    def test_rescan_is_coalesced(self):
        controller = NativeWindowController()
        form = _FakeForm()
        controller._form = form

        with _patch_action():
            controller._schedule_child_rescan()
            controller._schedule_child_rescan()

        self.assertEqual(len(form.calls), 1)
        self.assertTrue(controller._rescan_pending)
        form.calls[0]()
        self.assertFalse(controller._rescan_pending)

    def test_parent_notify_drops_destroyed_child_and_rescans(self):
        controller = NativeWindowController()
        form = _FakeForm()
        controller._form = form
        controller._call_old_proc = lambda *args: 0
        controller._subclassed_hwnds[555] = (object(), 0)

        with _patch_action():
            controller._handle_top_message(1001, WM_PARENTNOTIFY, WM_DESTROY, 555)

        self.assertNotIn(555, controller._subclassed_hwnds)
        self.assertEqual(len(form.calls), 1)


if __name__ == '__main__':
    unittest.main()
