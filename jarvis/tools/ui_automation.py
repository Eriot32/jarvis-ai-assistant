"""Windows Desktop UI Automation via native UIAutomationCore.dll (comtypes) + Win32."""

from contextlib import contextmanager
import json
import logging

import comtypes
import comtypes.client
import psutil
import win32con
import win32gui
import win32process

from jarvis.tools.registry import register

logger = logging.getLogger(__name__)


def _schema(name, description, parameters):
    return {
        'type': 'function',
        'function': {
            'name': name,
            'description': description,
            'parameters': parameters,
        },
    }

DEFAULT_MAX_ELEMENTS = 40
DEFAULT_MAX_DEPTH = 6
PRIORITY_TYPES = {
    'Button', 'Edit', 'Document', 'CheckBox', 'RadioButton',
    'ComboBox', 'ListItem', 'MenuItem', 'Menu', 'Window', 'Dialog',
}

_UIA_CONTROL_TYPES = {
    50000: 'Button',
    50001: 'Calendar',
    50002: 'CheckBox',
    50003: 'ComboBox',
    50004: 'Edit',
    50005: 'Hyperlink',
    50006: 'Image',
    50007: 'ListItem',
    50008: 'List',
    50009: 'Menu',
    50010: 'MenuBar',
    50011: 'MenuItem',
    50012: 'ProgressBar',
    50013: 'RadioButton',
    50014: 'ScrollBar',
    50015: 'Slider',
    50016: 'Spinner',
    50017: 'StatusBar',
    50018: 'Tab',
    50019: 'TabItem',
    50020: 'Text',
    50021: 'ToolBar',
    50022: 'ToolTip',
    50023: 'Tree',
    50024: 'TreeItem',
    50025: 'Custom',
    50026: 'Group',
    50027: 'Thumb',
    50028: 'DataGrid',
    50029: 'DataItem',
    50030: 'Document',
    50031: 'SplitButton',
    50032: 'Window',
    50033: 'Pane',
    50034: 'Header',
    50035: 'HeaderItem',
    50036: 'Table',
    50037: 'TitleBar',
    50038: 'Separator',
}


@contextmanager
def _uia_session():
    """Initialize COM on the calling thread and return (uia_mod, IUIAutomation)."""
    comtypes.CoInitialize()
    try:
        uia_mod = comtypes.client.GetModule('UIAutomationCore.dll')
        uia = comtypes.CoCreateInstance(
            uia_mod.CUIAutomation._reg_clsid_,
            interface=uia_mod.IUIAutomation,
        )
        yield uia_mod, uia
    finally:
        comtypes.CoUninitialize()


def _get_foreground_hwnd():
    return int(win32gui.GetForegroundWindow() or 0)


def _is_valid_hwnd(hwnd):
    try:
        return bool(hwnd and win32gui.IsWindow(int(hwnd)))
    except Exception:
        return False


def _is_window_responsive(hwnd, timeout_ms=500):
    try:
        win32gui.SendMessageTimeout(
            int(hwnd), win32con.WM_NULL, 0, 0,
            win32con.SMTO_ABORTIFHUNG, timeout_ms,
        )
        return True
    except Exception:
        return False


def _read_window_info(hwnd):
    hwnd = int(hwnd)
    if not _is_valid_hwnd(hwnd):
        raise ValueError(f'Invalid or disappeared window handle: {hwnd}')
    title = win32gui.GetWindowText(hwnd) or ''
    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    exe_name = ''
    exe_path = ''
    try:
        proc = psutil.Process(pid)
        exe_name = proc.name()
        exe_path = proc.exe()
    except psutil.AccessDenied as exc:
        raise PermissionError(f'Access denied inspecting elevated/protected window (PID {pid})') from exc
    except Exception:
        pass
    left, top, right, bottom = win32gui.GetWindowRect(hwnd)
    return {
        'hwnd': hwnd,
        'title': title,
        'pid': pid,
        'exe_name': exe_name,
        'exe_path': exe_path,
        'visible': bool(win32gui.IsWindowVisible(hwnd)),
        'rect': {
            'left': left, 'top': top, 'right': right, 'bottom': bottom,
            'width': right - left, 'height': bottom - top,
        },
        'responsive': _is_window_responsive(hwnd),
    }


