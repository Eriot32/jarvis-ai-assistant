# ◈ J.A.R.V.I.S. — Personal AI Desktop Assistant

> *"Of course, Master. I’m here whenever you need me."*

**J.A.R.V.I.S.** (Just A Rather Very Intelligent System) is a calm, capable, voice-activated personal AI assistant for Windows. Jarvis can open and close applications, search the web, manage files, control system volume, set reminders, take screenshots, run PowerShell commands, and answer questions — all through natural voice commands or a polished desktop interface.

---

## 📖 Table of Contents

1. [Development Story](#-development-story--how-this-project-was-built)
2. [Features](#-features)
3. [Architecture Overview](#-architecture-overview)
4. [File Structure](#-file-structure)
5. [Application Resolution — 6-Tier Launcher](#-application-resolution--the-6-tier-launcher)
6. [Voice System](#-voice-system)
7. [Tool Catalog (22 Tools)](#-tool-catalog-22-tools)
8. [Configuration](#%EF%B8%8F-configuration)
9. [External Data Files](#-external-data-files)
10. [Build & Deployment](#-build--deployment)
11. [Problems Encountered & How They Were Solved](#-problems-encountered--how-they-were-solved)
12. [Dependencies](#-dependencies)

---

## ⚡ Quick Start & Tips (So Sound & App Never Get Blocked on Windows 10/11)

This repository includes **both** the full Python source code and the compiled standalone Windows application in [`dist/Jarvis/Jarvis.exe`](dist/Jarvis/Jarvis.exe) (also available as a `.zip` on the GitHub Releases page).

### 1. Recommended One-Command Setup (Prevents `0xc0000142` & Audio Blocks)
When you download `.exe` or `.dll` files from GitHub/the internet on Windows 10/11, Windows attaches a security attribute (`Zone.Identifier` / *"Mark of the Web"*). If you run a PyInstaller app inside a restricted folder or without unblocking the files first, Windows Smart App Control / Defender can block native DLL initialization (`0xc0000142`) or mute COM/WinMM audio threads.

Run the included setup script in PowerShell from the project folder:
```powershell
powershell -ExecutionPolicy Bypass -File create_shortcuts.ps1
```
**What this script does automatically:**
- Unblocks all `.exe` and `.dll` files (`Unblock-File`) so Windows SmartScreen never blocks Python or audio DLLs.
- Deploys a clean copy of the app to `%LOCALAPPDATA%\JarvisApp\Jarvis.exe` (a trusted Windows user-application directory).
- Creates the **`J.A.R.V.I.S.`** shortcut on your Desktop.

### 2. Choosing Your Audio Output Device (Speaker Selector)
At the top bar of the **J.A.R.V.I.S.** window, you have a **Speaker Output Selector** dropdown alongside a **`🔊 Test voice`** button:
- **`Windows Default`** *(Default)*: Plays strictly through your current Windows Default playback device.
- **Specific Device Selection**: You can pick any specific physical output (e.g., `Headphones (Realtek(R) Audio)`, `Speakers (Realtek(R) Audio)`, Bluetooth `Headphones`, or `Monitor Audio`) and Jarvis will route her voice strictly to that single device and save your preference in `~/.yae/config.json`.
- **`🔊 Test voice` Button**: Refreshes the list of connected speakers/headphones and speaks a test greeting immediately.

### 3. Troubleshooting Tips if Sound Is Ever Missing
1. **Unblock the folder if running directly from `dist\Jarvis`**:
   ```powershell
   Get-ChildItem -Path .\dist\Jarvis -Recurse | Unblock-File
   ```
2. **Check Windows Volume Mixer (`Win + Ctrl + V`)**:
   Windows 11 remembers volume and mute states per executable path (`PolicyConfig\PropertyStore`). Make sure `Jarvis.exe` is not muted in the Windows Volume Mixer, or run from the Desktop shortcut (`%LOCALAPPDATA%\JarvisApp\Jarvis.exe`).
3. **Ensure a Windows English SAPI5 Voice Is Installed**:
   Jarvis uses Windows SAPI5 (`SAPI.SpVoice` → `SAPI.SpMemoryStream` → native `winmm.dll` `waveOutWrite`) and automatically selects an installed female voice (such as Microsoft Zira, Aria, or Jenny), falling back to the default Windows voice if none is installed.

---

## 🧬 Development Story — How This Project Was Built

This section chronicles the **entire development journey**, from the very first prompt to the final compiled binary. Every problem, fix, and enhancement is documented in chronological order.

### Phase 1: The Initial Problem — "Jarvis says it opened, but nothing happens"

The project started as a basic desktop assistant called **Ya-E** — a voice-controlled AI that could accept commands via text or microphone. It used OpenAI-compatible function calling through a local proxy (`http://127.0.0.1:20128/v1`) with the `gpt-4o-mini` model.

**The fundamental problem was:** when the user said *"Jarvis, open Steam for me"*, Jarvis would reply *"Steam opened sir, enjoy"* — but **Steam never actually appeared on screen**. This wasn't limited to Steam; the same thing happened with every application.

**Root causes identified:**
1. The old `_open_application()` used `subprocess.Popen(app_name, shell=True)`, which silently failed for any app not registered in the system PATH.
2. The LLM sometimes **hallucinated** tool completion — it would say "Steam is already open" based on stale conversation history without actually calling any tool.
3. Even when Steam *did* launch via `steam://open/main`, it opened **minimized to the system tray** without being brought to the foreground. From the user's perspective, nothing happened.

### Phase 2: Voice Input Not Appearing in UI

The second major bug: spoken commands were captured and transcribed correctly (visible in the terminal), but **never appeared in the Jarvis GUI**. The user could speak, the terminal showed the transcript, but the beautiful dark-themed UI showed nothing.

**Root cause:** The `JarvisVoiceDaemon._loop()` method only forwarded speech to the `on_command` callback when a **wake word** was detected in the transcript. Any other transcription — even a perfectly valid command like "open Chrome" — was printed to the terminal and then discarded.

**Fix:** Modified the voice daemon to forward **ALL** transcribed speech (≥2 characters) to `on_command`, which connects directly to `_dispatch_instruction()` in the UI. Wake words are still detected, but are no longer a gate.

### Phase 3: Full System Authority & Tool Enforcement

The user's vision was clear: J.A.R.V.I.S. should be a **true personal assistant** with full permission to operate the laptop. The requirements were:
- Open/close **any** application
- Search the web via the default browser
- Read, write, edit, and append files anywhere on the filesystem
- Run PowerShell commands and scripts
- Monitor system metrics (CPU, RAM, disk, battery)
- Set reminders with voice alerts
- Take screenshots
- Control audio volume (relative steps and absolute percentage)
- Store and recall persistent notes

**Critical rule added to the system prompt:**
> *"ABSOLUTE RULE: Never claim an action has been completed without invoking the corresponding tool in this turn."*

To enforce this even when the LLM model forgets to emit tool calls, **5 deterministic safety nets** were added to `agent.py`'s `process()` method. These pattern-match user intent (e.g., "open steam", "volume down 3", "close chrome") and directly invoke the corresponding tool function if the LLM response contains no `tool_calls`.

### Phase 4: The Application Catalog — Solving the Discovery Problem

A brainstorming discussion led to the architectural insight: scanning the entire hard drive for executables every time a user says "open Spotify" is impractical. Instead, a **multi-tier resolution strategy** was implemented:

1. **Windows Start Menu `.lnk` shortcuts** — most reliable method, as `os.startfile()` on a `.lnk` opens the app exactly as a user double-click would.
2. **Windows Registry (App Paths)** — near-instant lookup of installed app locations.
3. **User-curated catalog** (`c:\app_catalog.json`) — 98 manually mapped app names with exact executable paths, created by scanning the user's specific setup.
4. **Full disk index** (`c:\full_disk_apps.json`) — 6,861 executables catalogued across the entire disk as a final fallback.

### Phase 5: Bringing Apps to Foreground with Win32 API

Even after fixing app launching, some apps (like Steam) would open in the background or minimized. The solution: a `_bring_app_to_front()` function using `win32gui.EnumWindows()` → `ShowWindow(SW_RESTORE)` → `SetForegroundWindow()`. This is called both:
- **Before launching** (to detect if the app is already running and just bring it forward)
- **After launching** (via a delayed daemon thread, to catch apps that take a second to render their window)

### Phase 6: Speech Sound-Alikes & Acoustic Aliases

Voice recognition often misinterprets app names. "Brave Browser" might be heard as "Brick Browser". "CapCut" becomes "Cape Cod". The `sound_alikes` dictionary was added to map common misheard variants to their correct targets.

Wake word phonetic variants were also expanded: `'jarvis'` → `'service'`, `'harvest'`, `'travis'`, `'javis'`, `'yarvis'`, `'darvis'`, `'charles'`.

### Phase 7: TTS on Every Response & Acoustic Feedback Suppression

**Every response is spoken aloud** via Windows SAPI.SpVoice (David voice) with pyttsx3 as fallback. This introduced a new problem: **acoustic feedback**. Jarvis speaks into the room, the microphone picks it up, transcribes it, and tries to execute it as a new command — an infinite loop.

**Fix:** An `is_speaking` flag on the `ButlerSpeaker` class. The voice daemon's `_loop()` checks this flag before capturing audio and skips mic input while Jarvis is speaking. A `_forward_command_once()` deduplication mechanism was also added to ignore repeated transcripts within a 12-second window.

### Phase 8: Indonesian Language Support

The `TranslationEngine` was added to support bilingual operation. Voice commands in Indonesian are automatically detected and translated to English before reaching the AI model. The model responds in English, and all responses stay in English (the user's preference).

### Phase 9: Duplicate Launch Protection & Cooldown

The LLM occasionally sends the same tool call twice in one turn (a known behavior with some model providers). A threading-safe cooldown system (`_claim_app_launch` with `_app_launch_lock`) was added: if the same app was launched within the last 12 seconds, the second launch is silently skipped. A separate `executed_calls` set in the agent prevents identical tool calls within a single request.

### Phase 10: PyInstaller Build & Desktop Shortcut

The final step: compiling everything into a standalone `.exe` using PyInstaller. Key challenges:
- **FLAC encoding crash**: PyInstaller bundles break `speech_recognition`'s FLAC encoder on Windows due to `[WinError 50]` on anonymous pipes. A monkey-patch (`_robust_get_flac_data`) was written to replace pipe-based FLAC conversion with isolated temporary files.
- **Hidden imports**: Many modules (customtkinter, win32com, win32gui, psutil, pyttsx3 drivers) needed explicit `--hidden-import` flags.
- **`sd` import in jarvis_ui.py**: The `sounddevice` library needed to be imported at function scope in the UI to avoid crashes.

The current binary is compiled to `dist\Jarvis\Jarvis.exe`. The VTuber MP4 assets and FFmpeg decoder are bundled with the app. **Startup is disabled** per user directive.

---

## ✨ Features

| Category | Capabilities |
|---|---|
| **Voice Control** | Continuous background listening, wake word detection, push-to-talk; Indonesian input is translated to English and Jarvis replies in English |
| **VTuber Character** | Medium portrait in the center panel, switches between idle and speaking MP4 loops, with a menu option for a floating window |
| **App Management** | Launch any app via 6-tier resolution, close apps by name, bring windows to foreground |
| **Web Operations** | Google search, open URLs, YouTube search & play, WhatsApp contacts, Discord channels |
| **File Operations** | Read, write, edit, append files anywhere on disk; scan directories with filters |
| **System Control** | CPU/RAM/disk/battery monitoring, process management, volume control, shutdown/restart/sleep/lock |
| **Reminders** | Timed voice + visual notification alerts |
| **Clipboard** | Read and write system clipboard |
| **Screenshots** | Capture desktop screenshots |
| **Persistent Memory** | SQLite-backed key-value notes that survive reboots |
| **Smart Persona** | Calm, sweet, and capable Japanese-American assistant; addresses the user as "Master" and replies in concise English |

---

## 🏗 Architecture Overview

```
┌──────────────────────────────────────────────────────────────┐
│                    J.A.R.V.I.S. Executive Deck               │
│                     (jarvis_ui.py - CustomTkinter)            │
│                                                              │
│  ┌─────────────┐  ┌──────────────┐  ┌────────────────────┐  │
│  │ Header Bar  │  │ Audio VU     │  │ Chat Viewport      │  │
│  │ + Mic Test  │  │ Meter Panel  │  │ (Dialogue Archive) │  │
│  └─────────────┘  └──────────────┘  └────────────────────┘  │
│  ┌──────────────────────────────────────────────────────┐    │
│  │ Command Bar: [🎙 PTT] [Input Field] [Execute ➢]     │    │
│  └──────────────────────────────────────────────────────┘    │
│  ┌──────────────────────────────────────────────────────┐    │
│  │ Quick Protocols: System | Screenshot | Recall | Web  │    │
│  └──────────────────────────────────────────────────────┘    │
└────────┬──────────────────────────┬──────────────────────────┘
         │                          │
         ▼                          ▼
┌─────────────────┐       ┌─────────────────────┐
│  JarvisAgent    │       │  JarvisVoiceDaemon  │
│  (agent.py)     │       │  (voice.py)         │
│                 │       │                     │
│ SYSTEM_PROMPT   │       │ MicrophoneManager   │
│ process()       │◄──────│ ButlerSpeaker       │
│ Safety Nets (5) │       │ Wake Word Detection │
│ Tool Chaining   │       │ Google STT API      │
└───────┬─────────┘       └─────────────────────┘
        │
        ▼
┌──────────────────────────────────────────┐
│  Tool Execution Engine (tools.py)        │
│  22 Tools: run_command, open_application,│
│  close_application, scan_files, search,  │
│  read/write/edit/append files, volume,   │
│  reminder, screenshot, remember/recall,  │
│  system_info, clipboard, shutdown, ...   │
└───────┬──────────────────────────────────┘
        │
        ▼
┌───────────────────┐    ┌──────────────────┐
│  Memory (SQLite)  │    │  Config (.yae/)  │
│  memory.py        │    │  config.py       │
│  - conversations  │    │  - API keys      │
│  - notes          │    │  - voice rate    │
└───────────────────┘    │  - mic device    │
                         │  - contacts      │
┌───────────────────┐    └──────────────────┘
│  TranslationEngine│
│  translation.py   │
│  Google Translate  │
│  ID ↔ EN          │
└───────────────────┘
```

### Data Flow

1. **User speaks** → Microphone captures audio → Google Web Speech API transcribes → Voice daemon forwards text to UI
2. **User types** → Text entered in command bar → Submitted to agent
3. **Agent processes** → System prompt + conversation history → LLM generates tool calls → Tools executed → Result fed back to LLM → Final text response returned
4. **Response rendered** → Displayed in chat viewport → Spoken aloud via SAPI TTS

---

## 📁 File Structure

```
c:\Cyber\ya-e-assistant\
├── main.py              # Entry point (GUI / --cli / --headless)
├── agent.py             # Cognitive core: system prompt, LLM orchestration, safety nets
├── tools.py             # 22 tool implementations (1,152 lines)
├── voice.py             # Audio capture, STT, TTS (503 lines)
├── vtuber-assets\       # while-silent.mp4 and while-talking-or-answering.mp4
├── jarvis_ui.py         # CustomTkinter executive deck GUI (656 lines)
├── memory.py            # SQLite persistent conversation + notes storage
├── config.py            # Configuration loader/saver with defaults
├── translation.py       # Google Translate bridge for bilingual support
├── requirements.txt     # Python dependency list
├── Jarvis.spec          # PyInstaller build specification
├── dist\Jarvis\         # Compiled standalone binary and bundled runtime
│   └── Jarvis.exe       # ← Run this
├── build\               # PyInstaller intermediate build files
└── vtuber-assets\       # Idle and answering character video loops

External Data Files:
├── c:\app_catalog.json       # 98 curated app name → exe path mappings
└── c:\full_disk_apps.json    # 6,861 discovered executables across all drives
```

---

## 🔍 Application Resolution — The 6-Tier Launcher

When the user says "Open Steam", Jarvis resolves the application through a cascading 6-tier system. Each tier is attempted in order; the first successful match wins.

### Pre-Processing
- **Input cleaning**: Strips prefixes (`"my "`, `"the "`, `"a "`, `"please "`), suffixes (`" app"`, `" application"`)
- **Sound-alike mapping**: `"brick browser"` → `brave`, `"cape cod"` → `capcut`, `"whats app"` → `whatsapp`
- **Foreground check**: `_bring_app_to_front()` uses `win32gui.EnumWindows` to check if the app is already running. If found, it's simply restored and brought to the foreground — no re-launch.
- **Duplicate cooldown**: A 12-second per-app cooldown prevents double launches from rapid model calls.

### Special Direct Handlers
Before the tier system, hardcoded handlers catch:
- **WhatsApp** → `os.startfile('whatsapp:')`
- **YouTube** → direct browser URL with search query
- **Spotify** → `spotify:search:` protocol
- **HTTP/HTTPS URLs** → `webbrowser.open()`

### The 6 Tiers

| Tier | Source | Method | Speed |
|------|--------|--------|-------|
| 1 | `c:\app_catalog.json` | Exact match, then substring match against 98 curated entries | ~1ms |
| 2 | `c:\full_disk_apps.json` | Exact match, then substring match against 6,861 executables | ~5ms |
| 3 | Start Menu Shortcuts | Walk `%ProgramData%\...\Start Menu\Programs` and `%APPDATA%\...\Start Menu\Programs` for `.lnk` files | ~20ms |
| 4 | Windows Registry | Query `HKCU\...\App Paths` and `HKLM\...\App Paths` for registered executables | ~2ms |
| 5 | System Map | Hardcoded map of 20+ common system executables (`notepad.exe`, `calc.exe`, `explorer.exe`, etc.) and URI protocols (`ms-settings:`, `ms-windows-store:`) | Instant |
| 6 | Shell Fallback | `os.startfile(clean)` — lets Windows figure it out | Varies |

After every successful launch, a **daemon thread** waits 1 second then calls `_bring_app_to_front()` to ensure the new window is visible.

---

## 🎙 Voice System

### Text-to-Speech (ButlerSpeaker)

- **Primary engine**: Windows SAPI.SpVoice COM interface via `win32com.client`
  - Voice: Prefers an installed US-English female voice; uses the Windows default if unavailable
  - Rate: Relaxed pacing (default: -2)
  - Volume: Configurable (default: 100)
- **Fallback engine**: `pyttsx3` (if SAPI COM fails)
- **Thread-safe**: All speech runs on a dedicated worker thread with a `queue.Queue`
- **Text cleaning**: Strips markdown, code blocks, URLs, emojis, and non-ASCII before speaking
- **Async support**: `speak_async()` for non-blocking speech (used by the UI), `speak()` for blocking speech

### Speech-to-Text (MicrophoneManager)

- **Audio capture**: `sounddevice` library with 44.1kHz, 16-bit PCM, mono
- **Voice Activity Detection**: RMS energy threshold (>140 = speech, below = silence)
- **Transcription**: Google Web Speech API (HTTP, no API key required)
  - Dual-language: Tries Indonesian (`id-ID`) first, then English (`en-US`)
  - Picks highest-confidence result
- **FLAC encoding patch**: Monkey-patched `speech_recognition.AudioData.get_flac_data` to use temp files instead of Windows pipes (fixes `[WinError 50]` in PyInstaller builds)

### Voice Daemon (JarvisVoiceDaemon)

- **Continuous loop**: Always listening in background thread
- **Wake words**: `jarvis`, `hey jarvis`, `alfred`, `service`, `harvest`, `travis`, `javis`, `yarvis`, `darvis`, `charles`, `dmv`, `united`, `office`, `assistant`
- **Wake word behavior**:
  - If command follows wake word (e.g., *"Jarvis open steam"*) → executes immediately
  - If wake word alone → speaks "At your command, Master." → listens for follow-up
- **Direct command mode**: Any speech ≥2 characters is forwarded to the UI, even without a wake word
- **Acoustic feedback suppression**: Skips microphone capture while `speaker.is_speaking == True`
- **Deduplication**: `_forward_command_once()` ignores identical commands within 12 seconds

---

## 🛠 Tool Catalog (22 Tools)

| Tool | Description |
|------|-------------|
| `run_command` | Execute any PowerShell command with 45-second timeout |
| `open_application` | Launch any Windows app via 6-tier resolver |
| `close_application` | Terminate running processes by name using psutil |
| `open_whatsapp_contact` | Open a configured WhatsApp contact's chat via `wa.me` |
| `open_discord_channel` | Open a configured Discord channel/invite URL |
| `open_url` | Navigate to a URL in the default browser |
| `search_web` | Google search in the default browser |
| `read_file` | Read file contents (truncated at 5,000 chars) |
| `write_file` | Create or overwrite a file with auto-directory creation |
| `edit_file` | Find and replace text within an existing file |
| `append_file` | Append text to end of file (creates if missing) |
| `scan_files` | Search files by keyword/extension with smart directory aliases (`downloads`, `desktop`, `cyber`, etc.) |
| `list_directory` | List all files and subdirectories with sizes |
| `system_info` | CPU, RAM, disk, battery, OS version, processor info |
| `manage_process` | List top-20 CPU-consuming processes or kill by name/PID |
| `clipboard` | Get or set Windows clipboard content |
| `set_volume` | Relative steps (`"down 3"`, `"up 5"`) via `VK_VOLUME_DOWN/UP` keybd_event, or absolute percentage (0–100) via PowerShell IAudioEndpointVolume COM |
| `set_reminder` | Background timer with SAPI voice alert + Windows MessageBox notification |
| `get_datetime` | Current local date, day of week, and time |
| `shutdown_system` | Shutdown, restart, sleep, or lock the computer |
| `take_screenshot` | Capture desktop via PIL.ImageGrab |
| `remember` / `recall` | Persistent SQLite key-value notes |

---

## ⚙️ Configuration

Configuration is stored at `~/.yae/config.json` (i.e., `C:\Users\<you>\.yae\config.json`).

```json
{
  "api_key": "sk-2105e07474cef465-36f39a-d1c35d7b",
  "base_url": "http://127.0.0.1:20128/v1",
  "model": "openrouter/openai/gpt-4o-mini",
  "fallback_model": "openrouter/meta-llama/llama-3.1-8b-instruct",
  "agent_name": "JARVIS",
  "voice_rate": 1,
  "voice_volume": 100,
  "mic_device_index": 2,
  "max_history": 50,
  "whatsapp_contacts": {},
  "discord_channels": {}
}
```

| Key | Description | Default |
|-----|-------------|---------|
| `api_key` | OpenAI-compatible API key | Local proxy key |
| `base_url` | LLM API endpoint | `http://127.0.0.1:20128/v1` |
| `model` | LLM model identifier | `openrouter/openai/gpt-4o-mini` |
| `voice_rate` | SAPI speech rate (integer) | `1` |
| `voice_volume` | SAPI speech volume (0–100) | `100` |
| `mic_device_index` | Sounddevice input device index | `2` (Realtek Array) |
| `max_history` | Max conversation messages retained | `50` |
| `whatsapp_contacts` | Map of contact names → phone numbers | `{}` |
| `discord_channels` | Map of channel names → URLs | `{}` |

---

## 📦 External Data Files

### `c:\app_catalog.json`

A manually curated JSON dictionary mapping **98 application names** to their exact executable paths. Created specifically for this machine.

```json
{
  "steam": "C:\\Program Files (x86)\\Steam\\steam.exe",
  "brave": "C:\\Program Files\\BraveSoftware\\Brave-Browser\\Application\\brave.exe",
  "discord": "C:\\Users\\surya\\AppData\\Local\\Discord\\Update.exe --processStart Discord.exe",
  "spotify": "C:\\Users\\surya\\AppData\\Roaming\\Spotify\\Spotify.exe",
  "capcut": "C:\\Users\\surya\\AppData\\Local\\CapCut\\Apps\\CapCut.exe",
  ...
}
```

### `c:\full_disk_apps.json`

An exhaustive JSON array containing **6,861 entries** — every `.exe` file discovered across the entire disk.

```json
[
  {
    "name": "Brave Browser",
    "filename": "brave.exe",
    "path": "C:\\Program Files\\BraveSoftware\\Brave-Browser\\Application\\brave.exe"
  },
  ...
]
```

Both files are loaded once and cached in memory by `_get_app_catalogs()`.

---

## 🚀 Build & Deployment

### Running from Source

```bash
# Install dependencies
pip install -r requirements.txt
pip install customtkinter sounddevice pywin32

# Run with GUI (default)
python main.py

# Run in CLI mode
python main.py --cli
```

### Building with PyInstaller

```bash
python -m PyInstaller --noconfirm Jarvis.spec
```

### Output

Compiled binary is at:
```
C:\Cyber\ya-e-assistant\dist\Jarvis\Jarvis.exe
```

A desktop shortcut (`J.A.R.V.I.S..lnk`) was created pointing to this executable.

**Startup is currently DISABLED** (user's preference).

---

## 🐛 Problems Encountered & How They Were Solved

### 1. Apps claimed "open" but never appeared
| Symptom | Jarvis says "Steam opened, enjoy!" but no window appears |
|---------|----------------------------------------------------------|
| **Root Cause** | `subprocess.Popen(app_name, shell=True)` silently fails for non-PATH apps; LLM hallucinated completion from stale chat history |
| **Fix** | Complete rewrite of `_open_application()` with 6-tier resolution using `os.startfile()`, `.lnk` shortcuts, Registry queries, and curated JSON catalogs |

### 2. Voice not appearing in UI
| Symptom | Speech captured in terminal but never shown in GUI |
|---------|---------------------------------------------------|
| **Root Cause** | Voice daemon only forwarded speech when a wake word was detected; all other speech was discarded |
| **Fix** | Forward all speech ≥2 chars to `on_command` → `_dispatch_instruction()` regardless of wake word |

### 3. Acoustic feedback loop
| Symptom | Jarvis speaks → microphone picks it up → processes as new command → infinite loop |
|---------|----------------------------------------------------------------------------------|
| **Root Cause** | No coordination between TTS output and microphone input |
| **Fix** | `is_speaking` flag on `ButlerSpeaker`; voice daemon skips capture while flag is True; 12-second deduplication window |

### 4. FLAC encoding crash in PyInstaller builds
| Symptom | `[WinError 50] The request is not supported` when transcribing speech |
|---------|-----------------------------------------------------------------------|
| **Root Cause** | `speech_recognition` uses anonymous pipe duplication which fails inside PyInstaller executables on Windows |
| **Fix** | Monkey-patched `AudioData.get_flac_data` to use temporary file I/O instead of pipes |

### 5. PowerShell `$_` variable escaping
| Symptom | PowerShell one-liners fail with cryptic errors |
|---------|------------------------------------------------|
| **Root Cause** | Python `subprocess` strips `$` from inline PowerShell commands |
| **Fix** | Use Python win32 APIs directly (e.g., `keybd_event` for volume) or write full PowerShell scripts with proper escaping |

### 6. Apps opening minimized/in background
| Symptom | App launches but stays in system tray or behind other windows |
|---------|--------------------------------------------------------------|
| **Root Cause** | `os.startfile()` doesn't guarantee foreground focus |
| **Fix** | `_bring_app_to_front()` using `win32gui.EnumWindows` + `SetForegroundWindow`, called both before launch (detect existing) and 1 second after launch (ensure visibility) |

### 7. LLM sending duplicate tool calls
| Symptom | Steam opens twice, or same command executes multiple times |
|---------|----------------------------------------------------------|
| **Root Cause** | Model provider occasionally resends identical tool call after receiving its result |
| **Fix** | `executed_calls` set tracks (tool_name, args_json) per request; `_claim_app_launch` with threading lock enforces 12-second cooldown per app |

---

## 📋 Dependencies

```
openai>=1.0.0
SpeechRecognition>=3.10.0
pyttsx3>=2.90
psutil>=5.9.0
pyperclip>=1.8.0
Pillow>=10.0.0
customtkinter
sounddevice
numpy
pywin32 (win32com, win32gui, win32con, win32api, win32process, pythoncom)
```

**Python Version**: 3.14+ (tested with `pythoncore-3.14-64`)
**Platform**: Windows 10/11 only (uses Win32 API, SAPI COM, Windows Registry)

---

## 📄 License

Personal project. Not currently licensed for distribution.

---

> *"All taken care of, Master. Take your time—I’m right here."*
