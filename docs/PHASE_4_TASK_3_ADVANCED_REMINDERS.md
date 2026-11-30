# Phase 4 / Task 3: Advanced Reminder, Scheduling & Notification System

## 1. Existing Reminder Defects (`jarvis/tools/system.py`)
1. **In-memory only:** Legacy `set_reminder` used `threading.Timer` (`_ACTIVE_REMINDERS`) with zero disk persistence; closing or restarting J.A.R.V.I.S. silently lost all pending reminders.
2. **24-hour relative-seconds limit:** Could not express calendar times (`"tomorrow at 8 AM"`, `"next Friday at 9 AM"`), recurring schedules (`"every Monday at 9 AM"`, `"first day of every month at 9 AM"`), or explicit timezones.
3. **No lifecycle management:** No listing, inspection, rescheduling, editing, completion, or per-ID cancellation.
4. **Blocking modal notification & no TTS integration:** Called `MessageBoxW` directly on timer threads without recording delivery outcomes and never announced reminders via `ButlerSpeaker`.

Legacy `set_reminder` is preserved intact for backward compatibility with existing short-timer callers and `ReminderSecurityTests`.

## 2. SQLite Reminder Data Model (`jarvis/reminders.py`)
Stored inside `data/jarvis_memory.db` (`WAL` journal mode, `busy_timeout=5000`, thread-safe `RLock`, and `BEGIN IMMEDIATE` atomic claim transactions) to avoid database proliferation:
- **`reminders` table:** `id` (`rem_<8hex>`), `title`, `description`, `scheduled_ts`, `next_due_ts`, `timezone`, `recurrence`, `status` (`pending`, `notified`, `completed`, `cancelled`, `missed`), `created_ts`, `updated_ts`, `last_notified_ts`, `notified_for_due_ts` (idempotency guard), `notify_desktop`, `notify_voice`.
- **`reminder_deliveries` table:** `id`, `reminder_id`, `due_ts`, `attempted_ts`, `channel` (`windows_notification`, `voice_tts`, `ui_event`), `outcome` (`accepted`, `failed`, `skipped_disabled`), `detail`.
- Titles and descriptions pass through `redact_text` so secrets/API keys are never stored in reminder records.

## 3. Natural-Language & Timezone Strategy (`parse_schedule_input`)
- Resolves all relative expressions against timezone-aware local system time (`datetime.now().astimezone()`).
- Supports ISO-8601 timestamps (with automatic timezone conversion to local time), relative delays (`"in 30 minutes"`, `"in two hours"`, `"30 menit lagi"`), day+time (`"tomorrow at 8 AM"`, `"today at 17:30"`, `"besok jam 8 pagi"`), named weekdays (`"next Friday at 9 AM"`), and recurring rules (`"every day at 8 AM"`, `"every Monday at 9 AM"`, `"on the first day of every month at 9 AM"`).
- **Strict validation:** Rejects invalid calendar dates (`2026-02-30`), rejects timestamps in the past, and rejects ambiguous date-only requests without a time of day (`"next Friday"`) instead of inventing a time.

## 4. Background Scheduler, Sleep/Resume & Recovery (`ReminderScheduler`)
- Single daemon thread (`JarvisReminderScheduler`) sleeping on `threading.Event.wait(1.0)` with instant wakeup on `wake()` and clean join on `stop()` / `JarvisWebviewApp.shutdown()` / `atexit`.
- **Atomic idempotent claiming (`claim_due_reminders`):** Claims due rows inside `BEGIN IMMEDIATE`, recording `notified_for_due_ts = due_ts` before releasing the lock so concurrent ticks, clock adjustments, or sleep/resume bursts never double-fire.
- **Missed-reminder recovery (`MISSED_GRACE_SECONDS = 300`):**
  - One-shot reminders overdue by >5 minutes transition to `status = 'missed'` and emit a single `"J.A.R.V.I.S. Missed Reminder"` notice.
  - Recurring reminders overdue across downtime/sleep advance `next_due_ts` strictly past `now` in one calculation (`compute_next_occurrence`), preventing notification storms on resume.

## 5. Windows Notifications & Voice Announcements
- **`WindowsBalloonNotifier`:** Uses pure Win32 `win32gui.Shell_NotifyIcon` (`NIM_ADD` / `NIM_MODIFY` with `NIF_INFO`) on a lightweight hidden Win32 window — zero PowerShell/shell execution, non-blocking even when J.A.R.V.I.S. is minimized or hidden, and records truthful `accepted` (`accepted_by_shell_notify_icon`) vs `failed` outcomes in `reminder_deliveries`.
- **Voice Announcements (`JarvisWebviewApp._speak_reminder_serialized`):** Serialized via `ReminderScheduler._voice_lock` + speaker busy-wait so simultaneous reminders never overlap active speech, independent of microphone mute/activity, respecting `--no-voice` / `voice_enabled`, and recording `skipped_disabled` or `failed` cleanly if TTS is off or unavailable.

## 6. Registered Tools & Security Classifications (53 Total Tools)
- `READ_ONLY` (Tier 0):
  - `list_reminders(status='pending', limit=20)`
  - `inspect_reminder(reminder_id='', query='')`
