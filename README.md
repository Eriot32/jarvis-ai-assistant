# J.A.R.V.I.S.

Just A Rather Very Intelligent System: a voice-activated personal AI assistant for Windows. Jarvis opens and closes applications, searches the web, manages files, controls system volume, sets reminders, takes screenshots, runs PowerShell commands, and answers questions, all through spoken commands or the desktop interface.

| | |
|---|---|
| Platform | Windows 10 / 11 only (Win32 API, SAPI COM, Windows Registry) |
| Language | Python 3.14+ |
| LLM | OpenAI-compatible API (function calling) |
| Status | Personal project, not licensed for distribution |

## Features

| Category | Capabilities |
|---|---|
| Voice control | Continuous background listening, wake word detection ("Jarvis", plus phonetic variants like "service", "travis", "charles"), push-to-talk |
| Bilingual input | Indonesian speech is translated to English before reaching the model; replies spoken in English |
| App management | Launch any app via a 6-tier resolver, close apps by name, bring windows to the foreground |
| Web operations | Google search, open URLs, YouTube search and play, WhatsApp contacts, Discord channels |
| File operations | Read, write, edit, and append files anywhere on disk; scan directories by keyword or extension |
| System control | CPU/RAM/disk/battery monitoring, process management, volume control, shutdown/restart/sleep/lock |
| Reminders | Timed voice and visual alerts |
| Screenshots | Capture the desktop |
| Clipboard | Read and write system clipboard contents |
| Persistent memory | SQLite-backed notes and conversation history that survive reboots |
| VTuber character | Animated portrait that loops idle and speaking videos; optional floating window |

## Quick start

### Using the compiled app

The repository includes a compiled standalone build in `dist/Jarvis/Jarvis.exe`. Because Windows marks downloaded executables with a security attribute that can block DLLs (`0xc0000142`) or mute audio, run the included setup script once from the project folder:

```powershell
powershell -ExecutionPolicy Bypass -File create_shortcuts.ps1
```

This script unblocks all `.exe` and `.dll` files, copies the app to `%LOCALAPPDATA%\JarvisApp\Jarvis.exe`, and creates a desktop shortcut.

Alternatively, unblock the folder manually:

```powershell
Get-ChildItem -Path .\dist\Jarvis -Recurse | Unblock-File
```

### Running from source

```bash
pip install -r requirements.txt
python main.py
```

Modes:

| Command | Behavior |
|---|---|
| `python main.py` | Full desktop GUI (default) |
| `python main.py --cli` | Terminal-only interactive console |
| `python main.py --no-voice` | GUI without the microphone loop |

GUI mode also terminates any running `Jarvis.exe` instance on startup so two voice daemons never overlap.

## How it works

```
Voice input / typed command
        │
        ▼
┌──────────────────────────────┐
│ jarvis_ui.py  (CustomTkinter)│  Chat viewport, audio meter, PTT, quick actions
└──────────┬───────────────────┘
           ▼
┌──────────────────────────────┐      ┌──────────────────────────────┐
│ agent.py  (JarvisAgent)      │◄─────┤ voice.py                     │
│ System prompt, LLM loop,     │      │ Mic capture, wake word,      │
│ tool chaining, safety nets   │      │ Google STT, SAPI5 TTS        │
└──────────┬───────────────────┘      └──────────────────────────────┘
           ▼
┌──────────────────────────────┐
│ tools.py  (23 tools)         │  App launcher, file I/O, PowerShell,
└──────────┬───────────────────┘  volume, reminders, screenshots...
           ▼
┌──────────────────┐   ┌───────────────────┐   ┌────────────────────┐
│ memory.py        │   │ config.py         │   │ translation.py     │
│ SQLite history   │   │ ~/.yae/config.json│   │ ID ↔ EN bridge     │
│ and notes        │   └───────────────────┘   └────────────────────┘
└──────────────────┘
```

The agent sends the user's request and conversation history to an OpenAI-compatible chat completion endpoint with function definitions. When the model returns tool calls, they run and their results feed back for a final reply. If the model fails to call a tool for an unambiguous command (for example "open steam" or "volume down 3"), pattern-matched safety nets in `JarvisAgent.process()` invoke the tool directly.

