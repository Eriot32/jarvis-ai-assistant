# S1LF1 â€” Reminder System Diagnostic Report

## A. Executive Summary

When the user asks **"List my reminders."** (or any persistent reminder command such as **"Create a reminderâ€¦"**), S1LF1 hangs indefinitely on **"S1LF1 is thinkingâ€¦"** because of a **confirmed, deterministic self-deadlock on a non-reentrant `threading.Lock()` in `s1lf1/reminders.py` (lines 816â€“834)**.

Specifically:
1. `_SINGLETON_LOCK` is declared as `threading.Lock()` (non-reentrant) at `s1lf1/reminders.py:816`.
2. At application startup, `S1LF1WebviewApp.start_background_services()` (`s1lf1/ui/webview_app.py:1549`) calls `configure_reminder_runtime()` â†’ `get_reminder_scheduler()` (`s1lf1/reminders.py:829`).
3. `get_reminder_scheduler()` acquires `with _SINGLETON_LOCK:` at line `831` andâ€”while holding that non-reentrant lockâ€”calls `get_reminder_store()` on the **same thread** at line `833`.
4. `get_reminder_store()` attempts `with _SINGLETON_LOCK:` at line `823`, **deadlocking the startup background thread forever** while leaving `_SINGLETON_LOCK` permanently locked.
5. Later, when the user sends **"List my reminders."** in Agent Mode, OpenRouter (`nvidia/nemotron-3-ultra-550b-a55b:free`) returns `HTTP 200 OK` with a valid `list_reminders` tool call. `AgentController` dispatches `execute_tool('list_reminders', ...)` â†’ `PolicyEngine.execute()` â†’ `list_reminders()` (`s1lf1/tools/reminders.py:114`) â†’ `_get_store()` â†’ `get_reminder_store()`, which **blocks forever at `with _SINGLETON_LOCK:` (`s1lf1/reminders.py:823`)**.
6. Ordinary non-reminder questions succeed because they return plain text without invoking any function in `s1lf1/reminders.py`, bypassing the permanently locked `_SINGLETON_LOCK`.

---

## B. Registered Reminder Tools

All 8 reminder-related tools are registered in `s1lf1.tools.registry.TOOLS` (53 total tools) and exposed to the LLM whenever `mode == 'agent'`:

| Tool Name | Module & Function | Permission Tier (`policy.py`) | Required Params | Optional Params | LLM Description |
|---|---|---|---|---|---|
| `set_reminder` *(legacy ephemeral)* | `s1lf1/tools/system.py:516` (`_set_reminder`) | `REVERSIBLE_ACTION` (Tier 1) | `message` (`str`), `seconds` (`int`) | â€” | `"Use when asked for a brief ephemeral countdown timer in seconds without saving a reminder. Don't use when setting reminders (use create_reminder). EN: 'Set a 30 second timer.' ID: 'Pasang timer 30 detik.'"` |
| `create_reminder` | `s1lf1/tools/reminders.py:73` (`create_reminder`) | `REVERSIBLE_ACTION` (Tier 1) | `title` (`str`), `when` (`str`) | `description` (`str`), `recurrence` (`str`), `notify_voice` (`bool`) | `"Use when asked to set any reminder (relative delay, specific time, or recurring). Don't use when saving unscheduled notes. EN: \"remind me in 10 minutes\" ID: \"ingatkan saya besok jam 8 pagi\""` |
| `list_reminders` | `s1lf1/tools/reminders.py:114` (`list_reminders`) | `READ_ONLY` (Tier 0) | *(none)* | `status` (`enum`: `pending`, `notified`, `completed`, `cancelled`, `missed`, `all`), `limit` (`int`) | `"Use when listing upcoming, pending, missed, or past scheduled reminders. Don't use when recalling general memory notes. EN: \"list my upcoming reminders\" ID: \"lihat daftar pengingat saya\""` |
| `inspect_reminder` | `s1lf1/tools/reminders.py:139` (`inspect_reminder`) | `READ_ONLY` (Tier 0) | *(none)* | `reminder_id` (`str`), `query` (`str`) | `"Use when inspecting full details and delivery history of one reminder. Don't use when listing all reminders. EN: \"inspect reminder rem_1234abcd\" ID: \"periksa detail pengingat rem_1234abcd\""` |
| `reschedule_reminder` | `s1lf1/tools/reminders.py:165` (`reschedule_reminder`) | `REVERSIBLE_ACTION` (Tier 1) | `when` (`str`) | `reminder_id` (`str`), `query` (`str`) | `"Use when changing the scheduled time or recurrence of an existing reminder. Don't use when creating a brand new reminder. EN: \"move my standup reminder to 10 AM tomorrow\" ID: \"jadwalkan ulang pengingat saya\""` |
| `edit_reminder` | `s1lf1/tools/reminders.py:196` (`edit_reminder`) | `REVERSIBLE_ACTION` (Tier 1) | *(none)* | `reminder_id` (`str`), `query` (`str`), `title` (`str`), `description` (`str`), `recurrence` (`str`) | `"Use when updating the title, description, or recurrence of an existing reminder. Don't use when cancelling a reminder. EN: \"rename reminder rem_1234 to Team Sync\" ID: \"ubah judul pengingat rem_1234\""` |
| `cancel_reminder` | `s1lf1/tools/reminders.py:232` (`cancel_reminder`) | `REVERSIBLE_ACTION` (Tier 1) | *(none)* | `reminder_id` (`str`), `query` (`str`) | `"Use when cancelling a scheduled or recurring reminder so it no longer fires. Don't use when cancelling Windows system shutdown. EN: \"cancel my 8 AM reminder\" ID: \"batalkan pengingat jam 8 saya\""` |
| `complete_reminder` | `s1lf1/tools/reminders.py:258` (`complete_reminder`) | `REVERSIBLE_ACTION` (Tier 1) | *(none)* | `reminder_id` (`str`), `query` (`str`) | `"Use when marking an existing reminder as completed/done. Don't use when creating a reminder. EN: \"mark reminder rem_1234 as completed\" ID: \"tandai pengingat rem_1234 selesai\""` |

