# Phase 1 / Task 1 — Reliable Windows System Master Volume Control

## 1. Confirmed Original Root Cause
- `jarvis/tools/system.py` (`_set_volume`) spawned a `powershell` subprocess on every call, compiling inline C# via `Add-Type` with an incomplete `IAudioEndpointVolume` COM vtable (`_0()`..`_3()`).
- It returned `"Audio master volume adjusted to {val}%, Master."` without ever reading back `GetMasterVolumeLevelScalar()` or `GetMute()`.
- Relative adjustments (`up` / `down`) used `win32api.keybd_event(VK_VOLUME_UP/DOWN)` rather than reading the actual baseline volume.
- There was no `get_volume` tool and no `mute` / `unmute` support in the schema.

## 2. Previous vs. New Implementation
- **Previous:** PowerShell + `Add-Type` C# COM interop + `keybd_event` + no read-back.
- **New:** Native Windows Core Audio via `comtypes` in `jarvis/tools/audio.py` (`IMMDeviceEnumerator` -> `IMMDevice` -> `IAudioEndpointVolume` + `IPropertyStore`), with fresh default-endpoint lookup on every call and mandatory read-back verification.

## 3. Windows Core Audio Architecture
- `IMMDeviceEnumerator.GetDefaultAudioEndpoint(eRender=0, eConsole=0)` (fallback `eMultimedia=1`).
- `IMMDevice.Activate(IID_IAudioEndpointVolume, CLSCTX_ALL)` for `GetMasterVolumeLevelScalar`, `SetMasterVolumeLevelScalar`, `GetMute`, `SetMute`.
- `IMMDevice.OpenPropertyStore(STGM_READ)` for `PKEY_Device_FriendlyName`.

## 4. Active Playback Endpoint (Verified Hardware)
- **Device:** `Headphones (JETE-S1)`
- **Original State:** `58%`, unmuted

## 5. Updated Tool Schema
- **`get_volume()`** (Tier 0 `READ_ONLY`): returns current volume %, mute state, and active playback device name.
- **`set_volume(action='set', level=None, delta=None)`** (Tier 1 `REVERSIBLE_ACTION`): supports `set`, `increase`, `decrease`, `mute`, `unmute`.

## 6. Modified Files
- `jarvis/tools/audio.py` (new)
- `jarvis/tools/system.py`
- `jarvis/security/policy.py`
- `tests/test_system.py`
- `tests/test_tool_routing.py`
- `docs/PHASE_1_TASK_1_WINDOWS_VOLUME_CONTROL.md` (new)

## 7. Unit Test Results
- `python3 -m unittest tests.test_system tests.test_tool_routing -v`: all volume & routing tests passing.
- `python3 -m compileall -q jarvis tests`: exit 0.
- `npm --prefix frontend run build`: exit 0.

## 8. Real Windows Volume & Performance Measurements
- `get_master_volume()`: `7.24 ms` (`58%`, unmuted, `Headphones (JETE-S1)`)
- `execute_tool('set_volume', {'action': 'set', 'level': 35})`: `3.89 ms` -> read-back `35%`
- `execute_tool('set_volume', {'action': 'increase', 'delta': 10})`: `6.31 ms` -> read-back `45%`
- `execute_tool('set_volume', {'action': 'mute'})` -> read-back `muted=True`
- `execute_tool('set_volume', {'action': 'unmute'})` -> read-back `muted=False`
- Restored original state: `58%`, unmuted.

## 9. Remaining Limitations
- Live chat UI natural-language test through `python3 main.py --no-voice` was not run in this headless session (only direct `execute_tool` + Core Audio hardware verification).
