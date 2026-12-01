# S1LF1 â€” Responsive Conversation Layout & Native Window Controls Fix

## 1. Root Cause of the Duplicated Window Control Icons

- **Observed Symptom**: In live Windows 11 desktop screenshots (`1187 Ã— 816` Home view and `2048 Ã— 1099` Conversation view), Minimize (`â€”`), Maximize (`â–¡`), and Close (`Ã—`) each showed two slightly offset overlapping icons.
- **Confirmed Root Cause (Win32 / Windows 11 DWM)**:
  - Frontend DOM inspection confirmed there is only **one** `.win-controls` group with **3** `[data-win-action]` elements and **3** `<svg>` icons (no duplicate DOM mounting, no duplicated SVG paths, and no CSS pseudo-elements).
  - Live Win32/DWM probing (`DwmGetWindowAttribute(hwnd, DWMWA_CAPTION_BUTTON_BOUNDS)` + top-right `PrintWindow` pixel capture) proved that because `NativeWindowController.attach()` preserved `WS_SYSMENU` (`0x00080000`) alongside `WS_CAPTION | WS_THICKFRAME | WS_MINIMIZEBOX | WS_MAXIMIZEBOX`, Windows 11 DWM still reserved `DWMWA_CAPTION_BUTTON_BOUNDS = (w - 146, 0, w, 30)` and composite-painted the native Windows 11 Minimize, Maximize, and Close glyphs onto the DWM glass layerâ€”even after `WM_NCCALCSIZE` removed the 31px top title bar and even after calling `SetWindowThemeAttribute(WTA_NONCLIENT, WTNCA_NOSYSMENU)`.
  - Because `WebView2.DefaultBackgroundColor = Color.Transparent` and the dark-glass header are translucent over the DWM Acrylic backdrop, the DWM-rendered native caption glyphs bled straight through behind our custom HTML `.win-btn` SVG icons, offset by ~4â€“6px vertically.

## 2. Root Cause of the Conversation Layout Problem

- **Observed Symptom**: On wide desktop windows (`1920 Ã— 1080` and `2048 Ã— 1099`), the conversation feed and composer were compressed into a narrow left-anchored column while the avatar remained centered across the full workspace, leaving over half of the workspace unused.
- **Confirmed Root Cause (CSS Grid & Container Mismatch)**:
  - `.workspace[data-view="chat"] .center-stack` overrode `.center-stack` with `max-width: none; margin: 0;` and `display: grid` without an explicit `grid-template-columns: minmax(0, 1fr)`.
  - `.chat-col` and `.composer` were capped at `max-width: 792px; justify-self: start;` while `.stage-col` spanned `width: 100%; justify-content: center;` across the unconstrained workspace, detaching the avatar's horizontal center from the conversation and composer column.
  - Message bubbles (`.msg`) were further capped at `max-width: min(80%, 640px)` without `width: fit-content`, and `chat-view.ts` forced `scrollToBottom` whenever `addedNew` was true even when the user had scrolled up to read older messages.

## 3. Modified Files

- `s1lf1/ui/native_window.py` â€” Added `compute_frameless_style()` (preserves `WS_CAPTION | WS_THICKFRAME | WS_MINIMIZEBOX | WS_MAXIMIZEBOX` while clearing `WS_SYSMENU`) and `_suppress_native_caption_drawing()` (`uxtheme.SetWindowThemeAttribute(WTA_NONCLIENT, WTNCA_NODRAWCAPTION | WTNCA_NODRAWICON | WTNCA_NOSYSMENU | WTNCA_NOMIRRORHELP)`).
- `frontend/src/styles.css` â€” Unified `.workspace[data-view="chat"] .center-stack` into a shared responsive container (`grid-template-columns: minmax(0, 1fr); max-width: clamp(920px, 82vw, 1120px); margin: 0 auto;`), stretched `.chat-col` and `.composer` identically to `100%` of that container, set `.msg` to `width: fit-content; max-width: min(84%, 780px);`, and tightened `.win-btn > svg` stroke sizing and alignment (`14Ã—14px`, `stroke-width: 1.65`).
- `frontend/src/components/chat-view.ts` â€” Fixed auto-scroll so new/streaming messages only scroll to the bottom when the user is already near the bottom (`stick || pinnedBottom || convSwitched`), preserving scroll position when reading older messages.
- `tests/test_webview_bridge.py` â€” Added `compute_frameless_style()` assertions verifying `WS_CAPTION | WS_THICKFRAME | WS_MINIMIZEBOX | WS_MAXIMIZEBOX` preservation and `WS_SYSMENU` removal.

## 4. Responsive Layout Improvements

- **Shared Adaptive Container**: `.center-stack` scales fluidly across compact and wide displays up to `1120px` outer width (`1048px` inner content width at `1440Ã—900`, `1920Ã—1080`, and `2048Ã—1099`), centering `.stage-col`, `.chat-col`, and `.composer` on the exact same horizontal axis.
- **Exact Composer & Conversation Alignment**: `.chat-col` and `.composer` share `leftDiff = 0px` and `rightDiff = 0px` across every tested viewport (`800Ã—600` through `2048Ã—1099`).
- **Natural Bubble Proportions**: Assistant messages remain left-aligned (`align-self: flex-start`), user messages remain right-aligned (`align-self: flex-end`), short messages shrink-wrap (`width: fit-content`), and long messages wrap up to `min(84%, 780px)` while code blocks and Markdown tables scroll independently without workspace overflow.
- **Vertical & Scroll Behavior**: `.center-stack` uses `grid-template-rows: auto minmax(0, 1fr) auto` (or `minmax(0, 1fr) auto` in floating-avatar mode) so `.chat-scroll` absorbs all vertical space between the avatar and bottom-anchored composer.

