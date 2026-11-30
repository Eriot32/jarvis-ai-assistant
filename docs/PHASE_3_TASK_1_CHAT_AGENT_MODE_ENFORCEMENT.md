# Phase 3 / Task 1 — End-to-End Chat & Agent Mode Enforcement

## 1. Original Behavior & Root Cause
- `frontend/src/components/composer.ts` and `frontend/src/services/pywebview-backend.ts` did not pass `store.get().mode` to `send_message`, and `JarvisBridgeAPI.send_message` / `JarvisWebviewApp.send_message` / `Agent.process` did not accept or validate `mode`.

## 2. New Execution Architecture
- **Frontend (`types.ts`, `composer.ts`, `pywebview-backend.ts`, `mock-backend.ts`):** `sendMessage(text, mode)` passes `store.get().mode` (`'chat' | 'agent'`) to `api.send_message(text, mode)`.
- **Bridge (`jarvis/ui/webview_app.py`):** `send_message(text, mode='agent')` validates `mode in ('chat', 'agent')` and forwards `mode` through `_dispatch_instruction` to `self.agent.process(..., mode=mode)`.
- **Agent (`jarvis/agent.py`):** `Agent.process(..., mode='agent')` validates `mode in ('chat', 'agent')` and rejects invalid modes with `ValueError`.

## 3. Modified Files
- `frontend/src/types.ts`
- `frontend/src/components/composer.ts`
- `frontend/src/services/pywebview-backend.ts`
- `frontend/src/services/mock-backend.ts`
- `jarvis/ui/webview_app.py`
- `jarvis/agent.py`
- `tests/test_mode_enforcement.py` (new)
- `docs/PHASE_3_TASK_1_CHAT_AGENT_MODE_ENFORCEMENT.md` (new)

## 4. Remediation: Actual Backend Tool Enforcement
- `jarvis/agent.py` (`JarvisAgent.process`): Forwards `options['mode'] = eff_mode` into `AgentController(self).run(...)`.
- `jarvis/agent_controller.py` (`AgentController.run`):
  - Validates `eff_mode in ('chat', 'agent')` (raising `ValueError` on invalid values).
  - In `chat` mode, passes `tools=None` and `tool_choice='none'` to `_create_chat_completion(...)` so tool schemas are never exposed to the model.
  - Immediately before `execute_tool(fn_name, fn_args)`, blocks execution in `chat` mode and returns `'Tool execution is disabled in Chat mode.'` without calling `execute_tool`.
