# AGENTS.md

Windows-only Python desktop assistant (voice + GUI), distributed as a per-user `Setup_Jarvis_<version>.exe`. Verified with the repo's own gates (no pytest framework): `.venv\Scripts\python.exe smoke_ui.py` must print `SMOKE UI: ALL PASS`, plus `py_compile` over `*.py`, a CLI smoke run, and the release-artifact identity scans.

## Running

- Interpreter: `.venv\Scripts\python.exe` (uv-managed, Python 3.14.8, deps exact-pinned in requirements.txt). The system `python`/`py` installs lack the deps.
- `python main.py` — GUI (default). `--cli` for terminal mode, `--no-voice` for GUI without the mic loop. There is no headless/service mode.
- GUI mode runs `_ensure_single_instance()`, which **kills every other running `Jarvis.exe` process** via psutil. Expect this when testing; it's intentional (duplicate voice daemons). It never kills itself or its parent.
- `python -m py_compile app_index.py agent.py config.py jarvis_ui.py main.py memory.py tools.py translation.py voice.py version.py` is the fast no-run gate.

## Architecture (single flat package, no subpackages)

- `version.py` — single version source; `Jarvis.spec` generates the exe version resource from it, `build_release.ps1` passes `/DAppVersion` to ISCC, and main.py logs it. One version per release: bump only in a dedicated release commit.
- `main.py` — logging bootstrap (rotating `data/logs/jarvis.log`), CLI guidance when unconfigured.
- `config.py` — `DATA_DIR = <app dir>/data`; DEFAULT_CONFIG ships empty `api_key`/`base_url`; atomic save (temp + `os.replace`); first run writes `data/README-CONFIG.txt`.
- `agent.py` — `JarvisAgent.process()`: LLM orchestration (`configured` flag; not-configured returns setup guidance instead of exceptions), `reconfigure()`, `test_connection()` (12 s single-shot probe used by the settings modal), safety nets that report the tool's REAL outcome.
- `tools.py` — 24 tools + import-time dispatch drift assert. To add a tool: `TOOLS` schema list, an `_impl()` function, and the `TOOL_FUNCTIONS` dict — the assert catches mistakes at import time.
- `app_index.py` — app catalog scanner (stdlib-only). Fast scan (registry App Paths + program roots + Start Menu .lnk), bounded deep pass (90 s/25k exe, cancel event), atomic merge writes, `record_launch()` auto-learn, `DEFAULT_SYSTEM_APPS` (source of Tier 5), `on_catalogs_changed` hook that `tools.py` registers to reset its launcher caches after a scan.
- `voice.py` — STT (sounddevice capture → Google Web Speech endpoint, languages from `stt_languages`), `JarvisVoiceDaemon` with config-sourced `wake_words` and a spoken 60 s-cooldown STT-outage notice, `ButlerSpeaker` (SAPI COM primary, pyttsx3 fallback, volume/rate clamped 0-100/-10..10). Contains the module-level monkey-patch `_robust_get_flac_data` — required for PyInstaller builds (`[WinError 50]`); don't remove it.
- `jarvis_ui.py` — CustomTkinter deck. Settings modal (`_open_settings_modal`, gear button, auto-open on first run) + app-scan dialog (`_open_app_scan_modal`: deep checkbox, live progress via `.after` marshalling, cancel). Imports `sounddevice` at function scope deliberately to avoid packaged-build crashes.
- `memory.py` — SQLite at `data/jarvis_memory.db`, thread-safe via lock.
- `translation.py` — Indonesian→English preprocessing / English→Indonesian replies via Google Translate; failure-tolerant.

## Data model — single folder

Everything mutable lives in `<app dir>\data\` (next to Jarvis.exe when frozen, next to main.py from source): `config.json`, `jarvis_memory.db`, `logs/jarvis.log`, `app_catalog.json`, `full_disk_apps.json`, `system_apps.json`, `README-CONFIG.txt`. Zero reads/writes outside it; `~/.yae`, `c:\app_catalog.json`, `C:\Cyber` and creator-machine paths are gone — if you see them appear, that's a regression.

## Deliberate runtime protections (do not "simplify" away)

- `_bring_app_to_front()` (`tools.py`) runs **both before and ~1-2 s after** launching apps; Tier 6 launches additionally auto-learn the confirmed exe path into `app_catalog.json`.
- 12-second per-app launch cooldown `_claim_app_launch` + `executed_calls` dedup in `agent.py` guard against duplicate LLM tool calls.
- Voice daemon skips mic capture while `speaker.is_speaking` is True (anti-feedback loop); 12-second transcript dedup; forwards any transcript ≥2 chars.
- `winreg.QueryValue` returns the value STRING — never write `val, _ = QueryValue(...)` (that iterated the path and always raised; it used to silently disable the registry launch tier).
- `config.py save_config()` writes to a temp file then `os.replace`.
- `_run_command` uses an argv list with `shell=False` so cmd.exe doesn't pre-mangle PowerShell metacharacters.

## Release / build

```
powershell -ExecutionPolicy Bypass -File build_release.ps1     # full: exe + stage + installer + checksums
powershell -ExecutionPolicy Bypass -File build_release.ps1 -SkipBuild   # installer only (after installing Inno Setup 6)
python -m PyInstaller --noconfirm Jarvis.spec                  # exe only
```

- `build_release.ps1` exit codes: 0 ok, 2 build OK but ISCC missing (install Inno Setup 6, rerun with -SkipBuild), 3 build/stage failure, 4 ISCC failure.
- Stage step strips `data/`, logs, `__pycache__`; installer.iss installs per-user to `{localappdata}\Programs\Jarvis` and preserves `data\` on uninstall/upgrade.
- Security gate before distributing: `.venv\Scripts\python.exe .superpowers\sdd\portable-setup\scan_artifacts.py` must print `IDENTITY SCAN: CLEAN` over dist/ + build_stage/ (sk- key shape, `.yae`, `yae`, `ya-e`, `C:\Cyber`, `surya`; openssh algorithm names + inside-ffmpeg hits are the known benign exceptions already filtered).
- New native-dependent imports go to `hiddenimports` in `Jarvis.spec`; new source modules (like app_index.py) go to both `datas` and `hiddenimports`.
- Inno Setup 6 may not be installed on dev machines; verify the .iss changes on a machine that has it or note the gap.

## Known limitation

The Google STT endpoint in voice.py uses SpeechRecognition's shared demo key (rate-limited at busy times). It is public, not a secret, but a personal key would be the formal fix. OS notices: the app speaks an outage warning at most once per 60 s.
