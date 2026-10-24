# AGENTS.md

Windows-only Python desktop assistant (voice + GUI). Python 3.14. No tests, linters, typecheckers, or CI exist — the only verification is running the app (`python main.py` or `python main.py --cli`).

## Running

- `python main.py` — GUI (default). `--cli` for terminal mode, `--no-voice` for UI without the mic loop.
- Note: the `main.py` docstring mentions `--headless`, but argparse does not implement it. Don't rely on it.
- Installing `requirements.txt` alone is not sufficient; also install `customtkinter sounddevice pywin32` if imports fail (README pattern, though all three are in requirements.txt now).
- `python main.py` (GUI mode) runs `_ensure_single_instance()`, which **kills every running `Jarvis.exe` process** on the machine via psutil. Expect this when testing; it's intentional (duplicate voice daemons).

## Architecture (single flat package, no subpackages)

- `main.py` — entry point; wires `config.py` → `JarvisAgent` → `jarvis_ui.run_executive_deck()`.
- `agent.py` — `JarvisAgent.process()`: LLM orchestration (OpenAI SDK against an OpenAI-compatible endpoint), plus `_try_safety_net()` pattern-matched fallbacks that invoke tools directly when the model omits tool_calls. Tool chaining loop lives here.
- `tools.py` — 23 tools. To add a tool, touch **three** places: the `TOOLS` OpenAI function-schema list, the `_name()` implementation function, and the `TOOL_FUNCTIONS` dispatch dict at the bottom of the file.
- `voice.py` — STT (sounddevice capture → Google Web Speech API, dual id-ID/en-US) and TTS (`ButlerSpeaker`: Win32 SAPI COM primary, pyttsx3 fallback, dedicated speech thread). Contains the module-level monkey-patch `_robust_get_flac_data` replacing `sr.AudioData.get_flac_data` — required for PyInstaller builds (`[WinError 50]`); don't remove it.
- `jarvis_ui.py` — CustomTkinter GUI (`JarvisExecutiveDeck`); imports `sounddevice` at function scope deliberately to avoid packaged-build crashes.
- `memory.py` — SQLite (conversations + notes) at `~/.yae/yae_memory.db`, thread-safe via lock.
- `translation.py` — Indonesian→English preprocessing / English→Indonesian replies via Google Translate; failure-tolerant (outage must not break voice commands).
- `vtuber-assets/` — MP4 video loops bundled by `Jarvis.spec`; if missing, the GUI has fallback handling.

## External machine-specific files (not in repo)

- `~/.yae/config.json` — API key, `base_url` (local proxy `http://127.0.0.1:20128/v1`), model, mic index, WhatsApp/Discord contact maps. Defaults are hard-coded in `config.py` (including a placeholder API key); `localhost` in `base_url` is force-rewritten to `127.0.0.1` to avoid DNS stalls.
- `c:\app_catalog.json` (curated name→exe map) and `c:\full_disk_apps.json` (disk-wide exe index) — feeds the 6-tier `_open_application()` resolver; falls back to a copy next to the repo file if `c:\` copies are missing.
- Real behavior depends on these files existing on the user's machine; don't assume defaults work on a fresh setup.

## Deliberate runtime protections (do not "simplify" away)

- `_bring_app_to_front()` (`tools.py`) is called **both before and ~1s after** launching apps — `os.startfile` alone leaves apps in the tray/background.
- 12-second per-app launch cooldown `_claim_app_launch` + `executed_calls` dedup in `agent.py` guard against duplicate LLM tool calls.
- Voice daemon forwards any transcript ≥2 chars to the UI regardless of wake word, but skips mic capture while `speaker.is_speaking` is True (anti-feedback-loop); 12-second transcript dedup (`_forward_command_once`).
- `config.py save_config()` writes to a temp file then `os.replace` — direct truncation of `config.json` has corrupted settings before.

## Build

```
python -m PyInstaller --noconfirm Jarvis.spec
```

Output: `dist/Jarvis/Jarvis.exe` (onedir build; `dist/` is committed to the repo). Hidden imports and `collect_all('customtkinter')` / `collect_all('imageio_ffmpeg')` are required — add new native-dependent imports to `hiddenimports` in `Jarvis.spec`. Pocketsphinx data and non-Windows FLAC binaries are stripped in the spec to keep the bundle small.