---

## C. Execution Trace

Observed trace for the live request **"List my reminders."** sent at `2026-11-25 22:30:05` local (`15:30:05Z`) in running process PID `26976`:

1. **Frontend (`frontend/src/components/composer.ts:56`):** Calls `backend.sendMessage("List my reminders.", "agent")` once (`submitting` & `isGenerating` guards prevent duplicate submission).
2. **Bridge (`s1lf1/ui/webview_app.py:924â€“931`):** Appends Master message (`83dd545c...`, `status='complete'`) and empty s1lf1 placeholder (`b3ec8e8a...`, `status='streaming'`, rendered as `"S1LF1 is thinkingâ€¦"` by `chat-view.ts:12`), then starts `_worker` thread (`webview_app.py:991`).
3. **Agent & Controller (`s1lf1/agent.py:248` â†’ `s1lf1/agent_controller.py:194`):** Calls `_create_chat_completion(..., tools=TOOLS, tool_choice='auto')`.
4. **OpenRouter Provider (`s1lf1/llm/providers/openai_compat.py:116`):** Sends streaming `POST https://openrouter.ai/api/v1/chat/completions` (`model="nvidia/nemotron-3-ultra-550b-a55b:free"`).
   - Logged at `22:30:06,450`: `HTTP/1.1 200 OK`.
   - Inspection of PID `26976` active sockets (`psutil.Process(26976).net_connections()`) confirms **zero open outbound sockets** to OpenRouter â€” the HTTP stream completed cleanly and returned a `list_reminders` `ToolCall`.
5. **Tool Dispatch (`s1lf1/agent_controller.py:305` â†’ `s1lf1/tools/registry.py:106` â†’ `s1lf1/security/policy.py:345`):**
   - `classify_tool_call('list_reminders', ...)` returns `PermissionTier.READ_ONLY` (`auto_allowed`).
   - Note: `PolicyEngine.execute()` writes to `security_audit.jsonl` in its `finally:` block **after** `tool_fn(**clean_args)` returns (`policy.py:345+`), which is why **even `READ_ONLY` tools normally write audit entries**, and why **no audit entry exists when `tool_fn` hangs**.
6. **STOP POINT â€” Deadlock (`s1lf1/tools/reminders.py:115` â†’ `s1lf1/reminders.py:823`):**
   - `list_reminders()` calls `_get_store()` â†’ `get_reminder_store()` â†’ `with _SINGLETON_LOCK:`.
   - `_SINGLETON_LOCK` is already held forever by the startup daemon thread spawned at `22:22:39` (`webview_app.py:1801` â†’ `start_background_services()` â†’ `configure_reminder_runtime()` â†’ `get_reminder_scheduler()` acquiring `_SINGLETON_LOCK` at `reminders.py:831` and re-entering `get_reminder_store()` at `reminders.py:833` â†’ `823`).
   - Execution stops permanently at `s1lf1/reminders.py:823`. Neither the tool result, nor the audit record, nor the second LLM call, nor `_render_resolution()` ever runs.

