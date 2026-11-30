"""Deterministic tests for Phase 4 / Task 1: Windows Desktop UI Automation."""

import unittest
from unittest.mock import MagicMock, patch

from jarvis.security.policy import PolicyEngine, PermissionTier, classify_tool_call
from jarvis.tools.ui_automation import (
    get_active_window,
    inspect_window,
    inspect_ui_elements,
    click_ui_element,
    set_ui_text,
    get_ui_element_value,
    select_ui_element,
)


def _fake_win(hwnd=101, title='Untitled - Notepad', pid=4242, exe='notepad.exe',
              path='C:\\Windows\\System32\\notepad.exe', visible=True,
              rect=(10, 20, 810, 620), responsive=True):
    return {
        'hwnd': hwnd,
        'title': title,
        'pid': pid,
        'exe_name': exe,
        'exe_path': path,
        'visible': visible,
        'rect': {'left': rect[0], 'top': rect[1], 'right': rect[2], 'bottom': rect[3],
                 'width': rect[2] - rect[0], 'height': rect[3] - rect[1]},
        'responsive': responsive,
    }


def _fake_elem(name='Save', automation_id='btn_save', control_type='Button',
               enabled=True, visible=True, focused=False, patterns=('Invoke',),
               value='', selected=False, rect=(50, 50, 120, 80)):
    return {
        'name': name,
        'automation_id': automation_id,
        'control_type': control_type,
        'rect': {'left': rect[0], 'top': rect[1], 'right': rect[2], 'bottom': rect[3]},
        'enabled': enabled,
        'visible': visible,
        'focused': focused,
        'patterns': list(patterns),
        'value': value,
        'selected': selected,
    }