def _element_patterns(uia_mod, el):
    patterns = []
    checks = [
        ('Invoke', 10000),
        ('Selection', 10001),
        ('Value', 10002),
        ('ExpandCollapse', 10005),
        ('SelectionItem', 10010),
        ('Toggle', 10015),
    ]
    for pname, pid in checks:
        try:
            if el.GetCurrentPattern(pid) is not None:
                patterns.append(pname)
        except Exception:
            pass
    return patterns


def _element_to_dict(uia_mod, el):
    ctype_id = int(getattr(el, 'CurrentControlType', 0) or 0)
    ctype = _UIA_CONTROL_TYPES.get(ctype_id, str(ctype_id))
    rect_obj = getattr(el, 'CurrentBoundingRectangle', None)
    rect = {
        'left': int(getattr(rect_obj, 'left', 0)),
        'top': int(getattr(rect_obj, 'top', 0)),
        'right': int(getattr(rect_obj, 'right', 0)),
        'bottom': int(getattr(rect_obj, 'bottom', 0)),
    }
    patterns = _element_patterns(uia_mod, el)
    val = ''
    if 'Value' in patterns:
        try:
            vp = el.GetCurrentPattern(10002).QueryInterface(uia_mod.IUIAutomationValuePattern)
            val = vp.CurrentValue or ''
        except Exception:
            pass
    selected = False
    if 'SelectionItem' in patterns:
        try:
            sp = el.GetCurrentPattern(10010).QueryInterface(uia_mod.IUIAutomationSelectionItemPattern)
            selected = bool(sp.CurrentIsSelected)
        except Exception:
            pass
    return {
        'name': (getattr(el, 'CurrentName', '') or '').strip(),
        'automation_id': (getattr(el, 'CurrentAutomationId', '') or '').strip(),
        'control_type': ctype,
        'rect': rect,
        'enabled': bool(getattr(el, 'CurrentIsEnabled', False)),
        'visible': not bool(getattr(el, 'CurrentIsOffscreen', False)),
        'focused': bool(getattr(el, 'CurrentHasKeyboardFocus', False)),
        'patterns': patterns,
        'value': val,
        'selected': selected,
        '_raw': el,
    }


def _collect_uia_elements(hwnd, max_elements=DEFAULT_MAX_ELEMENTS, max_depth=DEFAULT_MAX_DEPTH):
    results = []
    with _uia_session() as (uia_mod, uia):
        root = uia.ElementFromHandle(int(hwnd))
        if root is None:
            return results
        walker = uia.ControlViewWalker
        stack = [(root, 0)]
        while stack and len(results) < max_elements:
            node, depth = stack.pop(0)
            if depth > 0:
                try:
                    results.append(_element_to_dict(uia_mod, node))
                except Exception:
                    pass
            if depth < max_depth:
                try:
                    child = walker.GetFirstChildElement(node)
                    while child is not None and len(results) + len(stack) < max_elements * 3:
                        stack.append((child, depth + 1))
                        child = walker.GetNextSiblingElement(child)
                except Exception:
                    pass
    return results[:max_elements]


def _find_matching_elements(hwnd, name='', automation_id='', control_type=''):
    elems = _collect_uia_elements(hwnd, max_elements=100, max_depth=8)
    name_l = (name or '').strip().lower()
    aid_l = (automation_id or '').strip().lower()
    ctype_l = (control_type or '').strip().lower()
    matches = []
    for el in elems:
        if aid_l and (el.get('automation_id') or '').lower() != aid_l:
            continue
        if name_l and name_l not in (el.get('name') or '').lower():
            continue
        if ctype_l and (el.get('control_type') or '').lower() != ctype_l:
            continue
        matches.append(el)
    return matches


