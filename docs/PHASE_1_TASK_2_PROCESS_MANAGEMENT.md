# Phase 1 / Task 2 â€” Windows Process Management Reliability

## 1. Root Cause
- `manage_process(action="list")` did not support filtering by `target`, pagination (`limit`/`offset`), RSS memory in MB, or executable path (`exe`).
- `manage_process(action="kill")` terminated **all** processes matching a name in a loop instead of refusing ambiguous multi-process matches, did not verify `create_time()` against PID reuse, and did not check `psutil.wait_procs()`'s `(gone, alive)` return value.

## 2. Old vs. New Implementation
- **Old:** `list` / `kill` only; `kill` by name terminated all matching instances; no `create_time()` check; no `wait_procs()` verification.
- **New:** `list`, `inspect`, and `kill` with `target`, `limit`, `offset`; `list`/`inspect` are Tier 0 `READ_ONLY`, `kill` remains Tier 2 `PRIVILEGED_OR_DESTRUCTIVE`; `kill` refuses ambiguous name matches, checks `create_time()` immediately before `terminate()`, and verifies exit via `psutil.wait_procs()`.

## 3. Live Windows Verification
- `execute_tool('manage_process', {'action': 'list', 'limit': 5})`: **662.43 ms**, returned `Showing 1-5 of 276 process(es)` including `0.0%` CPU idle processes.
- Temporary harmless `python.exe` (PID 26400) spawned by test:
  - `inspect` returned `26400 python.exe 0.0% 0.1% 10.8 MB`.
  - `_manage_process('kill', target='26400')` returned `SUCCESS: Process python.exe (PID 26400) terminated.`

## 4. Modified Files
- `s1lf1/tools/system.py`
- `s1lf1/security/policy.py`
- `tests/test_system.py`
- `docs/PHASE_1_TASK_2_PROCESS_MANAGEMENT.md` (new)

