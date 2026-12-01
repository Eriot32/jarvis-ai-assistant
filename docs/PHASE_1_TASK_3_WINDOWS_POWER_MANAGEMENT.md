# Phase 1 / Task 3 â€” Reliable Windows Power Management

## 1. Confirmed Root Cause
- **Lock/Sleep:** Used `_lock_workstation()` (ctypes `LockWorkStation`) and `_suspend_system()` (ctypes `SetSuspendState`) but returned misleading messages (`"Workstation locked, Master."`) without distinguishing SUCCESS/FAILED prefixes.
- **Shutdown/Restart:** Hardcoded `/t 5` delay with the response `"System will proceed to {act} in 5 seconds"` regardless of whether the user requested a different delay. No cancellation support.
- **No `cancel` action:** Users could not abort a scheduled shutdown/restart.
- **Error messages:** Used `"Error: ..."` prefix inconsistent with the new `SUCCESS:`/`FAILED:` convention.

## 2. Previous vs. New Implementation
| Feature | Previous | New |
|---|---|---|
| Lock | `_lock_workstation()` â†’ `"Workstation locked"` | `_lock_workstation()` â†’ `SUCCESS: Windows accepted the lock request.` / `FAILED:` |
| Sleep | `_suspend_system()` â†’ `"System entering sleep mode"` | `_suspend_system()` â†’ `SUCCESS: Windows accepted the sleep request.` / `FAILED:` |
| Shutdown | `shutdown /s /t 5` hardcoded | `shutdown /s /t {delay_seconds}` with validated 0â€“86400 range |
| Restart | `shutdown /r /t 5` hardcoded | `shutdown /r /t {delay_seconds}` with validated range |
| Cancel | âŒ Not supported | `shutdown /a` â†’ `SUCCESS: Scheduled shutdown/restart cancelled.` / `FAILED:` |
| Delay | Hardcoded 5s | Configurable `delay_seconds` parameter (default 5, range 0â€“86400) |

## 3. Windows API Approach
- **Lock:** `ctypes.windll.user32.LockWorkStation()` â€” returns `BOOL`.
- **Sleep:** `ctypes.windll.powrprof.SetSuspendState(0, 0, 0)` â€” `bHibernate=0` to avoid accidental hibernation.
- **Shutdown/Restart:** `shutdown.exe /s|/r /t N` via `subprocess.run()` with `CREATE_NO_WINDOW` and exit-code verification.
- **Cancel:** `shutdown.exe /a` via `subprocess.run()`.

## 4. Permission Requirements
All five actions (`lock`, `sleep`, `shutdown`, `restart`, `cancel`) remain `PermissionTier.PRIVILEGED_OR_DESTRUCTIVE` (Tier 2), requiring explicit user approval via the Phase 0 `ApprovalManager`.

## 5. Safe API Availability (Verified on This Machine)
- `LockWorkStation`: âœ… Available
- `SetSuspendState`: âœ… Available
- `shutdown.exe`: âœ… `C:\WINDOWS\system32\shutdown.EXE`

## 6. Test Results
- `python3 -m unittest tests.test_system tests.test_tool_routing -v`: **Ran 25 tests in 0.315s OK**
- `python3 -m compileall -q s1lf1 tests`: exit 0

## 7. Live Verification Limitations
No actual lock, sleep, shutdown, or restart was executed during this task. These are destructive operations requiring explicit user authorization for live testing.

## 8. Modified Files
- `s1lf1/tools/system.py` â€” Updated `shutdown_system` schema and implementation
- `tests/test_system.py` â€” Added `WindowsPowerManagementTests`, fixed old `"locked"` assertion
- `docs/PHASE_1_TASK_3_WINDOWS_POWER_MANAGEMENT.md` (new)

