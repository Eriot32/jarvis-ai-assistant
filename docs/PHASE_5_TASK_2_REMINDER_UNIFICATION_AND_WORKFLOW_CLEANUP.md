# Phase 5 / Task 2 — Reminder Unification & Workflow Cleanup

**Date:** 2026-11-30  
**Branch:** `feat/ui-update`

---

## 1. Reminder Unification

### Original Problem
`jarvis/tools/system.py` exposed `set_reminder` using an ephemeral in-memory `threading.Timer` (`_ACTIVE_REMINDERS`), while `jarvis/tools/reminders.py` exposed `create_reminder` backed by SQLite (`ReminderStore` + `ReminderScheduler`).

### Final Architecture
- `jarvis/tools/system.py` `_set_reminder(message, seconds)` now routes directly through `jarvis.tools.reminders._get_store().create_reminder(...)` and wakes `_get_scheduler().wake()`.
- `_ACTIVE_REMINDERS` and `threading.Timer` usage in `system.py` have been removed.
- `cancel_all_reminders()` is preserved as a harmless no-op returning `0` for `main.py` and `jarvis/ui/webview_app.py` shutdown compatibility.
- Legacy `set_reminder(message, seconds)` remains compatible by converting `seconds` into `store._now_fn() + timedelta(seconds=delay)`.

---

## 2. Cross-Application Workflow Cleanup

### Removed Bindings
- Removed `self.app_hwnd` and `self.app_pid` from `CrossAppWorkflow.__init__` and its returned result dictionary in `jarvis/workflow.py`.
- Removed `$app_hwnd` and `$app_pid` resolution branches from `CrossAppWorkflow._resolve_args`.
- Added explicit rejection: passing literal `'$app_hwnd'` or `'$app_pid'` in step arguments now fails fast with `FAILED: Unsupported capability: "..." belonged to removed Windows Application Automation.`

### Preserved Capabilities
- `$browser_session_id` resolution and automatic browser cleanup.
- Filesystem `_verify_file_write()` verification.
- PolicyEngine, ApprovalManager, AuditLogger, Chat/Agent mode enforcement, cancellation, and timeout handling.

---

## 3. Files Changed
- `jarvis/tools/system.py`
- `jarvis/workflow.py`
- `tests/test_system.py`
- `tests/test_cross_app_workflow.py`
- `docs/PHASE_5_TASK_2_REMINDER_UNIFICATION_AND_WORKFLOW_CLEANUP.md`

---

## 4. Verification
- `python3 -m compileall -q jarvis tests`: clean (`0` errors).
- Focused suite (`tests.test_system`, `tests.test_reminders`, `tests.test_cross_app_workflow`, `tests.test_tool_routing`, `tests.test_security_policy`): **85/85 OK**.
- Full suite (`python3 -m unittest discover -s tests`): **615/615 OK**.

---

## 5. Manual Windows Verification Checklist
Launch `python3 main.py --no-voice` and verify:
1. Create a reminder for 1 minute in the future (`create_reminder` / natural language).
2. List reminders and confirm it appears in persistent storage.
3. Restart J.A.R.V.I.S. and confirm the reminder remains scheduled and fires.
4. Test legacy `set_reminder` if needed and confirm it persists across restart.
5. Run a browser-based workflow and confirm it succeeds.
6. Run a workflow referencing `launch_application_session` or `$app_hwnd` and confirm it fails clearly with `Unsupported capability`.