def _invoke_element(hwnd, elem):
    with _uia_session() as (uia_mod, uia):
        raw = elem.get('_raw')
        if raw is None:
            return False, 'missing_raw_element'
        patterns = elem.get('patterns', [])
        if 'Invoke' in patterns:
            raw.GetCurrentPattern(10000).QueryInterface(uia_mod.IUIAutomationInvokePattern).Invoke()
            return True, 'invoked'
        if 'Toggle' in patterns:
            raw.GetCurrentPattern(10015).QueryInterface(uia_mod.IUIAutomationTogglePattern).Toggle()
            return True, 'toggled'
        if 'ExpandCollapse' in patterns:
            raw.GetCurrentPattern(10005).QueryInterface(uia_mod.IUIAutomationExpandCollapsePattern).Expand()
            return True, 'expanded'
        return False, 'no_invoke_pattern'


def _set_element_value(hwnd, elem, text):
    with _uia_session() as (uia_mod, uia):
        raw = elem.get('_raw')
        if raw is None:
            return False, ''
        vp = raw.GetCurrentPattern(10002).QueryInterface(uia_mod.IUIAutomationValuePattern)
        vp.SetValue(str(text))
        readback = vp.CurrentValue or ''
        return True, readback


def _select_element(hwnd, elem):
    with _uia_session() as (uia_mod, uia):
        raw = elem.get('_raw')
        if raw is None:
            return False, False
        sp = raw.GetCurrentPattern(10010).QueryInterface(uia_mod.IUIAutomationSelectionItemPattern)
        sp.Select()
        return True, bool(sp.CurrentIsSelected)


def _select_matched_element(matches: list[dict], label: str, match_index: int | None = None):
    if not matches:
        return None, ''
    if match_index is not None:
        idx = int(match_index)
        if idx < 0 or idx >= len(matches):
            return None, f'FAILED: match_index {idx} out of range (0..{len(matches) - 1}) for "{label}".'
        return matches[idx], ''
    if len(matches) > 1:
        cands = [
            {'index': i, 'name': m['name'], 'automation_id': m['automation_id'], 'control_type': m['control_type']}
            for i, m in enumerate(matches[:6])
        ]
        return None, f'AMBIGUOUS: Multiple elements matched "{label}": {json.dumps(cands, ensure_ascii=False)}'
    return matches[0], ''


def _verify_target_window(hwnd, expected_pid=None):
    if not _is_valid_hwnd(hwnd):
        return None, f'FAILED: Window handle {hwnd} is invalid or no longer exists.'
    try:
        info = _read_window_info(hwnd)
    except PermissionError as exc:
        return None, f'FAILED: {exc}'
    except Exception as exc:
        return None, f'FAILED: Could not inspect window {hwnd}: {exc}'
    if expected_pid is not None and int(info['pid']) != int(expected_pid):
        return None, (
            f'FAILED: Target PID mismatch (expected {expected_pid}, '
            f'found {info["pid"]} for "{info["title"]}").'
        )
    return info, ''


@register(_schema(
    'get_active_window',
    (
        "Use when asked which desktop window is active. "
        "Don't use when listing all background processes. "
        'EN: "what window is active" ID: "jendela apa yang aktif"'
    ),
    {'type': 'object', 'properties': {}, 'required': []},
))
def get_active_window():
    hwnd = _get_foreground_hwnd()
    if not hwnd:
        return 'FAILED: No active foreground window.'
    info, err = _verify_target_window(hwnd)
    if err:
        return err
    return json.dumps({'untrusted_window_data': info}, ensure_ascii=False)


@register(_schema(
    'inspect_window',
    (
        "Use when inspecting title, PID, rect, or responsiveness of a known HWND. "
        "Don't use when HWND is unknown. "
        'EN: "inspect window 12345" ID: "periksa jendela 12345"'
    ),
    {
        'type': 'object',
        'properties': {'hwnd': {'type': 'integer', 'description': 'Window handle (HWND).'}},
        'required': ['hwnd'],
    },
))
def inspect_window(hwnd):
    info, err = _verify_target_window(hwnd)
    if err:
        return err
    return json.dumps({'untrusted_window_data': info}, ensure_ascii=False)


