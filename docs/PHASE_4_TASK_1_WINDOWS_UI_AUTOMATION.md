# Phase 4 / Task 1: Windows Desktop UI Automation

## 1. Current Automation Limitations
- `jarvis/tools/input_text.py` only locates top-level windows by executable name, forces foreground focus, and types via `SendInput`/clipboard without semantic UI element targeting or UIA verification.
- No active-window inspection or accessibility-tree inspection existed.

## 2. Chosen UI Automation Architecture & Dependency Evaluation
- **Native `UIAutomationCore.dll` via `comtypes` + `pywin32` + `psutil`**: `comtypes` is already installed and works natively on Python 3.14, so no new external dependency (`pywinauto`, `uiautomation`, `pyautogui`) was added.
- Per-call `CoInitialize()` / `CoUninitialize()` in `_uia_session()` ensures thread-safe COM cleanup.
- `jarvis/tools/ui_automation.py` provides bounded tree traversal (`max_elements`, `max_depth`), PID/HWND verification, ambiguous-candidate reporting, and post-action readback verification.

## 3. New Tool Schemas
- `get_active_window`
- `inspect_window(hwnd)`
- `inspect_ui_elements(hwnd, control_type='', max_elements=40)`
- `click_ui_element(hwnd, name='', automation_id='', control_type='', expected_pid=None)`
- `set_ui_text(hwnd, text, name='', automation_id='', expected_pid=None)`
- `get_ui_element_value(hwnd, name='', automation_id='')`
- `select_ui_element(hwnd, name='', automation_id='', expected_pid=None)`

## 4. Permission Classification (`jarvis/security/policy.py`)
- `READ_ONLY` (Tier 0): `get_active_window`, `inspect_window`, `inspect_ui_elements`, `get_ui_element_value`.
- `REVERSIBLE_ACTION` (Tier 1): `click_ui_element`, `set_ui_text`, `select_ui_element` for harmless controls.
- `PRIVILEGED_OR_DESTRUCTIVE` (Tier 2): escalates automatically when target `name` or `automation_id` contains sensitive terms (`send`, `submit`, `delete`, `remove`, `pay`, `purchase`, `confirm`, `password`, `credential`, `uninstall`, `format`).

## 5. Modified & Added Files
- `jarvis/tools/ui_automation.py` (new)
- `jarvis/tools/__init__.py`
- `jarvis/security/policy.py`
- `tests/test_ui_automation.py` (new)
- `docs/PHASE_4_TASK_1_WINDOWS_UI_AUTOMATION.md` (new)

## 6. Live Windows 11 Notepad Verification
- **Target:** `Notepad.exe` (PID `24284`, HWND `330598`, title `"Notepad"`, `responsive: true`).
- **UI Inspection:** `inspect_ui_elements(330598, max_elements=40)` returned 40 elements, including `Text editor` (`control_type: "Document"`, `enabled: True`, `patterns: ['Invoke', 'Selection', 'Value', ...]`).
- **Text Entry & Read-back:** `set_ui_text(330598, 'JARVIS UI Automation Live Test', name='Text editor', expected_pid=24284)` returned `SUCCESS: Text set and verified in "Text editor" (30 chars).` and `get_ui_element_value` confirmed `"untrusted_value": "JARVIS UI Automation Live Test"`.
- **Error Handling:**
  - Invalid HWND (`99999999`): `FAILED: Window handle 99999999 is invalid or no longer exists.`
  - Missing element (`__NON_EXISTENT_BUTTON__`): `FAILED: The requested element "__NON_EXISTENT_BUTTON__" could not be located...`
  - PID mismatch (`24285` vs `24284`): `FAILED: Target PID mismatch (expected 24285, found 24284...)`

## 7. Security Review & Remaining Limitations
- Keyword-based Tier 2 escalation (`send`, `submit`, `delete`, etc.) is a helpful heuristic, but localized/icon-only buttons (e.g. `"OK"`, `"Yes"`, or non-English labels) will not match English keywords and will remain Tier 1 unless explicitly escalated by context.
- Full `python3 main.py` interactive LLM-driven GUI session was not launched in this automated turn; live UIA verification was executed directly against the real Windows 11 Notepad process.
