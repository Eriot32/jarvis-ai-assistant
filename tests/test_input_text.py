"""Tests for the verified focus-and-type tool.

Every Win32 call and clipboard access is mocked; no real window is touched.
"""

import unittest
from unittest.mock import patch

from tests._platform import ensure_winreg_stub

ensure_winreg_stub()

from s1lf1.tools import input_text, get_tool


WINDOW = 5150
SAVED = 'previous clipboard text'


class FocusAndTypeTests(unittest.TestCase):
    def setUp(self):
        self.resolve = self._patch(
            'resolve_app_exe', target=input_text.app_launcher, return_value='notepad.exe')
        self.find = self._patch('_find_window', return_value=WINDOW)
        self.force = self._patch('_force_foreground', return_value=True)
        self.foreground = self._patch('_foreground_ok', return_value=(True, ''))
        self.field = self._patch('_field_state', return_value='unknown')
        self.clip = self._patch('_clipboard_text', return_value=SAVED)
        self.title = self._patch('_window_title', return_value='Untitled - Notepad')
        self.paste = self._patch('_send_paste')
        self.send = self._patch('_send_text')
        self.enter = self._patch('_send_enter')
        self.new_doc = self._patch('_send_new_document')
        self.copy = self._patch('copy', target=input_text.pyperclip)
        self.sleep = self._patch('sleep', target=input_text.time)

    def _patch(self, name, target=input_text, **kwargs):
        patcher = patch.object(target, name, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def test_short_single_line_uses_sendinput(self):
        result = input_text.focus_and_type('notepad', 'hello')

        self.assertTrue(result.ok)
        self.assertEqual(result.typed_len, 5)
        self.assertEqual(result.process, 'notepad.exe')
        self.assertEqual(result.window_title, 'Untitled - Notepad')
        # No UIA dependency: the field is never verified, only never disproven.
        self.assertFalse(result.field_verified)
        self.send.assert_called_once_with('hello')
        self.paste.assert_not_called()
        self.enter.assert_not_called()
        self.copy.assert_not_called()

    def test_multiline_uses_clipboard_paste_and_restores(self):
        text = 'line one\nline two\nline three'

        result = input_text.focus_and_type('notepad', text)

        self.assertTrue(result.ok)
        self.assertEqual(result.typed_len, len(text))
        self.assertTrue(result.clipboard_restored)
        self.paste.assert_called_once()
        self.send.assert_not_called()
        self.assertEqual([call.args[0] for call in self.copy.call_args_list], [text, SAVED])
        self.sleep.assert_called_once_with(input_text.CLIPBOARD_SETTLE_SECONDS)

    def test_long_single_line_pastes_at_threshold(self):
        at_limit = 'a' * input_text.PASTE_THRESHOLD
        over_limit = 'b' * (input_text.PASTE_THRESHOLD + 1)

        input_text.focus_and_type('notepad', at_limit)
        self.send.assert_called_once_with(at_limit)

        self.send.reset_mock()
        input_text.focus_and_type('notepad', over_limit)
        self.paste.assert_called_once()
        self.send.assert_not_called()

    def test_missing_window_after_launch_types_nothing(self):
        self.find.side_effect = [0, 0]
        open_app = self._patch(
            '_open_application', target=input_text.app_launcher, return_value='Opening Notepad')

        result = input_text.focus_and_type('notepad', 'hello')

        self.assertFalse(result.ok)
        self.assertIn('no visible notepad.exe window', result.reason)
        open_app.assert_called_once_with('notepad')
        self.assertEqual(self.find.call_args_list[1].args,
                         ('notepad.exe', input_text.WINDOW_WAIT_SECONDS))
        self.send.assert_not_called()
        self.paste.assert_not_called()
        self.enter.assert_not_called()
        self.copy.assert_not_called()

    def test_launch_then_type(self):
        self.find.side_effect = [0, WINDOW]
        open_app = self._patch(
            '_open_application', target=input_text.app_launcher, return_value='Opening Notepad')

        result = input_text.focus_and_type('notepad', 'hello')

        self.assertTrue(result.ok)
        open_app.assert_called_once_with('notepad')
        self.send.assert_called_once_with('hello')

    def test_editor_starts_a_new_document_by_default(self):
        result = input_text.focus_and_type('notepad', 'hello')

        self.assertTrue(result.ok)
        self.new_doc.assert_called_once_with()
        self.send.assert_called_once_with('hello')

    def test_new_document_can_be_skipped_on_request(self):
        result = input_text.focus_and_type('notepad', 'hello', new_file=False)

        self.assertTrue(result.ok)
        self.new_doc.assert_not_called()
        self.send.assert_called_once_with('hello')

    def test_new_document_only_for_known_editors(self):
        self.resolve.return_value = 'chrome.exe'

        result = input_text.focus_and_type('chrome', 'hello')

        self.assertTrue(result.ok)
        self.new_doc.assert_not_called()
        self.send.assert_called_once_with('hello')

    def test_wrong_foreground_window_types_nothing(self):
        self.foreground.return_value = (False, 'another window is in front')

        result = input_text.focus_and_type('notepad', 'hello')

        self.assertFalse(result.ok)
        self.assertEqual(result.reason, 'another window is in front')
        self.send.assert_not_called()
        self.paste.assert_not_called()
        self.enter.assert_not_called()
        self.copy.assert_not_called()
        self.field.assert_not_called()

    def test_foreground_change_before_paste_types_nothing(self):
        self.foreground.side_effect = [(True, ''), (False, 'another window is in front')]
        text = 'def main():\n    return 1'

        result = input_text.focus_and_type('notepad', text)

        self.assertFalse(result.ok)
        self.assertIn('before typing', result.reason)
        self.paste.assert_not_called()
        self.send.assert_not_called()
        # The clipboard was already overwritten, so it must be put back.
        self.assertTrue(result.clipboard_restored)
        self.assertEqual([call.args[0] for call in self.copy.call_args_list], [text, SAVED])

    def test_unverifiable_process_fails(self):
        self.foreground.return_value = (False, 'could not verify which window is in front')

        result = input_text.focus_and_type('notepad', 'hello')

        self.assertFalse(result.ok)
        self.assertIn('could not verify which window is in front', result.reason)
        self.send.assert_not_called()
        self.force.assert_called_once_with(WINDOW)

    def test_clipboard_restored_when_paste_raises(self):
        self.paste.side_effect = RuntimeError('paste exploded')
        text = 'line one\nline two'

        with self.assertRaises(RuntimeError):
            input_text.focus_and_type('notepad', text)

        self.assertEqual([call.args[0] for call in self.copy.call_args_list], [text, SAVED])
        self.sleep.assert_called_once_with(input_text.CLIPBOARD_SETTLE_SECONDS)

    def test_non_text_clipboard_is_not_restored(self):
        self.clip.return_value = None
        text = 'line one\nline two'

        result = input_text.focus_and_type('notepad', text)

        self.assertTrue(result.ok)
        self.assertFalse(result.clipboard_restored)
        self.copy.assert_called_once_with(text)

    def test_five_thousand_characters_accepted(self):
        text = 'a' * 5000

        result = input_text.focus_and_type('notepad', text)

        self.assertTrue(result.ok)
        self.assertEqual(result.typed_len, 5000)
        self.paste.assert_called_once()

    def test_over_five_thousand_characters_rejected(self):
        result = input_text.focus_and_type('notepad', 'a' * 5001)

        self.assertFalse(result.ok)
        self.assertIn('over the 5000 limit', result.reason)
        self.resolve.assert_not_called()
        self.send.assert_not_called()
        self.paste.assert_not_called()
        self.copy.assert_not_called()

    def test_enter_only_when_requested(self):
        input_text.focus_and_type('notepad', 'hello')
        self.enter.assert_not_called()

        input_text.focus_and_type('notepad', 'hello', press_enter=True)
        self.enter.assert_called_once()

    def test_non_editable_field_blocks_all_keys(self):
        self.field.return_value = 'blocked'

        result = input_text.focus_and_type('notepad', 'hello')

        self.assertFalse(result.ok)
        self.assertIn('not a text field', result.reason)
        self.send.assert_not_called()
        self.paste.assert_not_called()
        self.enter.assert_not_called()
        self.copy.assert_not_called()

    def test_inconclusive_field_still_types_unverified(self):
        self.field.return_value = 'unknown'

        result = input_text.focus_and_type('notepad', 'hello')

        self.assertTrue(result.ok)
        self.assertFalse(result.field_verified)
        self.send.assert_called_once_with('hello')

    def test_unresolvable_app_types_nothing(self):
        self.resolve.return_value = ''

        result = input_text.focus_and_type('nonsense', 'hello')

        self.assertFalse(result.ok)
        self.assertIn('could not resolve', result.reason)
        self.find.assert_not_called()
        self.send.assert_not_called()


class ForegroundCheckTests(unittest.TestCase):
    def test_verified_window_passes(self):
        with patch.object(input_text.win32gui, 'GetForegroundWindow', return_value=WINDOW), \
                patch.object(input_text, '_exe_name', return_value='notepad.exe'):
            self.assertEqual(input_text._foreground_ok(WINDOW, 'notepad.exe'), (True, ''))

    def test_other_window_in_front_fails(self):
        with patch.object(input_text.win32gui, 'GetForegroundWindow', return_value=99), \
                patch.object(input_text, '_exe_name', return_value='notepad.exe'):
            ok, reason = input_text._foreground_ok(WINDOW, 'notepad.exe')

        self.assertFalse(ok)
        self.assertIn('another window is in front', reason)

    def test_unreadable_process_is_unverifiable(self):
        with patch.object(input_text.win32gui, 'GetForegroundWindow', return_value=WINDOW), \
                patch.object(input_text, '_exe_name', side_effect=OSError('denied')):
            ok, reason = input_text._foreground_ok(WINDOW, 'notepad.exe')

        self.assertFalse(ok)
        self.assertIn('could not verify', reason)


class WindowSelectionTests(unittest.TestCase):
    def _candidate(self, visible=True, title='Title', style=0, exe='notepad.exe'):
        with patch.object(input_text.win32gui, 'IsWindowVisible', return_value=visible), \
                patch.object(input_text.win32gui, 'GetWindowText', return_value=title), \
                patch.object(input_text.win32gui, 'GetWindowLong', return_value=style), \
                patch.object(input_text, '_exe_name', return_value=exe):
            return input_text._is_candidate(1, 'notepad.exe')

    def test_candidate_requires_visible_titled_non_tool_matching_exe(self):
        self.assertTrue(self._candidate())
        self.assertFalse(self._candidate(visible=False))
        self.assertFalse(self._candidate(title='   '))
        self.assertFalse(self._candidate(style=input_text.win32con.WS_EX_TOOLWINDOW))
        self.assertFalse(self._candidate(exe='chrome.exe'))

    def test_candidate_survives_unreadable_process(self):
        with patch.object(input_text.win32gui, 'IsWindowVisible', side_effect=OSError('gone')):
            self.assertFalse(input_text._is_candidate(1, 'notepad.exe'))

    def test_top_window_for_returns_topmost_match(self):
        seen = []

        def enumerate_windows(callback, _):
            for hwnd in (11, 22, 33, 44):
                seen.append(hwnd)
                if callback(hwnd, None) is False:
                    return

        with patch.object(input_text.win32gui, 'EnumWindows', side_effect=enumerate_windows), \
                patch.object(input_text, '_is_candidate', side_effect=lambda hwnd, exe: hwnd == 33):
            found = input_text._top_window_for('notepad.exe')

        self.assertEqual(found, 33)
        self.assertEqual(seen, [11, 22, 33])

    def test_top_window_for_keeps_match_when_enumeration_raises(self):
        def enumerate_windows(callback, _):
            callback(33, None)
            raise OSError("EnumWindows failed after a match")

        with patch.object(input_text.win32gui, 'EnumWindows', side_effect=enumerate_windows), \
                patch.object(input_text, '_is_candidate', return_value=True):
            self.assertEqual(input_text._top_window_for('notepad.exe'), 33)


class ToolWrapperTests(unittest.TestCase):
    def _run(self, result):
        with patch.object(input_text, 'focus_and_type', return_value=result):
            return get_tool('type_text').fn(app_name='notepad', text='hello')

    def test_success_message(self):
        message = self._run(input_text.TypeResult(
            True, process='notepad.exe', window_title='Untitled - Notepad', typed_len=5))
        self.assertIn('Typed 5 characters into Untitled - Notepad', message)

    def test_failure_message_says_nothing_was_typed(self):
        message = self._run(input_text.TypeResult(
            False, 'no visible notepad.exe window was found', process='notepad.exe'))
        self.assertIn('Nothing was typed', message)
        self.assertIn('no visible notepad.exe window', message)

    def test_new_file_flag_is_forwarded(self):
        result = input_text.TypeResult(True, process='notepad.exe', typed_len=5)
        with patch.object(input_text, 'focus_and_type', return_value=result) as focus:
            get_tool('type_text').fn(app_name='notepad', text='hello', new_file=False)

        focus.assert_called_once_with('notepad', 'hello', False, False)

    def test_text_is_never_logged(self):
        result = input_text.TypeResult(True, process='notepad.exe', typed_len=15)
        with patch.object(input_text, 'focus_and_type', return_value=result):
            with self.assertLogs('s1lf1.tools.input_text', level='INFO') as logs:
                get_tool('type_text').fn(app_name='notepad', text='secret-code-123')

        output = '\n'.join(logs.output)
        self.assertIn('chars=15', output)
        self.assertNotIn('secret', output)


if __name__ == '__main__':
    unittest.main()