@register(_schema(
    'inspect_ui_elements',
    (
        "Use when listing accessible buttons, fields, or menus inside a desktop HWND. "
        "Don't use when reading disk files. "
        'EN: "list buttons in Notepad" ID: "lihat tombol di Notepad"'
    ),
    {
        'type': 'object',
        'properties': {
            'hwnd': {'type': 'integer', 'description': 'Target window handle (HWND).'},
            'control_type': {'type': 'string', 'description': 'Optional filter e.g. Button, Edit, MenuItem.'},
            'max_elements': {'type': 'integer', 'description': 'Max elements to return (default 40).'},
        },
        'required': ['hwnd'],
    },
))
def inspect_ui_elements(hwnd, control_type='', max_elements=DEFAULT_MAX_ELEMENTS):
    info, err = _verify_target_window(hwnd)
    if err:
        return err
    limit = max(1, min(int(max_elements or DEFAULT_MAX_ELEMENTS), 100))
    elems = _collect_uia_elements(hwnd, max_elements=limit)
    ctype_l = (control_type or '').strip().lower()
    if ctype_l:
        elems = [e for e in elems if (e.get('control_type') or '').lower() == ctype_l]
    compact = [
        {k: v for k, v in e.items() if k != '_raw'}
        for e in elems[:limit]
    ]
    return json.dumps({'window': info['title'], 'untrusted_elements': compact}, ensure_ascii=False)


@register(_schema(
    'click_ui_element',
    (
        "Use when clicking a named desktop UI button or menu item by HWND. "
        "Don't use when clicking web page elements. "
        'EN: "click Save in Notepad" ID: "klik Save di Notepad"'
    ),
    {
        'type': 'object',
        'properties': {
            'hwnd': {'type': 'integer', 'description': 'Target window handle (HWND).'},
            'name': {'type': 'string', 'description': 'Element name or partial name.'},
            'automation_id': {'type': 'string', 'description': 'Optional AutomationId.'},
            'control_type': {'type': 'string', 'description': 'Optional ControlType.'},
            'match_index': {'type': 'integer', 'description': 'Optional 0-based index after AMBIGUOUS result.'},
            'expected_pid': {'type': 'integer', 'description': 'Optional expected PID.'},
        },
        'required': ['hwnd'],
    },
))
def click_ui_element(hwnd, name='', automation_id='', control_type='', match_index=None, expected_pid=None):
    info, err = _verify_target_window(hwnd, expected_pid=expected_pid)
    if err:
        return err
    matches = _find_matching_elements(hwnd, name=name, automation_id=automation_id, control_type=control_type)
    if not matches:
        return f'FAILED: The requested element "{name or automation_id}" could not be located in "{info["title"]}".'
    target, merr = _select_matched_element(matches, name or automation_id, match_index=match_index)
    if merr:
        return merr
    if not target.get('enabled', False):
        return f'FAILED: Element "{target["name"]}" is disabled.'
    ok, detail = _invoke_element(hwnd, target)
    if not ok:
        return f'FAILED: Could not invoke "{target["name"]}" ({detail}).'
    return f'SUCCESS: Element "{target["name"]}" was invoked ({detail}) in "{info["title"]}".'