- `REVERSIBLE_ACTION` (Tier 1):
  - `create_reminder(title, when, description='', recurrence='', notify_voice=True)`
  - `reschedule_reminder(when, reminder_id='', query='')`
  - `edit_reminder(reminder_id='', query='', title='', description=None, recurrence=None)`
  - `cancel_reminder(reminder_id='', query='')`
  - `complete_reminder(reminder_id='', query='')`
- Ambiguous `query` matches return candidate lists (`AMBIGUOUS: ...`) instead of guessing; Chat Mode blocks tool execution while Agent Mode enforces `PolicyEngine` + `AuditLogger`.

## 7. Modified & Added Files
- `jarvis/reminders.py` (new — persistent SQLite store, natural-language parser, `ReminderScheduler`, `WindowsBalloonNotifier` with `Shell_NotifyIcon` + non-blocking `MessageBoxTimeoutW` fallback, and reentrant `_SINGLETON_LOCK = threading.RLock()`)
- `jarvis/tools/reminders.py` (new — 7 persistent reminder tools)
- `jarvis/tools/system.py` (scoped legacy `set_reminder` description to brief ephemeral countdown timers so natural-language reminders route to `create_reminder`)
- `jarvis/tools/registry.py` (added safe `Tool dispatch started` / `Tool execution completed` / `Tool execution failed` logging)
- `jarvis/agent_controller.py` (downgraded duplicate per-turn system-prompt log from `INFO` to `DEBUG`)
- `jarvis/llm/providers/openai_compat.py` (added `_raise_if_in_body_error(chunk)` check in `stream_complete()`)
- `jarvis/tools/__init__.py`
- `jarvis/security/policy.py`
- `jarvis/ui/webview_app.py`
- `Jarvis.spec`
- `tests/test_reminders.py` (new — 6 test suites including `SingletonDeadlockRegressionTests`)
- `tests/test_streaming.py` (added `test_openai_compat_stream_complete_raises_on_in_body_error_chunk`)
- `tests/test_security_policy.py`
- `tests/test_tool_routing.py`
- `docs/REMINDER_SYSTEM_DIAGNOSTIC_REPORT.md` (new)
- `docs/PHASE_4_TASK_3_ADVANCED_REMINDERS.md` (new)

## 8. Deadlock Root Cause, Fix & Verification Evidence
- **Deadlock Root Cause & Fix:** `_SINGLETON_LOCK` in `jarvis/reminders.py` was originally a non-reentrant `threading.Lock()`. When `start_background_services()` called `configure_reminder_runtime()` → `get_reminder_scheduler()`, it acquired `_SINGLETON_LOCK` and called `get_reminder_store()` on the same thread, deadlocking permanently before `ReminderStore()` could initialize. Changing `_SINGLETON_LOCK` to `threading.RLock()` eliminated the deadlock completely.
- **Automated Test Results:**
  - `python3 -m compileall -q jarvis tests`: **PASSED** (exit 0).
  - `python3 -m unittest tests.test_reminders -v`: **6/6 passed** (including `SingletonDeadlockRegressionTests` verifying unpatched `configure_reminder_runtime(start=True)` → `list_reminders()` → `shutdown_reminder_runtime()` twice under a 2.0s timeout).
  - `python3 -m unittest tests.test_webview_bridge -v`: **17/17 passed** (~0.8s, zero shutdown hangs).
  - `python3 -m unittest tests.test_streaming -v`: **5/5 passed** (including OpenRouter HTTP-200 in-body stream error handling).
  - `python3 -m unittest discover -s tests`: **580/580 passed (`OK`)**.
- **Live Windows 11 Desktop Verification (`python3 main.py --no-voice`):**
  1. Scheduler initialized in 1ms (`Reminder scheduler initialization started.` → `Reminder scheduler initialization completed.`).
  2. Confirmed `reminders` and `reminder_deliveries` tables created in `data/jarvis_memory.db`.
  3. Sent `"List my reminders."` in Agent Mode through the live WebView2 bridge to OpenRouter (`nvidia/nemotron-3-ultra-550b-a55b:free`): `list_reminders` dispatched and completed in 1ms (`audit` recorded `READ_ONLY`, `auto_allowed`), and J.A.R.V.I.S. replied `"You don't have any reminders set up right now.  (4.8s)"`.
  4. Created a 1-minute live reminder (`rem_faabef7e`, due `2026-11-25 23:02:13 SE Asia Standard Time`), minimized the main window, and verified live delivery: `status = 'notified'`, `deliveries = [('windows_notification', 'accepted', 'accepted_by_messagebox_timeout'), ('voice_tts', 'skipped_disabled', '')]`.
  5. Closed the window via `window_close()` and verified clean process exit (`exit code 0`).

## 9. Remaining Limitations
- Win32 notification APIs (`Shell_NotifyIcon` and `MessageBoxTimeoutW` fallback) confirm OS API acceptance (`accepted_by_shell_notify_icon` / `accepted_by_messagebox_timeout`), not physical user-eye visibility if Windows Focus Assist / Do Not Disturb suppresses popups.
- Reminders fire only while the J.A.R.V.I.S. process is running (if the app is closed across a due timestamp, `ReminderScheduler` recovers and delivers a consolidated `"Missed Reminder"` notice on next launch).

