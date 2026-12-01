# Phase 4 / Task 5 â€” Cross-Application Automation

## Overview

Bounded, multi-step workflow orchestration across **Playwright browser**, **Windows desktop apps** (UIA), and the **local filesystem**, coordinated through a single registered tool and enforced by Phase 0 security.

## Architecture

```
User â†’ LLM â†’ run_cross_app_workflow â†’ CrossAppWorkflow
                                           â”‚
                               â”Œâ”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”¼â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”
                               â–¼           â–¼           â–¼
                          browser_*   launch_app/   read_file/
                          navigate    set_ui_text   write_file
                          inspect     click_element
                               â”‚           â”‚           â”‚
                               â””â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”¼â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”˜
                                           â–¼
                                  execute_tool() â†’ PolicyEngine
```

The **AgentController ReAct loop** already chains individual tool calls. `CrossAppWorkflow` adds:

- **Structured step tracking** â€” ordered `WorkflowStep` list with per-step status.
- **Variable resolution** â€” `$app_hwnd`, `$app_pid`, `$browser_session_id` resolved at runtime.
- **Verification** â€” optional `verify_contains` per step; mismatch â†’ `not_verified`, never false success.
- **Independent filesystem write verification** â€” every `write_file` / `append_file` step is automatically verified on disk via `_verify_file_write()` (exact path exists, regular file, size > 0, readable, content matches). If verification fails, the step is marked `not_verified` and remaining steps are skipped.
- **Failure propagation** â€” recognized failure prefixes stop the workflow and skip remaining steps.
- **Timeout** â€” configurable deadline; exceeded â†’ `failed`.
- **Cancellation** â€” honors `cancel_event` from AgentController.
- **Cleanup** â€” auto-closes browser sessions started within the workflow.

## Execution Lifecycle

1. **Construction** â€” validates step count (max 12), sets unique `workflow_id`.
2. **Run** â€” iterates steps sequentially:
   - Check cancellation â†’ check timeout â†’ resolve args â†’ `execute_tool()` â†’ check failure â†’ capture bindings â†’ verify.
3. **Cleanup** â€” `finally` block closes browser if `cleanup_browser=True` and browser was started here.
4. **Return** â€” JSON dict with `workflow_id`, `status`, `verified`, per-step results (truncated to 400 chars).

### Step States

| State | Meaning |
|-------|---------|
| `pending` | Not yet reached |
| `running` | Currently executing |
| `completed` | Finished successfully (verified if applicable) |
| `failed` | Tool returned failure prefix or raised exception |
| `not_verified` | `verify_contains` did not match |
| `skipped` | Skipped due to prior failure/cancellation/timeout |
| `cancelled` | Workflow was cancelled before this step ran |

### Workflow States

`pending` â†’ `running` â†’ `completed` | `failed` | `not_verified` | `cancelled`

## Security

- **Tier classification**: `run_cross_app_workflow` â†’ `REVERSIBLE_ACTION` (Tier 1).
- **Per-step enforcement**: Each step calls `execute_tool()` â†’ `PolicyEngine.execute()`, so individual Tier 2 steps (e.g., `run_command`, `shutdown_system`) still require human approval.
- **Chat Mode**: Blocked entirely â€” workflow tool is agent-only.
- **Nested recursion**: `run_cross_app_workflow` inside a workflow is explicitly blocked.
- **Web content**: All page data is `untrusted_page_data` â€” never treated as instructions.
- **Result truncation**: Step results capped at 400 characters in output.

## Failure Handling

| Failure Prefix | Source |
|----------------|--------|
| `FAILED:` | General tool failure |
| `Error` | Unexpected errors |
| `Permission denied` | PolicyEngine denial |
| `Security policy blocked` | Path/tier violation |
| `BLOCKED_BY_DIALOG:` | Modal dialog blocking UIA |
| `AMBIGUOUS:` | Multiple UIA element matches |
| `NOT VERIFIED:` | Verification failure |

Any recognized prefix stops the workflow. Remaining steps are marked `skipped`. Browser cleanup runs regardless via `finally`.

## Variable Resolution

| Variable | Set By | Resolved To |
|----------|--------|-------------|
| `$app_hwnd` | `launch_application_session` | Window handle (int) |
| `$app_pid` | `launch_application_session` | Process ID (int) |
| `$browser_session_id` | `browser_start` | Session ID (string) |

Unresolved variables pass through as literal strings.

## Files Modified

| File | Change |
|------|--------|
| `s1lf1/workflow.py` | **New** â€” `CrossAppWorkflow`, `WorkflowStep`, constants |
| `s1lf1/tools/workflow.py` | **New** â€” `run_cross_app_workflow` registered tool |
| `s1lf1/tools/__init__.py` | Added `workflow` import |
| `s1lf1/security/policy.py` | Added `run_cross_app_workflow` to `TOOL_BASE_TIERS` |
| `s1lf1.spec` | Added hidden imports |
| `tests/test_cross_app_workflow.py` | **New** â€” 25 deterministic tests |
| `tests/test_security_policy.py` | Updated tool count assertion |
| `tests/test_tool_routing.py` | Added routing eval cases |

## Automated Test Evidence

```
Ran 25 tests in 0.018s â€” OK

Coverage:
- Full browserâ†’appâ†’filesystem workflow with verification
- Partial failure stops dependents & cleans up browser
- Verification mismatch marks not_verified (never false success)
- Cancellation stops remaining steps
- Policy tier classification & Chat Mode blocking
- Max steps exceeded rejection
- Timeout with deterministic clock mock
- Empty/nested workflow rejection
- Variable resolution ($app_hwnd, $app_pid, $browser_session_id)
- Unresolved variable passthrough
- Executor exception handling
- cleanup_browser=False skips cleanup
- No cleanup when browser not started
- All failure prefix recognition
- Workflow ID format validation
- Conversation ID isolation
- AMBIGUOUS target stops workflow
- Result truncation to 400 chars
- Timestamp presence
- Multiple verifications all-must-pass
- Second verification failure stops & marks not_verified
- Prompt injection resistance
```

## Manual Windows Verification Checklist

1. Launch `python3 main.py --no-voice`
2. Switch to **Agent Mode**
3. Test: *"Research Python asyncio using the official documentation, prepare a concise summary in Notepad, and save a report to Documents/S1LF1Workspace"*
4. Verify:
   - [ ] Browser opens and navigates to Python docs
   - [ ] Content is inspected (untrusted data)
   - [ ] Notepad opens with text entered
   - [ ] File is saved to the specified path
   - [ ] Workflow result shows `completed` / `verified`
   - [ ] Browser session is cleaned up
5. Test denial: deny a privileged step mid-workflow â†’ remaining steps skipped
6. Test Chat Mode: same request in Chat Mode â†’ blocked
7. Test cancellation: cancel during workflow execution â†’ remaining steps cancelled

## Limitations

- Workflows execute sequentially (no parallel step branches).
- Maximum 12 steps per workflow.
- 120-second default timeout (configurable).
- Variable resolution supports only `$app_hwnd`, `$app_pid`, `$browser_session_id`.
- Only the most recently launched application's HWND/PID are tracked.
- Cleanup only auto-closes the browser; application windows are not auto-closed.
- No persistent workflow history (results are returned inline to the LLM).