@register(_schema(
    'set_ui_text',
    (
        "Use when setting text in a desktop Edit or Document control via UIA. "
        "Don't use when filling web forms. "
        'EN: "write hello in Notepad editor" ID: "tulis halo di editor Notepad"'
    ),
    {
        'type': 'object',
        'properties': {
            'hwnd': {'type': 'integer', 'description': 'Target window handle (HWND).'},
            'text': {'type': 'string', 'description': 'Text to enter.'},
            'name': {'type': 'string', 'description': 'Target element name.'},
            'automation_id': {'type': 'string', 'description': 'Optional AutomationId.'},
            'expected_pid': {'type': 'integer', 'description': 'Optional expected PID.'},
        },
        'required': ['hwnd', 'text'],
    },
))
def set_ui_text(hwnd, text, name='', automation_id='', expected_pid=None):
    info, err = _verify_target_window(hwnd, expected_pid=expected_pid)
    if err:
        return err
    matches = _find_matching_elements(hwnd, name=name, automation_id=automation_id)
    if not matches:
        return f'FAILED: Text field "{name or automation_id}" could not be located in "{info["title"]}".'
    if len(matches) > 1:
        cands = [{'name': m['name'], 'automation_id': m['automation_id'], 'control_type': m['control_type']} for m in matches[:5]]
        return f'AMBIGUOUS: Multiple text fields matched: {json.dumps(cands)}'
    target = matches[0]
    if not target.get('enabled', False):
        return f'FAILED: Text field "{target["name"]}" is disabled.'
    ok, readback = _set_element_value(hwnd, target, text)
    if not ok:
        return f'FAILED: Could not set text on "{target["name"]}".'
    if str(text) in str(readback):
        return f'SUCCESS: Text set and verified in "{target["name"]}" ({len(readback)} chars).'
    return f'NOT VERIFIED: SetValue dispatched on "{target["name"]}", but readback was "{readback}".'


@register(_schema(
    'get_ui_element_value',
    (
        "Use when reading current text or value from a desktop UI control. "
        "Don't use when reading disk files. "
        'EN: "read text in Notepad" ID: "baca teks di Notepad"'
    ),
    {
        'type': 'object',
        'properties': {
            'hwnd': {'type': 'integer', 'description': 'Target window handle (HWND).'},
            'name': {'type': 'string', 'description': 'Target element name.'},
            'automation_id': {'type': 'string', 'description': 'Optional AutomationId.'},
        },
        'required': ['hwnd'],
    },
))
def get_ui_element_value(hwnd, name='', automation_id=''):
    info, err = _verify_target_window(hwnd)
    if err:
        return err
    matches = _find_matching_elements(hwnd, name=name, automation_id=automation_id)
    if not matches:
        return f'FAILED: Element "{name or automation_id}" could not be located in "{info["title"]}".'
    target = matches[0]
    return json.dumps({
        'name': target['name'],
        'control_type': target['control_type'],
        'untrusted_value': target.get('value', ''),
        'selected': target.get('selected', False),
    }, ensure_ascii=False)


@register(_schema(
    'select_ui_element',
    (
        "Use when selecting a desktop list item, combo option, or radio button. "
        "Don't use when clicking normal buttons. "
        'EN: "select Option A" ID: "pilih Option A"'
    ),
    {
        'type': 'object',
        'properties': {
            'hwnd': {'type': 'integer', 'description': 'Target window handle (HWND).'},
            'name': {'type': 'string', 'description': 'Item name.'},
            'automation_id': {'type': 'string', 'description': 'Optional AutomationId.'},
            'expected_pid': {'type': 'integer', 'description': 'Optional expected PID.'},
        },
        'required': ['hwnd'],
    },
))
def select_ui_element(hwnd, name='', automation_id='', expected_pid=None):
    info, err = _verify_target_window(hwnd, expected_pid=expected_pid)
    if err:
        return err
    matches = _find_matching_elements(hwnd, name=name, automation_id=automation_id)
    if not matches:
        return f'FAILED: Item "{name or automation_id}" could not be located in "{info["title"]}".'
    if len(matches) > 1:
        cands = [{'name': m['name'], 'automation_id': m['automation_id'], 'control_type': m['control_type']} for m in matches[:5]]
        return f'AMBIGUOUS: Multiple items matched: {json.dumps(cands)}'
    target = matches[0]
    if not target.get('enabled', False):
        return f'FAILED: Item "{target["name"]}" is disabled.'
    ok, selected = _select_element(hwnd, target)
    if not ok:
        return f'FAILED: Could not select "{target["name"]}".'
    if selected:
        return f'SUCCESS: Item "{target["name"]}" is selected.'
    return f'NOT VERIFIED: Selection dispatched for "{target["name"]}", but selected state is False.'