## 5. Native Window Rendering Corrections

- Clearing `WS_SYSMENU` while retaining `WS_CAPTION | WS_THICKFRAME | WS_MINIMIZEBOX | WS_MAXIMIZEBOX` (`style_hex: 0x16c70000`) causes Windows 11 DWM to zero out `DWMWA_CAPTION_BUTTON_BOUNDS` (`(1173, 0, 1173, 30)`, width = `0px`) and paint **zero** native caption glyphs on the DWM backdrop layer.
- All native Windows 11 behaviors remain intact: all 8 resize borders (`HTTOP`, `HTTOPLEFT`, `HTTOPRIGHT`, `HTLEFT`, `HTRIGHT`, `HTBOTTOM`, `HTBOTTOMLEFT`, `HTBOTTOMRIGHT`), native drag (`HTCAPTION`), `HTMAXBUTTON (9)` forwarding on `Chrome_WidgetWin_0`, maximize/restore/minimize animations, DWM Desktop Acrylic presets, and `DWMWCP_ROUND` rounded corners.

## 6. Python Test Results

- `python -m compileall -q s1lf1 tests`: **PASSED** (`exit code 0`).
- `python -m unittest tests.test_webview_bridge -v`: **PASSED** (`13 tests in 0.702s â€” OK`).
- `python -m unittest discover -s tests`: **PASSED** (`503 tests â€” OK`).

## 7. Frontend Build Results

- `cd frontend && npm run build` (`tsc --noEmit && vite build`): **PASSED** (`231 modules transformed`, built in `463ms`, `0` TypeScript or bundler errors).

## 8. Browser QA Metrics & Screenshots

Verified on `http://127.0.0.1:4173/?demo=1` with **0 console errors**:

| Viewport | `.center-stack` Width | `.chat-col` / `.composer` Width | `leftDiff` / `rightDiff` | Avatar Center Diff | Horizontal Overflow | `.win-controls` |
| --- | --- | --- | --- | --- | --- | --- |
| `800 Ã— 600` | `736px` | `704px` / `704px` | `0px` / `0px` | `0px` | `false` | `3` buttons / `3` SVGs |
| `1024 Ã— 768` | `816px` | `758.66px` / `758.66px` | `0px` / `0px` | `0px` | `false` | `3` buttons / `3` SVGs |
| `1280 Ã— 800` | `1049.59px` | `977.94px` / `977.94px` | `0px` / `0px` | `0px` | `false` | `3` buttons / `3` SVGs |
| `1440 Ã— 900` | `1120px` | `1048px` / `1048px` | `0px` / `0px` | `0px` | `false` | `3` buttons / `3` SVGs |
| `1920 Ã— 1080` | `1120px` | `1048px` / `1048px` | `0px` / `0px` | `0px` | `false` | `3` buttons / `3` SVGs |
| `2048 Ã— 1099` | `1120px` | `1048px` / `1048px` | `0px` / `0px` | `0px` | `false` | `3` buttons / `3` SVGs |

- Clicking `[data-win-action="maximize"]` toggled `aria-label` cleanly: `"Maximize window"` -> `"Restore window"` -> `"Maximize window"`.
- Saved artifact screenshots:
  - `responsive_chat_800x600.png`
  - `responsive_chat_1024x768.png`
  - `responsive_chat_1280x800.png`
  - `responsive_chat_1440x900.png`
  - `responsive_chat_1920x1080.png`
  - `responsive_chat_2048x1099.png`
  - `dwm_caption_before_ws_sysmenu.png` / `dwm_caption_after_no_ws_sysmenu.png`

## 9. Actual Native Windows Test Results

Executed live against the real `S1LF1WebviewApp` + compiled `frontend/dist` (`verify_live_native_desktop.py`, exit code `0`):

- `style_hex`: `0x16c70000` (`has_all_frame_styles: True`, `ws_sysmenu_cleared: True`)
- `dwm_caption_button_bounds`: `(1173, 0, 1173, 30)` (`dwm_native_caption_buttons_suppressed: True`)
- All 8 native resize borders: `HTTOP (12)`, `HTTOPLEFT (13)`, `HTTOPRIGHT (14)`, `HTLEFT (10)`, `HTRIGHT (11)`, `HTBOTTOM (15)`, `HTBOTTOMLEFT (16)`, `HTBOTTOMRIGHT (17)` on `BrowserForm`.
- Caption & maximize hit-testing: `HTCAPTION (2)` and `HTMAXBUTTON (9)` on `Chrome_WidgetWin_0`; `HTCLIENT (1)` on minimize button, close button, and body (`Chrome_RenderWidgetHostHWND`).
- Non-blocking async hover sync: `dom_max_hovered_after_enter: True`, `dom_max_hovered_after_leave: False` (no UI-thread deadlock).
- Maximize / Restore cycle: `after_maximize` (`is_zoomed: True`, `top_padding: 0`, `aria-label: "Restore window"`); `after_restore` (`is_zoomed: False`, `top_padding: 4`, `aria-label: "Maximize window"`).
- All 3 DWM presets (`obsidian`, `frosted_aurora`, `midnight_glass`): `nativeBackdrop: True`.

## 10. Remaining Limitations (Manual Desktop Checks)

- Physical cursor hover over the Maximize button (or `Win+Z`) to visually confirm the OS-drawn **Windows 11 Snap Layout flyout popup** requires interactive desktop inspection in `python main.py --no-voice`.
- Clearing `WS_SYSMENU` suppresses the native Win32 caption glyphs painted by DWM; if a right-click system menu on the title bar is ever desired in the future, it can be invoked explicitly via `TrackPopupMenu` on `WM_NCRBUTTONUP` without re-enabling `WS_SYSMENU`.


