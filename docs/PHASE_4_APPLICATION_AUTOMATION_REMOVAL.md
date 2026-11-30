# Phase 4 Cleanup — Removal of Windows Application Automation (Task 4)

## Reason for Removal

Phase 4 Task 4 (Intelligent Windows Application Automation) was unreliable during practical desktop use and introduced unnecessary maintenance and testing overhead. It has been cleanly removed prior to beginning Phase 5.

## Files Deleted

- `jarvis/tools/app_automation.py`
- `tests/test_app_automation.py`
- `docs/PHASE_4_TASK_4_APPLICATION_AUTOMATION.md`

## Files Modified

- `jarvis/tools/__init__.py` — removed `app_automation` import.
- `jarvis/security/policy.py` — removed `list_open_windows`, `launch_application_session`, `focus_application_window`, and `close_application_window` from `TOOL_BASE_TIERS` and `classify_tool_call`.
- `Jarvis.spec` — removed `jarvis.tools.app_automation` from `hiddenimports`.
- `jarvis/workflow.py` — removed `launch_application_session` HWND/PID binding capture and added explicit unsupported-capability failure (`FAILED: Unsupported capability — "<tool>" (Windows Application Automation) has been removed.`) if any removed Task 4 tool is invoked in `CrossAppWorkflow`.
- `tests/test_security_policy.py` — updated expected registered tool count from `58` to `54`.
- `tests/test_tool_routing.py` — removed routing eval cases for the 4 removed Task 4 tools.

## Removed Tool Registrations

- `list_open_windows`
- `launch_application_session`
- `focus_application_window`
- `close_application_window`

## Remaining Functionality

- **Phase 4 Task 1:** Windows UI Automation (`jarvis/tools/ui_automation.py`)
- **Phase 4 Task 2:** Playwright Browser Automation (`jarvis/tools/browser.py`)
- **Phase 4 Task 3:** Advanced Reminders (`jarvis/reminders.py`, `jarvis/tools/reminders.py`)
- **Phase 4 Task 5:** Cross-Application Workflow (`jarvis/workflow.py`, `jarvis/tools/workflow.py`)
- **Basic App Launching:** `jarvis/tools/apps.py` (`open_application`, `close_application`)
- **Phase 0 Security:** `jarvis/security/` (`PolicyEngine`, `ApprovalManager`, `AuditLogger`, `PathPolicy`)

## CrossAppWorkflow Compatibility

`CrossAppWorkflow` continues to coordinate browser (`browser_*`), UI Automation (`inspect_ui_elements`, `set_ui_text`, `click_ui_element`, etc.), basic app launching (`open_application`), and filesystem (`write_file`, `read_file`, etc.) steps. Any workflow step referencing one of the removed Task 4 tools fails immediately with a clear unsupported-capability message and skips remaining steps.

## Remaining Limitations

- `$app_hwnd` and `$app_pid` automatic binding capture from `launch_application_session` is no longer available; workflows using UIA tools must pass target window parameters directly.