---

## D. Root Cause Ranking

### 1. Non-Reentrant `_SINGLETON_LOCK` Self-Deadlock in `s1lf1/reminders.py`
- **Finding:** `_SINGLETON_LOCK = threading.Lock()` is acquired in `get_reminder_scheduler()` (`line 831`), which immediately calls `get_reminder_store()` (`line 833`), which tries to acquire `_SINGLETON_LOCK` again on the same thread (`line 823`).
- **Evidence:**
  - Direct code inspection of `s1lf1/reminders.py:816â€“834`.
  - Read-only inspection of `data/S1LF1_memory.db` shows `TABLES: ['conversations', 'sqlite_sequence', 'notes']` (**no `reminders` table created** despite PID `26976` starting at `22:22:39`), proving execution froze at `line 823` right before `line 825` (`_DEFAULT_STORE = ReminderStore()`).
  - `data/chat_history.sqlite3` shows **every** reminder turn (`22:23:16`, `22:24:53`, `22:26:33`, `22:26:44`, `22:30:05`) stuck in `'streaming'` / `'interrupted'`, while the non-reminder prompt at `22:27:09` (`"what fiture that you have rightnowe"`) completed (`status='complete'`, 1,244 chars).
  - Also caused `start_background_services()` (`webview_app.py:1549â€“1558`) to freeze before `self.voice_daemon.start()`, and caused `tests/test_webview_bridge.py` (`shutdown_reminder_runtime` at `reminders.py:852`) to hang whenever `start_background_services()` ran first.
  - Masked in `tests/test_reminders.py:69â€“70` because the unit test patched `_get_store` and `_get_scheduler` directly, bypassing `get_reminder_scheduler()`.
- **Affected file & lines:** `s1lf1/reminders.py:816â€“834` (and `852`).
- **Confidence:** **High** â€” **Confirmed (100%)**.

### 2. Missing Tool-Dispatch & Tool-Completion Logging
- **Finding:** Neither `AgentController.run()` (`s1lf1/agent_controller.py:260â€“310`) nor `execute_tool()` (`s1lf1/tools/registry.py:95â€“109`) emits an `INFO` or `DEBUG` log when the model returns `tool_calls` or before `tool.fn` starts, and `PolicyEngine.execute()` only writes to `security_audit.jsonl` *after* `tool_fn` returns.
- **Evidence:** `data/logs/s1lf1.log` lines `7009â€“7117` show the system prompt and `HTTP/1.1 200 OK`, followed by complete silence when a tool blocks inside `tool_fn`.
- **Affected files & lines:** `s1lf1/agent_controller.py:207, 305`; `s1lf1/tools/registry.py:98â€“106`.
- **Confidence:** **High** â€” **Confirmed** (observability gap, not the cause of the hang).