class UIAutomationTests(unittest.TestCase):
    """Covers window inspection, UIA tree, semantic interaction, and security."""

    def test_get_active_window_success(self):
        with patch('jarvis.tools.ui_automation._get_foreground_hwnd', return_value=101), \
             patch('jarvis.tools.ui_automation._is_valid_hwnd', return_value=True), \
             patch('jarvis.tools.ui_automation._read_window_info', return_value=_fake_win()):
            res = get_active_window()
        self.assertIn('Untitled - Notepad', res)
        self.assertIn('101', res)
        self.assertIn('4242', res)

    def test_inspect_window_invalid_handle(self):
        with patch('jarvis.tools.ui_automation._is_valid_hwnd', return_value=False):
            res = inspect_window(hwnd=999999)
        self.assertTrue(res.startswith('FAILED:'))

    def test_inspect_window_disappeared_or_uac_blocked(self):
        with patch('jarvis.tools.ui_automation._is_valid_hwnd', return_value=True), \
             patch('jarvis.tools.ui_automation._read_window_info', side_effect=PermissionError('Access denied (elevated window)')):
            res = inspect_window(hwnd=101)
        self.assertIn('FAILED:', res)
        self.assertIn('elevated', res.lower())

    def test_inspect_ui_elements_filtering_and_limit(self):
        elems = [
            _fake_elem(name='File', control_type='MenuItem'),
            _fake_elem(name='Editor', control_type='Edit', patterns=('Value',)),
            _fake_elem(name='OK', control_type='Button'),
        ]
        with patch('jarvis.tools.ui_automation._is_valid_hwnd', return_value=True), \
             patch('jarvis.tools.ui_automation._read_window_info', return_value=_fake_win()), \
             patch('jarvis.tools.ui_automation._collect_uia_elements', return_value=elems):
            res = inspect_ui_elements(hwnd=101, control_type='Button', max_elements=10)
        self.assertIn('OK', res)
        self.assertNotIn('Editor', res)

    def test_click_ui_element_ambiguous_candidates_returns_list(self):
        elems = [
            _fake_elem(name='Save', automation_id='save_1'),
            _fake_elem(name='Save', automation_id='save_2'),
        ]
        with patch('jarvis.tools.ui_automation._is_valid_hwnd', return_value=True), \
             patch('jarvis.tools.ui_automation._read_window_info', return_value=_fake_win()), \
             patch('jarvis.tools.ui_automation._find_matching_elements', return_value=elems):
            res = click_ui_element(hwnd=101, name='Save')
        self.assertIn('AMBIGUOUS:', res)
        self.assertIn('save_1', res)
        self.assertIn('save_2', res)

    def test_click_ui_element_disabled_refused(self):
        elems = [_fake_elem(name='Submit', enabled=False)]
        with patch('jarvis.tools.ui_automation._is_valid_hwnd', return_value=True), \
             patch('jarvis.tools.ui_automation._read_window_info', return_value=_fake_win()), \
             patch('jarvis.tools.ui_automation._find_matching_elements', return_value=elems):
            res = click_ui_element(hwnd=101, name='Submit')
        self.assertTrue(res.startswith('FAILED:'))
        self.assertIn('disabled', res.lower())

    def test_click_ui_element_missing_or_stale(self):
        with patch('jarvis.tools.ui_automation._is_valid_hwnd', return_value=True), \
             patch('jarvis.tools.ui_automation._read_window_info', return_value=_fake_win()), \
             patch('jarvis.tools.ui_automation._find_matching_elements', return_value=[]):
            res = click_ui_element(hwnd=101, name='NonExistent')
        self.assertTrue(res.startswith('FAILED:'))

    def test_click_ui_element_invoke_success_verified(self):
        elem = _fake_elem(name='Save', patterns=('Invoke',))
        with patch('jarvis.tools.ui_automation._is_valid_hwnd', return_value=True), \
             patch('jarvis.tools.ui_automation._read_window_info', return_value=_fake_win()), \
             patch('jarvis.tools.ui_automation._find_matching_elements', return_value=[elem]), \
             patch('jarvis.tools.ui_automation._invoke_element', return_value=(True, 'verified')):
            res = click_ui_element(hwnd=101, name='Save', expected_pid=4242)
        self.assertTrue(res.startswith('SUCCESS:'))

    def test_click_ui_element_pid_mismatch_blocked(self):
        with patch('jarvis.tools.ui_automation._is_valid_hwnd', return_value=True), \
             patch('jarvis.tools.ui_automation._read_window_info', return_value=_fake_win(pid=9999)):
            res = click_ui_element(hwnd=101, name='Save', expected_pid=4242)
        self.assertTrue(res.startswith('FAILED:'))
        self.assertIn('pid', res.lower())

    def test_set_ui_text_value_pattern_and_verify(self):
        elem = _fake_elem(name='Text Editor', control_type='Edit', patterns=('Value',))
        with patch('jarvis.tools.ui_automation._is_valid_hwnd', return_value=True), \
             patch('jarvis.tools.ui_automation._read_window_info', return_value=_fake_win()), \
             patch('jarvis.tools.ui_automation._find_matching_elements', return_value=[elem]), \
             patch('jarvis.tools.ui_automation._set_element_value', return_value=(True, 'Hello UIA')):
            res = set_ui_text(hwnd=101, text='Hello UIA', name='Text Editor')
        self.assertTrue(res.startswith('SUCCESS:'))

    def test_get_ui_element_value_reads_text(self):
        elem = _fake_elem(name='Text Editor', control_type='Edit', patterns=('Value',), value='Hello UIA')
        with patch('jarvis.tools.ui_automation._is_valid_hwnd', return_value=True), \
             patch('jarvis.tools.ui_automation._read_window_info', return_value=_fake_win()), \
             patch('jarvis.tools.ui_automation._find_matching_elements', return_value=[elem]):
            res = get_ui_element_value(hwnd=101, name='Text Editor')
        self.assertIn('Hello UIA', res)

    def test_select_ui_element_selection_pattern(self):
        elem = _fake_elem(name='Option A', control_type='ListItem', patterns=('SelectionItem',))
        with patch('jarvis.tools.ui_automation._is_valid_hwnd', return_value=True), \
             patch('jarvis.tools.ui_automation._read_window_info', return_value=_fake_win()), \
             patch('jarvis.tools.ui_automation._find_matching_elements', return_value=[elem]), \
             patch('jarvis.tools.ui_automation._select_element', return_value=(True, True)):
            res = select_ui_element(hwnd=101, name='Option A')
        self.assertTrue(res.startswith('SUCCESS:'))

    def test_policy_classification_and_approval_escalation(self):
        self.assertEqual(classify_tool_call('get_active_window', {}).tier, PermissionTier.READ_ONLY)
        self.assertEqual(classify_tool_call('inspect_window', {'hwnd': 101}).tier, PermissionTier.READ_ONLY)
        self.assertEqual(classify_tool_call('inspect_ui_elements', {'hwnd': 101}).tier, PermissionTier.READ_ONLY)
        self.assertEqual(classify_tool_call('get_ui_element_value', {'hwnd': 101, 'name': 'x'}).tier, PermissionTier.READ_ONLY)
        self.assertEqual(classify_tool_call('click_ui_element', {'hwnd': 101, 'name': 'File'}).tier, PermissionTier.REVERSIBLE_ACTION)
        self.assertEqual(classify_tool_call('click_ui_element', {'hwnd': 101, 'name': 'Delete Account'}).tier, PermissionTier.PRIVILEGED_OR_DESTRUCTIVE)
        self.assertEqual(classify_tool_call('click_ui_element', {'hwnd': 101, 'name': 'Submit Payment'}).tier, PermissionTier.PRIVILEGED_OR_DESTRUCTIVE)
