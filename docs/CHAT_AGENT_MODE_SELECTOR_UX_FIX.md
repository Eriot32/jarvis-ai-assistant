# Chat / Agent Mode Selector UX Fix

## Root Cause

1. `frontend/src/state/store.ts` (`AppState`) did not define a `mode` field.
2. `frontend/src/components/composer.ts` read `(store.get() as { mode?: 'chat' | 'agent' }).mode ?? 'agent'`, so it always fell back to `'agent'`.
3. No UI control existed in `composer.ts` (or anywhere else in the frontend) to view or switch between `chat` and `agent` modes.

## Existing Implementation Findings

- `frontend/src/main.ts` mounts a single shared `composer` inside `.center-stack`, used by both Home (`data-view="home"`) and Conversation (`data-view="chat"`).
- `PywebviewBackend.sendMessage(text, mode)` and `jarvis/ui/webview_app.py::send_message(text, mode='agent')` already accept, validate (`'chat'` | `'agent'`), and forward `mode` to `AgentController` / `JarvisAgent.process()`.
- Clicking **New Chat** (`createConversation`) emits `conversation_loaded` with `view: 'home'`, which does not alter `mode` in the store.
- `frontend/src/styles.css` already provided `.seg` and `.seg-btn` segmented control styles.

## Modified Components

| File | Change |
|------|--------|
| `frontend/src/types.ts` | Added `ExecutionMode = 'chat' | 'agent'` |
| `frontend/src/state/store.ts` | Added `mode: ExecutionMode` to `AppState` (default `'agent'`) |
| `frontend/src/components/composer.ts` | Added `[ Chat ] [ Agent ]` segmented radiogroup, mode description, `sr-only` live announcement, keyboard arrow navigation, and direct `store.get().mode` submission |
| `frontend/src/styles.css` | Added `.seg-btn:focus-visible`, `.composer-mode-seg`, `.composer-mode-dot`, and `.composer-mode-desc` |

## UX Decisions

- Placed `[ Chat ] [ Agent ]` in `.composer-left-tools` inside the shared composer footer so it is always visible in both Home and Conversation views, including when the sidebar is collapsed.
- Preserved `'agent'` as the default mode and kept it completely independent of Voice Assistant ON/OFF.
- Used a compact segmented control with an active dot indicator + short description (`Conversation only` vs `Tools & automation enabled`, hidden below `900px` via `.hide-md` to prevent crowding at `800x600`).

## Backend Integration

- `composer.ts` passes `store.get().mode` directly to `backend.sendMessage(text, mode)`.
- `jarvis/ui/webview_app.py::send_message()` validates `eff_mode in ('chat', 'agent')` and rejects invalid modes before dispatching to `JarvisAgent.process(..., mode=eff_mode)`.

## Accessibility

- `role="radiogroup"` (`aria-label="Execution mode"`) with `role="radio"` buttons and `aria-checked`.
- Roving `tabindex` (`0` on active, `-1` on inactive) + Left/Right/Up/Down arrow key switching + Enter/Space activation.
- Visible `:focus-visible` outline (`var(--color-purple-bright)`).
- Non-color active indicator: `.composer-mode-dot` + inset border + `aria-checked="true"`.
- Visually hidden `aria-live="polite"` region announcing mode changes to screen readers.

## Verification Results

- `npm --prefix frontend run build` (`tsc --noEmit && vite build`): **0 errors**.
- `python3 -m unittest tests.test_mode_enforcement tests.test_webview_bridge -v`: **20/20 OK** (includes invalid mode rejection, Chat mode tool blocking, and Agent mode tool exposure).
- Browser QA (`http://127.0.0.1:4173/`):
  - Home (`1280x800`): `.composer-mode-seg` visible, `Agent` active by default, no overlap.
  - Switch to `Chat` & send message (`1280x800`): transitioned to Conversation view with `Chat` preserved and visible.
  - **New Chat**: returned to Home view with `Chat` preserved and visible.
  - Responsive (`800x600`, `1280x800`, `1920x1080`): `segOverlapsRightTools = false`, zero clipping or overflow.

## Manual Windows Test Checklist

Launch `python3 main.py --no-voice`:
1. Open Home and locate `[ Chat ] [ Agent ]` in the composer bar.
2. Click `Agent` and verify active appearance.
3. Click **New Chat** and confirm selector remains visible.
4. Switch back to `Chat`, send an ordinary question, and confirm desktop/tool actions are blocked.
5. Switch to `Agent`, send a tool request, and confirm permitted tools work and Tier 2 approval modal still triggers.