### 3. OpenRouter Streaming In-Body Error Handling (`stream_complete`)
- **Finding:** `OpenAICompatProvider.parse_response()` calls `_raise_if_in_body_error(raw)` (`s1lf1/llm/providers/openai_compat.py:177, 230`), whereas `stream_complete()` (`lines 116â€“148`) does not check `getattr(chunk, 'error', None)` on SSE chunks and returns `status='empty'` if OpenRouter sends an HTTP-200 in-body provider error mid-stream.
- **Evidence:** Code comparison between `openai_compat.py:116â€“172` and `176â€“247`; at `22:24:54` / `22:25:11` in `s1lf1.log`, a streaming failure fell back to `complete()` 17s later.
- **Affected file & lines:** `s1lf1/llm/providers/openai_compat.py:117â€“146`.
- **Confidence:** **Medium** â€” **Suspected edge case** for free-tier OpenRouter models under load (secondary to Root Cause #1).

---

## E. Database & Scheduler Analysis

- **Database file:** `data/S1LF1_memory.db` (`DEFAULT_REMINDERS_DB` in `s1lf1/reminders.py:21`, shared with `Memory` in `s1lf1/memory.py:8`).
- **Journal mode:** Confirmed `wal` (`PRAGMA journal_mode=WAL`, `busy_timeout=5000` at `s1lf1/reminders.py:424â€“425`).
- **SQLite locking vs Python lock:** SQLite itself is **not** deadlocked (`ReminderStore._lock` at `line 417` is already a reentrant `threading.RLock()`, and transactions in `claim_due_reminders` at `lines 562â€“596` always `commit()` or `rollback()` immediately). The deadlock is strictly the module-level Python `_SINGLETON_LOCK = threading.Lock()` at `s1lf1/reminders.py:816`.
- **Lingering processes observed (read-only):** Multiple older `python.exe` processes (`main.py` PIDs `8444`, `2888`, `26976` and earlier stuck `unittest` runs `19276`, `18920`, `28776`, `14868` blocked on `_SINGLETON_LOCK` during `shutdown()`) are still resident in memory.

---

## F. LLM & Tool Routing Analysis

- **Stage where failure occurs:** **During tool execution** (specifically on the first line of `list_reminders()` / `create_reminder()` when acquiring `_SINGLETON_LOCK`), **not** before tool dispatch.
- **Schema & mode availability:** `list_reminders` has zero required parameters (`'required': []`), valid JSON schema, concise `<40`-word contract, and is included in `TOOLS` in `mode == 'agent'`.
- **Legacy `set_reminder` vs `create_reminder`:** `set_reminder` (`system.py:504`) is scoped to ephemeral countdown timers in seconds (`"Don't use when setting reminders (use create_reminder)"`), and `tests/test_tool_routing.py:281â€“287` covers both `create_reminder` and `list_reminders`.

---

## G. Logging Gaps

From `data/logs/s1lf1.log` and `data/security_audit.jsonl` alone, an operator currently **cannot** see:
1. Whether an `HTTP 200 OK` LLM response contained plain text, `tool_calls` (and which tool names), or an empty payload.
2. When `execute_tool(name, ...)` **starts** executing `tool.fn` vs when it **finishes** (because `AuditLogger.record()` only writes on completion, a deadlocked tool leaves zero trace in both `s1lf1.log` and `security_audit.jsonl`).
3. Meanwhile, `s1lf1.agent_controller:150` and `s1lf1.agent:340` log the entire multi-line `SYSTEM_PROMPT` twice on every single turn, flooding `s1lf1.log` while omitting tool-call lifecycle events.

---

## H. Recommended Minimal Fix

1. **Fix the self-deadlock in `s1lf1/reminders.py:816` (1-line change):**
   - Change `_SINGLETON_LOCK = threading.Lock()` to `_SINGLETON_LOCK = threading.RLock()` (or resolve `store = get_reminder_store()` before acquiring `_SINGLETON_LOCK` in `get_reminder_scheduler()`, or both).
2. **Add lightweight tool lifecycle logging (`s1lf1/agent_controller.py` / `s1lf1/tools/registry.py`):**
   - Log `logger.info('Dispatching tool: %s', name)` before `_POLICY_ENGINE.execute(...)` and `logger.info('Completed tool: %s', name)` after it returns (without logging secret arguments).
3. **(Optional hardening) Check `getattr(chunk, 'error', None)` in `OpenAICompatProvider.stream_complete()` (`s1lf1/llm/providers/openai_compat.py:120`):**
   - Call `self._raise_if_in_body_error(chunk)` inside the stream loop so OpenRouter mid-stream errors cleanly trigger `_try_stream` fallback or surface a truthful `ProviderError`.

---

## I. Minimal Verification Plan

1. **Singleton regression unit test (`tests/test_reminders.py`):**
   - Add a test that calls the **unpatched** `configure_reminder_runtime(start=True)` followed by `list_reminders()` and `shutdown_reminder_runtime()` (pointing `DEFAULT_REMINDERS_DB` at a temp file) with a 2-second timeout to prove `get_reminder_scheduler()` â†’ `get_reminder_store()` never deadlocks.
2. **Bridge lifecycle regression (`tests/test_webview_bridge.py`):**
   - Run `python3 -m unittest tests.test_reminders tests.test_webview_bridge -v` and confirm all tests finish in <5 seconds without hanging in `shutdown()`.
3. **Live smoke check (`python3 main.py --no-voice`):**
   - Restart `main.py` cleanly, confirm `reminders` table exists in `data/S1LF1_memory.db`, send `"List my reminders."` in Agent Mode, and confirm an immediate assistant reply is rendered and `list_reminders` appears in `data/security_audit.jsonl`.