Speech transcription goes through the Google Web Speech API, trying Indonesian and English and keeping the higher-confidence result. Every response is spoken through Windows SAPI5 (`SAPI.SpVoice`), with pyttsx3 as fallback. The microphone pauses while Jarvis speaks so the assistant never hears and re-executes its own voice.

## Application launching (6-tier resolver)

Saying "open steam" resolves through six tiers; the first match wins:

| Tier | Source | Method |
|---|---|---|
| 1 | `c:\app_catalog.json` | Exact then substring match against curated name-to-exe mappings |
| 2 | `c:\full_disk_apps.json` | Match against a disk-wide executable index |
| 3 | Start Menu | Walks Program Data and AppData Start Menu folders for `.lnk` shortcuts |
| 4 | Registry | Queries `HKCU` / `HKLM` `App Paths` keys |
| 5 | System map | Hardcoded system executables and URI protocols (`ms-settings:`, `ms-windows-store:`) |
| 6 | Shell | `os.startfile()` as a last resort |

Before the tiers run, the input is cleaned ("the ", " app"), misheard names are corrected through a sound-alike map ("brick browser" becomes brave), and a foreground check returns an already-running window instead of launching a duplicate. If an app does launch, a background thread brings its window to front one second later.

## Tool catalog

| Tool | Description |
|---|---|
| `run_command` | Execute a PowerShell command (45-second timeout) |
| `open_application` | Launch any Windows app via the 6-tier resolver |
| `close_application` | Terminate processes by name with psutil |
| `open_whatsapp_contact` | Open a configured contact's chat via `wa.me` |
| `open_discord_channel` | Open a configured Discord channel or invite URL |
| `open_url` | Navigate to a URL in the default browser |
| `search_web` | Google search in the default browser |
| `read_file` | Read file contents (truncated at 5,000 characters) |
| `write_file` | Create or overwrite a file, creating parent directories |
| `edit_file` | Find and replace text in an existing file |
| `append_file` | Append text to a file, creating it if missing |
| `scan_files` | Search by keyword or extension with directory aliases (`downloads`, `desktop`, etc.) |
| `list_directory` | List files and subdirectories with sizes |
| `system_info` | CPU, RAM, disk, battery, OS, and processor details |
| `manage_process` | List top-CPU processes or find and kill by name or PID |
| `clipboard` | Get or set Windows clipboard content |
| `set_volume` | Relative steps (`down 3`) or absolute percentage (0-100) |
| `set_reminder` | Background timer with voice alert and message box |
| `get_datetime` | Current local date, day of week, and time |
| `shutdown_system` | Shutdown, restart, sleep, or lock |
| `take_screenshot` | Capture the desktop |
| `remember` / `recall` | Persistent SQLite key-value notes |

## Configuration

Settings live in `~/.yae/config.json` and merge over these defaults:

```json
{
  "api_key": "",
  "base_url": "http://127.0.0.1:20128/v1",
  "model": "openrouter/openai/gpt-4o-mini",
  "fallback_model": "openrouter/meta-llama/llama-3.1-8b-instruct",
  "agent_name": "JARVIS",
  "voice_rate": -2,
  "voice_volume": 100,
  "mic_device_index": 2,
  "max_history": 50,
  "whatsapp_contacts": {},
  "discord_channels": {}
}
```

| Key | Purpose |
|---|---|
| `api_key` | OpenAI-compatible API key |
| `base_url` | LLM endpoint (any OpenAI-compatible server works) |
| `model` / `fallback_model` | Model identifiers passed to the endpoint |
| `voice_rate`, `voice_volume` | SAPI speech rate and volume |
| `mic_device_index` | sounddevice input device index |
| `max_history` | Conversation messages retained in the SQLite history |
| `whatsapp_contacts` | Map of contact names to numbers for `open_whatsapp_contact` |
| `discord_channels` | Map of channel names to URLs for `open_discord_channel` |

