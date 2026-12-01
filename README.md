# S1LF1

**S1LF1** stands for **Sistem Interaktif, Logis, Fleksibel, dan Inteligent**: a voice-activated personal AI assistant for Windows. s1lf1 opens and closes applications, scans and indexes every app you have installed, manages files, controls system volume, sets reminders, takes screenshots, runs PowerShell commands, and answers questions, through spoken commands or the desktop interface.

| | |
|---|---|
| Platform | Windows 10 / 11, 64-bit (Win32 API, SAPI COM, Windows Registry, PowerShell) |
| Runtime | Bundled Python 3.14 (PyInstaller one-folder) — no Python install needed; requires the Microsoft Edge WebView2 runtime, present on Windows 11 and current Windows 10 |
| Distribution | `release\S1LF1_<version>.zip` (portable); `release\Setup_S1LF1_<version>.exe` (per-user installer) when Inno Setup 6 is available at build time |
| LLM | Any OpenAI-compatible endpoint (function calling) |
| Credentials | Never shipped; you enter your own in the Settings dialog. API keys live in the Windows Credential Manager, never in plaintext files |

## Highlights

- **Floating companion** — transparent elf that stays on top and stays clickable, with its own chat popover.
- **Appearance presets** — Solid, Frosted, and Transparent glass with live opacity, blur, and gradient sliders.
- **Persistent chat history** — local SQLite transcripts with search, pin, rename, and delete.
- **Reminders** — relative, absolute, and recurring reminders that survive restarts.
- **Desktop and browser automation** — Playwright browsing plus Windows UI Automation, with approval gates for privileged tools.
- **Safe by default** — API keys in the Credential Manager, tier-2 approval set to `ask`, and chat data kept local.

## Install

s1lf1 ships two ways from one release folder:

- **Portable zip** — `release\S1LF1_<version>.zip` holds the whole PyInstaller folder. Extract it to any writable location (for example `%LOCALAPPDATA%\Programs\s1lf1`) and run `s1lf1.exe`. No install, no admin rights, no Python. To remove it, delete the folder.
- **Installer** — `release\Setup_S1LF1_<version>.exe` installs per-user into `%LOCALAPPDATA%\Programs\s1lf1`, adds Start-menu and optional desktop shortcuts, and registers a real uninstaller. Still no admin rights. It is built only when Inno Setup 6 is installed on the build machine (see [Releasing](#releasing)).

The exe is unsigned, so SmartScreen may show "Windows protected your PC" on first run: **More info → Run anyway**. Upgrades and uninstall always keep your `data\` folder.

### First run

The settings dialog opens automatically. Fill in:

1. **Endpoint** — any OpenAI-compatible URL, e.g. `https://api.openai.com/v1` or a local server like `http://127.0.0.1:1234/v1`
2. **API key** — yours; stored in the Windows Credential Manager (service `S1LF1`)
3. **Model** — e.g. `openai/gpt-4o-mini` (model names depend on your provider)

Press **Test connection** to verify, then **Save & Start**. Until this is done s1lf1 stays in a friendly "not connected" state instead of erroring. When you save for the first time it will also offer to index your installed apps — press **Scan my apps** so `open <name>` can reach everything on your machine.

## The data folder

All mutable state lives in one place next to the executable — copy the app folder anywhere and nothing else on the system stores anything:

```
<app dir>/data/
├── config.json          Settings (provider/model/endpoint, voice, mic, appearance, approval)
├── s1lf1_memory.db      SQLite agent memory, notes, and reminders
├── chat_history.sqlite3 Local chat transcripts (WAL, crash-safe)
├── logs/s1lf1.log      Rotating error log (the triage file to attach to bug reports)
├── app_catalog.json     Built by "Scan my apps"; name → exe/.lnk path, hand-editable
├── full_disk_apps.json  Deep disk index (optional deep scan)
├── system_apps.json     Editable override of built-in Windows apps
└── README-CONFIG.txt    Explanation of the above, written on first run
```

Keep `data\` private. Your API key is not here — it lives in the Windows Credential Manager and is never written to `config.json`.

## Running from source

```powershell
python -m venv .venv && .venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python main.py
```

| Command | Behavior |
|---|---|
| `main.py` | Full desktop GUI (default) |
| `main.py --cli` | Terminal-only interactive console |
| `main.py --no-voice` | GUI without the microphone loop |

Dependencies are pinned exactly (see `requirements.txt`); PyAudio was removed from the stack (it was never imported and has no Python 3.14 wheel). GUI mode still terminates any running `s1lf1.exe` first (`_ensure_single_instance`) so two voice daemons never overlap.

### Dev mode: hot reload in two terminals

```powershell
cd frontend; npm run dev                                    # terminal 1
$env:S1LF1_DEV_URL="http://localhost:5173"; python main.py # terminal 2
```

Needs a reachable `http://`/`https://` URL, otherwise startup errors out instead of opening a blank window. Unset it for `frontend/dist`; PyInstaller builds ignore it.

## How it works

```
Voice input / typed command
        │
        ▼
┌──────────────────────────────┐  PyWebView shell, chat viewport, audio
│ ui/webview_app.py            │  visualizer, PTT, quick actions, settings
└──────────┬───────────────────┘
           ▼
┌──────────────────────────────┐      ┌──────────────────────────────┐
│ agent.py  (S1LF1Agent)      │◄─────┤ voice.py                     │
│ LLM loop, tool chaining,     │      │ Mic capture, wake words from │
│ honest safety nets           │      │ config, Google STT, SAPI TTS │
└──────────┬───────────────────┘      └──────────────────────────────┘
           ▼
┌──────────────────────────────┐   ┌───────────────────┐   ┌────────────────────┐
│ s1lf1/tools/ (55 tools)     │   │ memory.py         │   │ translation.py     │
│ app, file, system, web tools │◄──┤ data/s1lf1_      │   │ ID ↔ EN bridge     │
│ + registry                   │   │ memory.db         │   └────────────────────┘
└──────────────────────────────┘   └───────────────────┘
```

The controller (`s1lf1/agent_controller.py`) is the single execution path: it sends the request plus history to your OpenAI-compatible endpoint with 55 function definitions, tool-call results feed back into the loop, and the model itself decides whether tools are needed. A greeting or plain question is answered in one LLM call; an action runs as a bounded multi-step task — plan → execute → observe → evaluate → continue — with up to `agent_max_iterations` LLM rounds (default 10, configurable in `config.json`). When the model returns no tool call for an unambiguous command ("open steam", "volume down 3"), pattern-matched safety nets call the tool directly — and speak the tool's **real** result, never a fabricated success.

While a request runs, the status badge shows what is happening (Thinking, Waiting for model, Executing: tool, Task completed/failed/stopped, Iteration limit), a **Stop** button appears in the command bar, and execution stays off the GUI thread. Stop is cooperative: it prevents any new model request or tool execution, but one already-running call (e.g. a 45 s `run_command`) finishes on its own and its late result is discarded. The controller also skips repeated identical tool calls and ends the request with an explanation if the model stops making progress; stopped requests are never reported as completed.

Speech runs through the Google Web Speech endpoint with configurable language preference (`stt_languages`, Indonesian first by default, best confidence wins). Replies speak through **edge-tts** neural voices by default — Indonesian `id-ID-GadisNeural`, English `en-US-JennyNeural`, both configurable in `config.json` — with the offline Windows SAPI5 voice as automatic fallback. edge-tts is an **unofficial client of Microsoft's online speech service**: it needs internet, the spoken text goes to Microsoft, and it can stop working if that service changes. The mic pauses while s1lf1 talks so she never hears herself.

STT and connection failures degrade gracefully: the voice loop tells you aloud (max once per 60 s) when the speech service is unreachable, and typed commands keep working.

## Application launching (6-tier resolver)

"open steam" resolves through six tiers; the first match wins:

| Tier | Source | Method |
|---|---|---|
| 1 | `data/app_catalog.json` | Exact name, then word-boundary phrase matching ranked deterministically; built by **Scan my apps** and auto-learning |
| 2 | `data/full_disk_apps.json` | Disk-wide executable index (deep scan) |
| 3 | Start Menu | Walks Program Data and AppData program folders for `.lnk` |
| 4 | Registry | `HKCU`/`HKLM` `App Paths` |
| 5 | `data/system_apps.json` | Built-ins and protocols (`ms-settings:`, `steam:`, ...), editable |
| 6 | Shell | `os.startfile()` last resort — and if a matching window really comes to the front, its exe path is **auto-learned** into Tier 1 |

Before the tiers run, the name is cleaned ("the ", " app"), mishearings are corrected ("brick browser" → brave), and a foreground check returns an already-open window instead of launching a duplicate. After any tier succeeds a background thread brings the window forward one second later, because `os.startfile` alone leaves apps in the tray.

**Scanning:** *Scan my apps* (Settings, or the `update_app_catalog` tool) is fast by default — Start Menu shortcuts plus the registry plus common install roots, a few seconds. The optional *deep* pass walks Program Files recursively with a hard 90-second/25k-exe budget and can be cancelled. Scans never write outside `data\`, never uninstall anything, and re-runs merge idempotently.

## Tool catalog

| Tool | Description |
|---|---|
| `run_command` | Execute a PowerShell command (45 s timeout, no cmd.exe double-shell) |
| `open_application` | Launch any Windows app via the 6-tier resolver |
| `close_application` | Terminate processes by name with psutil |
| `update_app_catalog` | Scan installed apps into the launch catalog (fast, optional deep) |
| `play_youtube` | Search YouTube and open results; the user selects a result to play |
| `open_whatsapp_contact` | Open a configured contact's chat via `wa.me` |
| `open_discord_channel` | Open a configured Discord channel or invite URL |
| `open_url` | Navigate to a URL in the default browser |
| `search_web` | Search the web through Tavily or Serper; `recent=true` for news and time-sensitive queries |
| `read_url` | Read one known page as text |
| `fetch_page` | Read one page as clean text when a search snippet is too thin |
| `browser_start` / `browser_close` | Start or close the isolated automation browser |
| `browser_navigate` | Navigate the automation browser to an HTTP(S) URL |
| `browser_inspect_page` | Inspect text, links, buttons, and inputs on the page |
| `browser_click` | Click a button or link in the automation browser |
| `browser_fill` | Fill a text input or textarea |
| `browser_select` | Select an option in a web dropdown |
| `browser_read` | Read text or a non-secret value from a page element |
| `browser_tabs` | List, switch, open, or close automation-browser tabs |
| `browser_screenshot` | Screenshot the active automation-browser page |
| `read_file` | Read file contents (truncated at 5,000 characters) |
| `open_file` | Open an existing local file with its Windows default application |
| `write_file` | Create or overwrite a file, creating parent directories |
| `edit_file` | Find and replace text in an existing file |
| `append_file` | Append text to a file, creating it if missing |
| `scan_files` | Search by keyword or extension with portable directory aliases (`downloads`, `desktop`, ...) |
| `list_directory` | List files and subdirectories with sizes |
| `type_text` | Type text or multiline code into the focused desktop app |
| `get_active_window` | Report the active desktop window |
| `inspect_window` | Inspect title, PID, rect, and responsiveness of a known HWND |
| `inspect_ui_elements` | List accessible buttons, fields, and menus inside a desktop window |
| `click_ui_element` | Click a named desktop button or menu item by HWND |
| `set_ui_text` | Set text in a desktop Edit or Document control via UI Automation |
| `get_ui_element_value` | Read text or a value from a desktop UI control |
| `select_ui_element` | Select a desktop list item, combo option, or radio button |
| `system_info` | CPU, RAM, disk, battery, OS, and processor details |
| `manage_process` | List top-CPU processes or find and kill by name or PID |
| `clipboard` | Get or set Windows clipboard content |
| `get_volume` | Report current volume, mute state, and active audio output |
| `set_volume` | Relative steps (`down 3`) or absolute percentage (0-100) |
| `get_datetime` | Current local date, day of week, and time |
| `shutdown_system` | Shutdown, restart, sleep, lock, or cancel a scheduled shutdown |
| `take_screenshot` | Capture the desktop |
| `create_reminder` | Schedule a relative, absolute, or recurring reminder |
| `list_reminders` | List upcoming, pending, missed, or past reminders |
| `inspect_reminder` | Show one reminder's details and delivery history |
| `edit_reminder` | Update a reminder's title, description, or recurrence |
| `reschedule_reminder` | Change a reminder's scheduled time or recurrence |
| `cancel_reminder` | Cancel a scheduled or recurring reminder |
| `complete_reminder` | Mark a reminder completed |
| `set_reminder` | Ephemeral countdown timer in seconds (not saved) |
| `remember` / `recall` | Persistent SQLite key-value notes |
| `run_cross_app_workflow` | Bounded multi-step workflow across browser, desktop apps, and files |

**Execution model:** S1LF1 executes registered tools at the centralized execution boundary (`execute_tool` in `s1lf1/tools/registry.py`). Read-only and everyday tools run directly; privileged or destructive tools (tier 2) follow the `approval_mode` setting: `ask` shows a confirmation dialog for each call, `allow` (Allow All) runs them without asking, and `deny` (Deny All) blocks them. Safeguards in place: argument validation, exception handling, logging of failures, registration validation, and the tools' own path/argument checks. The offline safety net goes through the same boundary.

## Configuration

First run writes `data/config.json` with empty credentials; the Settings UI or any text editor fills it in. Defaults (merged over whatever you keep in the file):

```json
{
  "provider": "",
  "api_key": "",
  "base_url": "",
  "model": "",
  "tools_supported": null,
  "wake_words": ["s1lf1", "hey s1lf1", "hi s1lf1"],
  "agent_name": "S1LF1",
  "voice_enabled": true,
  "voice_rate": -2,
  "voice_volume": 100,
  "mic_muted": false,
  "mic_device_index": null,
  "stt_languages": ["id-ID", "en-US"],
  "language": "auto",
  "tts_engine": "edge",
  "tts_voice_id": "id-ID-GadisNeural",
  "tts_voice_en": "en-US-JennyNeural",
  "max_output_tokens": 8192,
  "extra_body": {},
  "max_history": 50,
  "agent_max_iterations": 10,
  "tool_router_fallback": false,
  "whatsapp_contacts": {},
  "discord_channels": {},
  "approved_workspaces": [],
  "approval_mode": "ask",
  "browser_allowed_dev_hosts": [],
  "appearance": {}
}
```

`appearance` is a nested object (preset, mode, opacity, blur, gradient); it is shown empty for brevity because the app fills in and normalizes the full object when you save it.

`provider`, `model`, and `tools_supported` start empty on purpose: nothing is preselected, and the app shows an explicit setup state until you pick a provider, model, and key in Settings. The API key itself is stored in the **Windows Credential Manager** (service `S1LF1`, one entry per provider) — never in `config.json` and never in plaintext. A legacy plaintext `api_key` from an older version is migrated automatically on launch (verified read-back before the plaintext copy is removed); endpoints that don't exactly match a known official provider URL need your confirmation in Settings.

| Key | Purpose |
|---|---|
| `provider` | Selected LLM provider: `openai`, `gemini`, `groq`, or `openrouter` (empty = not configured) |
| `base_url` | Optional endpoint override; blank uses the provider's official endpoint |
| `model` | Model identifier passed to the provider |
| `tools_supported` | Optional `true`/`false` override for the model's tool-calling capability; `null` asks the provider's documented capability source |
| `agent_name` | Name the agent uses in prompts and the UI (default `S1LF1`) |
| `wake_words` | Wake words the voice daemon listens for |
| `voice_rate`, `voice_volume` | Offline SAPI rate (-10..10) and volume (0-100), clamped at use; `voice_enabled` turns spoken replies on or off |
| `mic_device_index` | `null` = auto-detect the system default input; set an index only if needed |
| `stt_languages` | Recognition languages in preference order; trim for lower latency |
| `language` | Reply language: `auto` follows your message, or `id` / `en` forces one |
| `tts_engine` | `edge` (default, neural, needs internet) or `pyttsx3` (offline Windows SAPI voice) |
| `tts_voice_id`, `tts_voice_en` | edge-tts voice for Indonesian and English replies |
| `max_history` | Conversation messages retained in memory/history |
| `agent_max_iterations` | Max autonomous LLM rounds per request (default 10) |
| `max_output_tokens` | Upper bound on the model's reply tokens (default 8192) |
| `extra_body` | Extra JSON merged into each LLM request, for provider-specific fields |
| `tool_router_fallback` | Local tool-router fallback when the selected model does not support tool calling |
| `approval_mode` | Tier-2 tool policy: `ask` (confirm each call), `allow` (Allow All), or `deny` (Deny All) |
| `approved_workspaces` | Extra folders the file tools may read or write outside the default workspace |
| `browser_allowed_dev_hosts` | Extra local `host:port` entries the automation browser may open |
| `appearance` | Glass preset/mode plus opacity, blur, and gradient values |
| `whatsapp_contacts` / `discord_channels` | Name → number / channel-URL maps for the voice shortcuts |

Two runtime conveniences: `localhost` in `base_url` is rewritten to `127.0.0.1` to avoid DNS stalls, and config writes land via a temp file + `os.replace` so a crash never truncates `config.json`.

Optional **Tavily** and **Serper** keys for `search_web` are saved through Settings → Search and also live in the Credential Manager; `TAVILY_API_KEY` / `SERPER_API_KEY` environment variables are the fallback. Like the LLM key, they are never written to `config.json`.

## Releasing

One command builds the release:

```powershell
powershell -ExecutionPolicy Bypass -File build_release.ps1
```

1. PyInstaller rebuilds `dist/s1lf1` from `S1LF1.spec` (exe version metadata comes from `version.py`, UPX deliberately off to dodge antivirus false positives)
2. `build_stage\` receives the deployable copy, stripped of any `data\`, logs, and caches
3. `release\S1LF1_<version>.zip` is always written: that folder is the complete portable app
4. If Inno Setup 6's `ISCC.exe` is found, `installer.iss` compiles `release\Setup_S1LF1_<version>.exe` (per-user install, `%LOCALAPPDATA%\Programs\s1lf1`, data survives uninstall)
5. `release\SHA256SUMS.txt` and `release\README-FIRST.txt` are written for the download page

Without Inno Setup 6 the script still succeeds and leaves the portable zip (install ISCC from <https://jrsoftware.org/isdl.php>, then rerun with `-SkipBuild`). `-SkipInstaller` forces a portable-only release. Exit codes: `0` success, `3` build/staging failed, `4` packaging or ISCC failed.

`version.py` is the single version source: it feeds the exe's Properties metadata, the installer's `AppVersion`, and the startup log line.

## Building the exe only

```powershell
python -m PyInstaller --noconfirm S1LF1.spec
```

Output: `dist/s1lf1/s1lf1.exe` (one-folder bundle). The whole folder is the app — run it in place, and ship the folder, never the exe alone. Spec highlights: hidden imports for pywin32/pyttsx3 drivers, `collect_all` for imageio-ffmpeg and edge-tts plus pywebview/pythonnet platform imports, Pocketsphinx models and non-Windows FLAC binaries stripped. The FLAC `get_flac_data` monkey-patch in `voice.py` is required for packaged builds (`[WinError 50]`) — do not remove it. Add `app_index.py` (and any new native-importing module) to both the `datas` list and `hiddenimports` when extending.

## Troubleshooting

| Symptom | Fix |
|---|---|
| "not connected" replies | Open Settings (gear button) and enter endpoint + key; check the connection with the Test button |
| No sound | Check the Windows Volume Mixer (`Win + Ctrl + V`); Windows remembers per-executable mute state |
| Flat or male voice | Set `tts_voice_en` / `tts_voice_id` to another edge-tts neural voice; the offline fallback depends on installed Windows SAPI5 voices |
| s1lf1 goes offline mid-sentence | edge-tts needs internet. s1lf1 switches that utterance to the offline Windows voice and says so once per session; set `tts_engine` to `pyttsx3` to stay fully offline |
| s1lf1 hears herself | Handled automatically: mic capture pauses during speech, and identical transcripts within 12 s are ignored |
| App "opened" but nothing appeared | The launcher brings windows forward before and after launching; some tray-starting apps may still need one click |
| "open my app" fails for a niche app | Run a deep scan from Settings; or hand-add it to `data/app_catalog.json` |
| Voice dead, no errors | Check `data/logs/s1lf1.log`; the app also says aloud when the speech service is unreachable |

## Project structure

```text
s1lf1-ai-assistant/
├── main.py                 Entry point (GUI / --cli / --no-voice)
├── version.py              Single version source (exe and installer metadata)
├── S1LF1.spec             PyInstaller build specification
├── installer.iss           Inno Setup 6 installer script
├── build_release.ps1       Release pipeline (portable zip + optional installer)
├── requirements.txt        Exact runtime dependency pins
├── requirements-build.txt  Build tooling
├── frontend/               Vite + TypeScript UI (build output in frontend/dist)
├── scripts/                Eval and benchmark helpers
├── tests/                  unittest suite; Windows boundaries are mocked
├── s1lf1/
│   ├── agent.py            LLM orchestration and tool calls
│   ├── agent_controller.py Single conversation flow: tool loop, limits, cancel, status
│   ├── llm/                Multi-provider LLM adapters
│   │   ├── base.py         Canonical LLMResponse/ToolCall/Usage + ProviderError
│   │   ├── manager.py      Provider factory and settings persistence
│   │   ├── credentials.py  Windows Credential Manager storage + migration
│   │   ├── capabilities.py Per-provider/model capability metadata
│   │   └── providers/      openai, openai_compat, gemini, groq, openrouter
│   ├── app_index.py        App catalog scanner and system map
│   ├── config.py           Config loader/writer with atomic save
│   ├── memory.py           SQLite agent memory and saved notes
│   ├── reminders.py        Reminder store and recurrence rules
│   ├── workflow.py         Cross-application workflow model
│   ├── history/
│   │   └── store.py        Persistent chat transcripts (SQLite, WAL)
│   ├── security/
│   │   └── paths.py        File-access policy and protected paths
│   ├── ui/                 PyWebView host + JavaScript bridge
│   │   └── webview_app.py  Window glue, bridge API, event dispatch
│   ├── audio_visualizer.py 32-band FFT tap for the UI ring
│   ├── observability.py    Local logging and runtime diagnostics
│   ├── search_answer.py    Answer synthesis from search results
│   ├── translation.py      Language detection and reply-language policy
│   ├── tts.py              Neural TTS (edge-tts), speech cleanup, MCI playback
│   ├── voice.py            Mic capture, STT, speech output, voice daemon
│   └── tools/              Tool registry + 55 tools (apps, files, notes, system,
│                           web, search, browser, audio, reminders, UI automation,
│                           workflow)
└── vtuber-assets/          Idle and speaking character video loops
```

## Notes and limitations

- Windows only: `winreg`, `win32gui`, SAPI COM, WinMM are called directly.
- STT calls the Google Web Speech endpoint and replies use Microsoft's online neural TTS by default; offline, transcription degrades and speech falls back to the installed Windows voice, while non-network tools still run.
- The STT endpoint uses SpeechRecognition's shared demo key (rate-limited at busy times; a personal Google Cloud Speech key is the formal fix).
- Startup task registration is intentionally left disabled.
- Unit tests use the standard library: `python -m unittest discover -s tests -v`. Windows-only boundaries (registry, COM, pywin32, audio, network) are mocked, so a green run is not desktop verification.
- Tests cannot prove real desktop behavior: verify the window/WebView2, microphone, speech output, tray and the tier-2 approval dialog on a real machine.

## License

Personal project, provided as-is with no warranty. No formal license yet.



