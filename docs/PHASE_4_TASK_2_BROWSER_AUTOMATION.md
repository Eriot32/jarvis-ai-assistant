# Phase 4 / Task 2: Intelligent Browser Automation Using Playwright

## 1. Initial Architecture & Dependency Evaluation
- **Existing Web Tools Preserved:** `search_web` and `read_url` (`jarvis/tools/web.py`) remain untouched for fast HTTP/SSRF-pinned static retrieval, and `open_url` (`jarvis/tools/apps.py`) remains untouched for opening links in the user's everyday browser.
- **Python 3.14 & Browser Evaluation:**
  - `playwright==1.65.2` and `greenlet==3.5.6` install and run natively on Python 3.14.7 (`win_amd64`).
  - Checked standard Windows `App Paths` and `Program Files` for `msedge.exe` / `chrome.exe` (neither installed on this host), while Playwright's isolated Chromium runtime (`chromium-1255` in `%LOCALAPPDATA%\ms-playwright`) is available and kept separate from Python dependency installation (`python3 -m playwright install chromium`) and excluded from PyInstaller binary bloat in `Jarvis.spec`.
  - When Microsoft Edge is present on a user machine, `browser_start(browser="msedge")` launches Edge via `channel="msedge"` in a strictly isolated context.

## 2. Threading & Lifecycle Architecture (`BrowserSessionManager`)
- Playwright's synchronous Python API binds `greenlet` fibers to the OS thread that starts `sync_playwright()`. Because `JarvisWebviewApp._dispatch_instruction()` spawns a fresh worker thread per user turn, sharing Playwright objects directly across turns would raise cross-thread greenlet errors.
- `BrowserSessionManager` (`jarvis/tools/browser.py`) runs a **single dedicated daemon worker thread** (`JarvisPlaywrightWorker`) owning `sync_playwright()` and all browser/context/page instances.
- Tool calls submit bounded tasks (`Future` + timeout + `cancel_event` polling) to the worker queue, keeping all browser I/O off the PyWebView UI thread while preserving multi-turn session state.
- Clean teardown is wired to both `atexit` and `JarvisWebviewApp.shutdown()`, with hard caps of `MAX_SESSIONS = 3` and `MAX_TABS_PER_SESSION = 8`.

## 3. Session & Conversation Isolation
- **Never attaches to everyday profiles:** Default `profile_mode="temporary"` creates an ephemeral `browser.new_context()` with zero shared cookies, storage, or saved passwords.
- **Dedicated persistent automation profile:** `profile_mode="persistent"` uses `data/browser_profiles/jarvis_<conv>_<session>/` inside J.A.R.V.I.S.'s own `data/` folder so users can manually sign in when needed without ever reading personal Edge/Chrome profile directories.
- **Conversation binding:** Every session records `owner_conversation_id` from `PolicyEngine._ctx.conversation_id`. Any attempt by another conversation to inspect, navigate, interact with, or close that session fails closed (`FAILED: Browser session belongs to a different conversation.`).
- **Downloads & Screenshots:** Downloads save exclusively to `data/browser_downloads/` (executable extensions `.exe`, `.bat`, `.ps1`, `.msi`, etc. are neutralized with `.blocked_download` and never auto-opened). Screenshots save exclusively to `data/browser_screenshots/` with filename sanitization against path traversal.

## 4. New Browser Tools (10 Tools — 46 Total Registered)
1. `browser_start(headless=True, profile_mode='temporary', browser='auto')`
2. `browser_close(session_id='')`
3. `browser_navigate(url, session_id='', wait_until='domcontentloaded')`
4. `browser_inspect_page(session_id='', max_elements=30, max_text_chars=2500)`
5. `browser_click(role='', name='', text='', label='', test_id='', match_index=None, session_id='')`
6. `browser_fill(value, label='', placeholder='', role='', name='', test_id='', session_id='')`
7. `browser_select(option, label='', name='', role='', test_id='', session_id='')`
8. `browser_read(role='', name='', label='', placeholder='', text='', test_id='', session_id='')`
9. `browser_tabs(action='list', tab_index=0, url='', session_id='')`
10. `browser_screenshot(filename='', full_page=False, session_id='')`

Semantic Playwright locators (`get_by_role`, `get_by_label`, `get_by_placeholder`, `get_by_text`, `get_by_test_id`) are used throughout without `force=True`. Ambiguous matches return candidate lists (`AMBIGUOUS: ...`) rather than guessing.