The app enforces two runtime behaviors: `localhost` in `base_url` is rewritten to `127.0.0.1` to avoid DNS stalls, and the agent falls back through hard-coded backup API keys if the primary fails.

## External data files

The app launcher consults two JSON files that live on disk rather than in the repository:

- `c:\app_catalog.json`: a curated dictionary mapping around 98 application names to exact executable paths on this machine.
- `c:\full_disk_apps.json`: an array of several thousand entries covering executables found across all drives.

If the `c:\` copies are missing, the app falls back to a copy placed next to the source files. Without them, launch resolution still works through Start Menu shortcuts, the registry, and the system map, just with fewer direct matches. You can build your own `app_catalog.json` with entries like:

```json
{
  "steam": "C:\\Program Files (x86)\\Steam\\steam.exe",
  "firefox": "C:\\Program Files\\Mozilla Firefox\\firefox.exe"
}
```

## Building from source

```bash
python -m PyInstaller --noconfirm Jarvis.spec
```

Output lands in `dist/Jarvis/Jarvis.exe` (a one-folder bundle, not a single binary). The spec file collects hidden imports for pywin32, pyttsx3 drivers, customtkinter, and imageio-ffmpeg, and strips Pocketsphinx models and non-Windows FLAC binaries to reduce bundle size. If you add a module that imports native libraries, extend `hiddenimports` in `Jarvis.spec` accordingly.

The build fixes a known crash: `speech_recognition`'s FLAC encoder uses anonymous pipes that fail inside PyInstaller executables (`[WinError 50]`). `voice.py` monkey-patches `AudioData.get_flac_data` to convert through temporary files instead. This patch is required; do not remove it.

## Troubleshooting

| Symptom | Fix |
|---|---|
| Error `0xc0000142` on launch | Unblock the files (`Get-ChildItem -Recurse \| Unblock-File`) or use the setup script, then run from `%LOCALAPPDATA%\JarvisApp\Jarvis.exe` |
| No sound | Check the Windows Volume Mixer (`Win + Ctrl + V`); Windows remembers per-executable mute state |
| No sound on a specific device | Use the speaker selector in the header bar; the choice is saved to config; the `Test voice` button refreshes the device list and speaks a greeting |
| Flat or male voice | Install a Windows English SAPI5 voice (Microsoft Zira, Aria, or Jenny); the app picks an installed female voice and falls back to the Windows default |
| Jarvis hears herself | This is handled automatically: mic capture pauses while speech is playing, and identical transcripts within 12 seconds are ignored |
| App "opened" but nothing appeared | The window may have started in the tray; `open_application` brings windows forward automatically, both before a launch (existing window check) and one second after |

## Project structure

```
jarvis-ai-assistant/
├── main.py            Entry point (GUI / --cli / --no-voice)
├── agent.py           LLM orchestration, system prompt, safety nets
├── tools.py           23 tool implementations and TOOLS schema
├── voice.py           Mic capture, STT, TTS, voice daemon
├── jarvis_ui.py       CustomTkinter desktop interface
├── memory.py          SQLite conversation and note storage
├── config.py          Config loader/writer (~/.yae/config.json)
├── translation.py     Indonesian/English translation bridge
├── Jarvis.spec        PyInstaller build specification
├── create_shortcuts.ps1  Unblocks and deploys the compiled app
├── vtuber-assets/     Idle and speaking character video loops
└── dist/Jarvis/       Compiled standalone build
```

Runtime artifacts, all outside the repository: `~/.yae/config.json` (settings), `~/.yae/yae_memory.db` (SQLite history and notes), and the two launcher catalogs described above.

## Notes and limitations

- Windows only. The codebase imports `winreg`, `win32gui`, SAPI COM, and WinMM directly; there is no macOS or Linux path.
- The `--headless` mode mentioned in the `main.py` docstring is not implemented; only `--cli`, `--no-voice`, and the default GUI are parsed.
- The project has no test suite, linter configuration, or CI. Verify changes by running the app.
- STT and translation call Google services over HTTP; without internet, voice transcription and Indonesian translation degrade but installed tools still run.
- Startup task registration is intentionally left disabled.

## License

Personal project. Not currently licensed for distribution.