## 5. URL/Network Security, Prompt-Injection Defense & Approval Policy
- **SSRF & Scheme Guard (`validate_browser_url` + `context.route`):**
  - Rejects `javascript:`, `file:`, `data:`, `chrome:`, `edge:`, and non-HTTP(S) schemes.
  - Blocks `localhost`, `.local`, loopback, RFC1918 private, link-local/metadata (`169.254.0.0/16`), CGNAT (`100.64.0.0/10`), and non-80/443 ports unless explicitly listed in `config.json` -> `browser_allowed_dev_hosts`.
  - Enforced before `page.goto()`, across all subresource/redirect requests via `context.route("**/*", ...)`, and re-verified on `page.url` post-navigation.
- **Prompt-Injection & Secret Defense:**
  - Every observation payload carries `_security_notice` and nests website strings inside `untrusted_page_data`.
  - No arbitrary `page.evaluate()` tool is exposed to the LLM.
  - `browser_read` refuses `input[type="password"]` / password autocomplete fields; `browser_fill` masks password confirmation and `AuditLogger` (`jarvis/security/audit.py`) redacts sensitive `browser_fill` `value` arguments to `[REDACTED]`.
- **Phase 0 Permission Tiers (`jarvis/security/policy.py`):**
  - `READ_ONLY` (Tier 0): `browser_inspect_page`, `browser_read`, `browser_tabs(action="list")`.
  - `REVERSIBLE_ACTION` (Tier 1): `browser_start`, `browser_close`, `browser_navigate`, `browser_tabs(select/new/close)`, `browser_screenshot`, and non-sensitive `browser_click` / `browser_fill` / `browser_select`.
  - `PRIVILEGED_OR_DESTRUCTIVE` (Tier 2 — requires explicit human approval via `ApprovalManager`): escalates automatically when `browser_click`, `browser_fill`, or `browser_select` targets controls matching sensitive terms (`send`, `submit`, `delete`, `remove`, `pay`, `purchase`, `checkout`, `buy`, `order`, `transfer`, `confirm`, `password`, `cvv`, `credit`, `card`, `credential`, `security`, `authorize`, `close account`).

## 6. Modified & Added Files
- `jarvis/tools/browser.py` (new)
- `jarvis/tools/__init__.py`
- `jarvis/config.py`
- `jarvis/security/policy.py`
- `jarvis/security/audit.py`
- `jarvis/ui/webview_app.py`
- `requirements.txt`
- `Jarvis.spec`
- `tests/test_browser_automation.py` (new)
- `tests/test_security_policy.py`
- `tests/test_tool_routing.py`
- `docs/PHASE_4_TASK_2_BROWSER_AUTOMATION.md` (new)

## 7. Verification Evidence & Performance Measurements
- **Deterministic Local-Server Suite (`tests/test_browser_automation.py`):** Covers session startup/shutdown, temporary vs persistent profile isolation, cross-conversation blocking, scheme/SSRF/redirect blocking, dev-host allowlist, semantic click/fill/select/read, ambiguous & disabled controls, password read refusal, popup tab tracking, safe CSV download containment, navigation timeout, simulated crash handling, Tier 2 approval denial/timeout, audit log secret redaction, cancellation, and Chat Mode tool blocking.
- **Live Visible Browser Verification (`headless=False`):**
  - Startup: ~1.27s (`chromium`, isolated temporary context).
  - Navigate `https://www.python.org/`: HTTP 200 (~680–750ms), title `"Welcome to Python.org"`.
  - Page inspection: ~450ms, extracted bounded visible text, links, buttons, and form controls.
  - Filled `Search` input with `"asyncio"` and verified readback via `browser_read(placeholder="Search")`.
  - Detected ambiguous `"Docs"` link (header + footer), disambiguated via `match_index=0`, navigated to `https://docs.python.org/`, opened second tab to `https://example.com/`, captured `data/browser_screenshots/live_verify_example.png`, closed session, and verified post-close cleanup.

## 8. Remaining Limitations
- Tier 2 escalation on `browser_click` / `browser_fill` inspects semantic selector strings (`name`, `label`, `placeholder`, `text`, `test_id`); obfuscated or icon-only submit buttons without accessible labels should be inspected via `browser_inspect_page` first and remain bounded by isolated unauthenticated contexts unless the user manually logs in.
- Full interactive LLM-driven `python3 main.py --no-voice` GUI prompt walkthrough requires a live configured LLM API key in Windows Credential Manager; live verification was executed end-to-end through `execute_tool()` -> `PolicyEngine` -> `BrowserSessionManager` -> visible Chromium window.
