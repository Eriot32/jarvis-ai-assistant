"""System, process, clipboard, volume, reminder, time, power, and screenshot tools."""

import ctypes
import datetime
import os
import subprocess
import threading
import time

import psutil
import pyperclip

from jarvis.tools.registry import get_policy_engine, register

_PROTECTED_PROCESS_STEMS = frozenset({
    'system', 'idle', 'registry', 'smss', 'csrss', 'wininit', 'services',
    'lsass', 'svchost', 'winlogon', 'dwm', 'fontdrvhost', 'sihost',
    'taskhostw', 'explorer',
})

def cancel_all_reminders() -> int:
    """Legacy no-op: reminders are now persisted in SQLite and managed by ReminderScheduler."""
    return 0


def _process_stem(name: str) -> str:
    clean = str(name or '').strip().lower()
    return clean[:-4] if clean.endswith('.exe') else clean


@register(
    {
        'type': 'function',
        'function': {
            'name': 'run_command',
            'description': "Use when asked to run a terminal or PowerShell command, or when no dedicated tool fits. Don't use when a dedicated app, file, web, or system tool fits. EN: 'Run ipconfig.' ID: 'Jalankan git status.'",
            'parameters': {
                'type': 'object',
                'properties': {
                    'command': {'type': 'string', 'description': 'The PowerShell command to execute'}
                },
                'required': ['command']
            }
        }
    },
)
def _run_command(command):
    """Executes a PowerShell command directly with a 45s timeout and no cmd.exe double-shell."""
    if not isinstance(command, str) or not command.strip():
        return 'Error: No command provided.'
    try:
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        result = subprocess.run(
            ['powershell', '-NoProfile', '-NonInteractive', '-Command', command],
            capture_output=True,
            text=True,
            timeout=45,
            encoding='utf-8',
            errors='replace',
            creationflags=flags,
        )
        output = result.stdout.strip()
        if result.stderr.strip():
            output += f'\n[STDERR]: {result.stderr.strip()}'
        if not output:
            output = (
                'Command executed successfully (no output).'
                if result.returncode == 0
                else f'Error: Command failed with exit code {result.returncode} (no output).'
            )
        elif result.returncode != 0:
            output = f'[Exit code {result.returncode}]\n{output}'

        if len(output) > 4000:
            output = output[:4000] + '\n... [Output truncated for brevity]'
        return output
    except subprocess.TimeoutExpired:
        return 'Error: Command timed out after 45 seconds.'
    except Exception as e:
        return f'Error executing command: {str(e)}'


@register(
    {
        'type': 'function',
        'function': {
            'name': 'system_info',
            'description': "Use when asked about CPU, RAM, disk, battery, or Windows hardware specs. Don't use when asked about running processes, date/time, or files. EN: 'Check my RAM usage.' ID: 'Cek baterai laptop.'",
            'parameters': {
                'type': 'object',
                'properties': {},
                'required': []
            }
        }
    },
)
def _system_info():
    import platform
    cpu_pct = psutil.cpu_percent(interval=0.5)
    cpu_cores = psutil.cpu_count(logical=False)
    cpu_threads = psutil.cpu_count(logical=True)
    mem = psutil.virtual_memory()
    uname = platform.uname()

    lines = [
        f'OS: {uname.system} {uname.release} (Build {uname.version})',
        f'Machine: {uname.machine}',
        f'Processor: {uname.processor}',
        f'CPU Utilization: {cpu_pct}% ({cpu_cores} cores, {cpu_threads} threads)',
        f'RAM Usage: {mem.used / (1024**3):.1f}GB / {mem.total / (1024**3):.1f}GB ({mem.percent}%)',
    ]

    for part in psutil.disk_partitions():
        try:
            usage = psutil.disk_usage(part.mountpoint)
            lines.append(f'Drive {part.device}: {usage.used / (1024**3):.1f}GB / {usage.total / (1024**3):.1f}GB ({usage.percent}% full)')
        except Exception:
            pass

    battery = psutil.sensors_battery()
    if battery:
        plug = 'Plugged In (Charging)' if battery.power_plugged else 'On Battery Power'
        lines.append(f'Battery: {battery.percent:.0f}% ({plug})')

    return '\n'.join(lines)


@register(
    {
        'type': 'function',
        'function': {
            'name': 'manage_process',
            'description': (
                "Use when asked to list, inspect, or kill Windows processes by name or PID. "
                "Don't use when asked to close a normal desktop app or view hardware specs. "
                "EN: 'Show Python processes.' ID: 'Lihat proses berjalan.'"
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'action': {
                        'type': 'string',
                        'enum': ['list', 'inspect', 'kill'],
                        'description': 'list: list/filter running processes; inspect: details for a PID or name; kill: terminate a single target process (Tier 2).',
                    },
                    'target': {
                        'type': 'string',
                        'description': 'Optional process name or PID to filter (list), inspect, or terminate (kill).',
                    },
                    'limit': {
                        'type': 'integer',
                        'description': 'Max processes to return for list (default 20, max 50).',
                    },
                    'offset': {
                        'type': 'integer',
                        'description': 'Pagination offset for list (default 0).',
                    },
                },
                'required': ['action'],
            },
        },
    },
)
def _manage_process(action, target=None, limit=20, offset=0):
    act = str(action or '').strip().lower()

    if act in ('list', 'inspect'):
        raw_target = str(target or '').strip()
        target_pid = None
        target_stem = ''
        if raw_target:
            try:
                target_pid = int(raw_target)
            except ValueError:
                target_stem = _process_stem(raw_target)

        procs = []
        for p in psutil.process_iter(['pid', 'name', 'cpu_percent', 'memory_percent', 'memory_info', 'exe']):
            try:
                pi = p.info
                p_name = pi.get('name') or ''
                if not p_name:
                    continue
                if target_pid is not None and pi.get('pid') != target_pid:
                    continue
                if target_stem and _process_stem(p_name) != target_stem and p_name.lower() != raw_target.lower():
                    continue
                procs.append(pi)
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue
            except Exception:
                continue

        if not procs:
            if raw_target:
                return f'No running process found matching "{raw_target}".'
            return 'No running processes found.'

        procs.sort(
            key=lambda x: (float(x.get('cpu_percent') or 0.0), float(x.get('memory_percent') or 0.0)),
            reverse=True,
        )
        eff_limit = max(1, min(50, int(limit or 20)))
        eff_offset = max(0, int(offset or 0))
        page = procs[eff_offset:eff_offset + eff_limit]

        lines = [
            f"Showing {eff_offset + 1}-{eff_offset + len(page)} of {len(procs)} process(es):",
            f"{'PID':<8} {'Name':<26} {'CPU%':<7} {'MEM%':<7} {'RSS(MB)':<9} {'Path'}",
        ]
        for p in page:
            cpu_v = float(p.get('cpu_percent') or 0.0)
            mem_v = float(p.get('memory_percent') or 0.0)
            mem_info = p.get('memory_info')
            rss_mb = (mem_info.rss / (1024 * 1024)) if mem_info and getattr(mem_info, 'rss', None) is not None else 0.0
            exe_path = str(p.get('exe') or '<inaccessible>')
            if len(exe_path) > 60:
                exe_path = '...' + exe_path[-57:]
            lines.append(
                f"{p['pid']:<8} {str(p['name'])[:26]:<26} {cpu_v:<7.1f} {mem_v:<7.1f} {rss_mb:<9.1f} {exe_path}"
            )
        return '\n'.join(lines)

    if act == 'kill':
        raw_target = str(target or '').strip()
        if not raw_target:
            return 'FAILED: Please specify a process name or PID to terminate.'

        def _terminate_verified(proc: psutil.Process, expected_create_time: float | None) -> str:
            p_name = proc.name() if callable(getattr(proc, 'name', None)) else (getattr(proc, 'info', {}) or {}).get('name', '')
            pid_val = getattr(proc, 'pid', None)
            if pid_val is None:
                pid_val = (getattr(proc, 'info', {}) or {}).get('pid')
            if pid_val in (0, 4, os.getpid()) or _process_stem(p_name) in _PROTECTED_PROCESS_STEMS:
                return f'FAILED: Refusing to terminate protected Windows system process "{p_name}" (PID {pid_val}).'
            if expected_create_time is not None:
                try:
                    if abs(proc.create_time() - expected_create_time) > 0.01:
                        return f'FAILED: Process identity changed (PID {pid_val} was reused); aborting termination.'
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    return f'FAILED: Process PID {pid_val} disappeared or became inaccessible before termination.'
            proc.terminate()
            gone, alive = psutil.wait_procs([proc], timeout=2.0)
            if proc in alive:
                return f'FAILED: Process {p_name} (PID {pid_val}) did not exit within 2.0s timeout.'
            return f'SUCCESS: Process {p_name} (PID {pid_val}) terminated.'

        try:
            pid = int(raw_target)
            if pid in (0, 4, os.getpid()):
                return f'FAILED: Refusing to terminate protected PID {pid}.'
            p = psutil.Process(pid)
            ct = None
            try:
                ct = p.create_time()
            except (psutil.AccessDenied, psutil.ZombieProcess):
                ct = None
            return _terminate_verified(p, ct)
        except ValueError:
            target_stem = _process_stem(raw_target)
            if not target_stem:
                return 'FAILED: Invalid process name.'
            if target_stem in _PROTECTED_PROCESS_STEMS:
                return f'FAILED: "{raw_target}" is a protected Windows system process and cannot be terminated.'

            matches = []
            for p in psutil.process_iter(['pid', 'name', 'exe', 'create_time']):
                try:
                    p_name = p.info.get('name') or ''
                    if _process_stem(p_name) == target_stem:
                        matches.append((p, p_name, p.info.get('exe') or '<inaccessible>', p.info.get('create_time')))
                except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                    continue
                except Exception:
                    continue

            if not matches:
                return f'FAILED: No process found matching "{raw_target}".'
            if len(matches) > 1:
                opts = ', '.join(f"{name} (PID {proc.pid})" for proc, name, _, _ in matches[:10])
                return (
                    f'FAILED: Multiple processes ({len(matches)}) match "{raw_target}": {opts}. '
                    'Specify the exact PID to terminate.'
                )
            proc, _, _, ct = matches[0]
            try:
                return _terminate_verified(proc, ct)
            except psutil.NoSuchProcess:
                return f'FAILED: Process "{raw_target}" exited before termination.'
            except psutil.AccessDenied:
                return f'FAILED: Access denied when attempting to terminate "{raw_target}" (PID {proc.pid}).'
        except psutil.NoSuchProcess:
            return f'FAILED: No process found with PID {raw_target}.'
        except psutil.AccessDenied:
            return f'FAILED: Access denied when attempting to terminate PID {raw_target}.'
        except psutil.ZombieProcess:
            return f'FAILED: Process PID {raw_target} is a zombie process.'
        except Exception as exc:
            return f'FAILED: Process could not be terminated. Reason: {exc}'

    return f'FAILED: Unknown manage_process action "{action}". Use list, inspect, or kill.'

    return f'Error: Unknown action "{action}".'


@register(
    {
        'type': 'function',
        'function': {
            'name': 'clipboard',
            'description': "Use when asked to read or copy clipboard text. Don't use when asked for files, notes, or typed text. EN: 'Copy this to my clipboard.' ID: 'Salin ini ke clipboard.'",
            'parameters': {
                'type': 'object',
                'properties': {
                    'action': {'type': 'string', 'enum': ['get', 'set'], 'description': 'Get or set clipboard'},
                    'content': {'type': 'string', 'description': 'Content to copy (for set action)'}
                },
                'required': ['action']
            }
        }
    },
)
def _clipboard(action, content=None):
    if action == 'get':
        try:
            return pyperclip.paste() or '(Clipboard is currently empty, Master.)'
        except Exception as exc:
            return f'Error reading clipboard: {exc}'
    elif action == 'set':
        if content:
            try:
                pyperclip.copy(content)
                return 'Content successfully placed on clipboard, Master.'
            except Exception as exc:
                return f'Error writing clipboard: {exc}'
        return 'No content provided to copy, Master.'
    return f'Error: Unknown clipboard action "{action}".'


@register(
    {
        'type': 'function',
        'function': {
            'name': 'get_volume',
            'description': (
                "Use when asked for the current Windows system volume, mute state, or active audio output device. "
                "Don't use when asked to change volume or mute. "
                "EN: 'What is my current volume?' ID: 'Berapa volume sekarang?'"
            ),
            'parameters': {
                'type': 'object',
                'properties': {},
                'required': [],
            },
        },
    },
)
def _get_volume():
    """Reads the current Windows master audio volume, mute state, and active playback device."""
    from jarvis.tools.audio import AudioControlError, get_master_volume

    try:
        info = get_master_volume()
        mute_str = 'muted' if info['muted'] else 'unmuted'
        return (
            f"Windows system master volume is {info['level']}% ({mute_str}) "
            f"on {info['device_name']}."
        )
    except AudioControlError as exc:
        return f'FAILED: Could not read Windows system master volume. Reason: {exc}'
    except Exception as exc:
        return f'FAILED: Could not read Windows system master volume. Reason: {exc}'


@register(
    {
        'type': 'function',
        'function': {
            'name': 'set_volume',
            'description': (
                "Use when asked to set, increase, decrease, mute, or unmute Windows system volume. "
                "Don't use when asked for mic mute, app volume, or media playback. "
                "EN: 'Set volume to 40%.' ID: 'Kecilkan volume.'"
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'action': {
                        'type': 'string',
                        'enum': ['set', 'increase', 'decrease', 'mute', 'unmute'],
                        'description': (
                            "Operation to perform: 'set' for absolute level (0-100), "
                            "'increase' or 'decrease' for relative percentage-point change, "
                            "'mute' or 'unmute' for Windows output mute."
                        ),
                    },
                    'level': {
                        'type': 'integer',
                        'description': 'Target absolute volume (0 to 100) when action is "set".',
                    },
                    'delta': {
                        'type': 'integer',
                        'description': 'Relative percentage-point change (1 to 100) when action is "increase" or "decrease".',
                    },
                },
                'required': [],
            },
        },
    },
)
def _set_volume(action='set', level=None, delta=None):
    """Sets, adjusts, mutes, or unmutes Windows master audio volume with read-back verification."""
    from jarvis.tools.audio import (
        AudioControlError,
        get_master_volume,
        set_master_mute,
        set_master_volume,
    )

    try:
        act = str(action or 'set').strip().lower()
        if act not in ('set', 'increase', 'decrease', 'mute', 'unmute'):
            return f"FAILED: Invalid volume action '{action}'. Use set, increase, decrease, mute, or unmute."

        if act == 'mute':
            res = set_master_mute(True)
            if not res['muted']:
                return 'VERIFICATION FAILED: Requested mute, but Windows still reports unmuted.'
            return f"SUCCESS: Windows system master audio is now muted (volume {res['level']}%) on {res['device_name']}."

        if act == 'unmute':
            res = set_master_mute(False)
            if res['muted']:
                return 'VERIFICATION FAILED: Requested unmute, but Windows still reports muted.'
            return f"SUCCESS: Windows system master audio is now unmuted (volume {res['level']}%) on {res['device_name']}."

        if act in ('increase', 'decrease'):
            raw_delta = delta if delta is not None else level
            if raw_delta is None:
                raw_delta = 10
            try:
                step = int(float(raw_delta))
            except (TypeError, ValueError):
                return f"FAILED: Invalid volume delta '{raw_delta}'."
            if step <= 0:
                return f"FAILED: Volume delta must be positive, got {step}."
            current = get_master_volume()
            baseline = current['level']
            target = baseline + step if act == 'increase' else baseline - step
            target = max(0, min(100, target))
        else:
            if level is None:
                return "FAILED: 'level' (0-100) is required when action is 'set'."
            try:
                target = int(float(level))
            except (TypeError, ValueError):
                return f"FAILED: Invalid volume level '{level}'."
            target = max(0, min(100, target))

        res = set_master_volume(target)
        actual = res['level']
        if abs(actual - target) > 2:
            return f"VERIFICATION FAILED: Requested {target}%, Windows reports {actual}% on {res['device_name']}."
        mute_note = ' (muted)' if res['muted'] else ''
        return f"SUCCESS: Windows system master volume is now {actual}%{mute_note} on {res['device_name']}."
    except AudioControlError as exc:
        return f'FAILED: Windows system master volume could not be changed. Reason: {exc}'
    except Exception as exc:
        return f'FAILED: Windows system master volume could not be changed. Reason: {exc}'


def _deliver_reminder_notification(clean_message: str) -> None:
    """Display reminder using pure Win32 Unicode API — never invokes PowerShell or a shell."""
    try:
        MB_ICONINFORMATION = 0x00000040
        MB_TOPMOST = 0x00040000
        ctypes.windll.user32.MessageBoxW(
            0,
            str(clean_message),
            'J.A.R.V.I.S. Reminder',
            MB_ICONINFORMATION | MB_TOPMOST,
        )
    except Exception:
        pass


@register(
    {
        'type': 'function',
        'function': {
            'name': 'set_reminder',
            'description': "Use when asked for a brief ephemeral countdown timer in seconds without saving a reminder. Don't use when setting reminders (use create_reminder). EN: 'Set a 30 second timer.' ID: 'Pasang timer 30 detik.'",
            'parameters': {
                'type': 'object',
                'properties': {
                    'message': {'type': 'string', 'description': 'Reminder message (e.g. "Meeting with team", "Take break")'},
                    'seconds': {'type': 'integer', 'description': 'Time in seconds from now (e.g. 60 for 1m, 300 for 5m, 1800 for 30m)'}
                },
                'required': ['message', 'seconds']
            }
        }
    },
)
def _set_reminder(message, seconds):
    """Legacy compatibility wrapper that persists reminders in SQLite via ReminderStore."""
    from datetime import timedelta
    from jarvis.tools.reminders import _get_store, _get_scheduler

    clean_msg = str(message or '').replace('\x00', '').strip()
    if not clean_msg:
        return 'Error: Reminder message cannot be empty.'
    if len(clean_msg) > 500:
        clean_msg = clean_msg[:500]

    try:
        delay = float(seconds)
    except (TypeError, ValueError):
        return 'Error: Reminder duration must be a positive number of seconds.'

    if delay <= 0 or delay > 86400:
        return 'Error: Reminder duration must be between 1 and 86400 seconds (24 hours).'

    store = _get_store()
    scheduled_dt = store._now_fn() + timedelta(seconds=delay)
    store.create_reminder(
        title=clean_msg,
        scheduled_dt=scheduled_dt,
        description='',
        recurrence='',
        notify_desktop=True,
        notify_voice=True,
    )
    _get_scheduler().wake()

    mins = delay / 60.0
    time_str = f'{mins:.1f} minutes' if mins >= 1 else f'{delay:g} seconds'
    return f'Reminder scheduled for {time_str} from now: "{clean_msg}", Master.'


@register(
    {
        'type': 'function',
        'function': {
            'name': 'get_datetime',
            'description': "Use when asked for the current date, day, or time. Don't use when asked for time zones, durations, or historical dates. EN: 'What time is it?' ID: 'Jam berapa sekarang?'",
            'parameters': {
                'type': 'object',
                'properties': {},
                'required': []
            }
        }
    },
)
def _get_datetime():
    now = datetime.datetime.now()
    return now.strftime('%A, %B %d, %Y at %I:%M:%S %p')


def _lock_workstation() -> bool:
    return bool(ctypes.windll.user32.LockWorkStation())


def _suspend_system() -> bool:
    # SetSuspendState(bHibernate=0, bForce=0, bWakeupEventsDisabled=0)
    return bool(ctypes.windll.powrprof.SetSuspendState(0, 0, 0))


@register(
    {
        'type': 'function',
        'function': {
            'name': 'shutdown_system',
            'description': (
                "Use when asked to lock, sleep, shut down, restart, or cancel a scheduled shutdown/restart of Windows. "
                "Don't use when asked to close an app or explain these actions. "
                "EN: 'Lock my PC.' / 'Cancel shutdown.' ID: 'Kunci komputer.'"
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'action': {
                        'type': 'string',
                        'enum': ['shutdown', 'restart', 'sleep', 'lock', 'cancel'],
                        'description': 'Power action to perform (cancel aborts a pending scheduled shutdown/restart).',
                    },
                    'delay_seconds': {
                        'type': 'integer',
                        'description': 'Optional delay in seconds (0-86400) for shutdown or restart (default 5).',
                    },
                },
                'required': ['action'],
            },
        },
    },
)
def _shutdown_system(action, delay_seconds=5):
    act = str(action or '').strip().lower()
    try:
        if act == 'lock':
            if _lock_workstation():
                return 'SUCCESS: Windows accepted the lock request.'
            return 'FAILED: Windows rejected the lock request.'

        if act == 'sleep':
            if _suspend_system():
                return 'SUCCESS: Windows accepted the sleep request.'
            return 'FAILED: Windows rejected the sleep request.'

        if act == 'cancel':
            flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
            res = subprocess.run(
                ['shutdown', '/a'],
                capture_output=True,
                text=True,
                timeout=10,
                creationflags=flags,
            )
            if res.returncode != 0:
                err = (res.stderr or res.stdout or '').strip()
                return f'FAILED: Could not cancel scheduled shutdown/restart. Reason: {err or f"exit code {res.returncode}"}'
            return 'SUCCESS: Scheduled Windows shutdown/restart has been cancelled.'

        if act in ('shutdown', 'restart'):
            try:
                delay = int(5 if delay_seconds is None else delay_seconds)
            except (TypeError, ValueError):
                return f"FAILED: Invalid delay_seconds '{delay_seconds}'."
            if delay < 0 or delay > 86400:
                return f'FAILED: delay_seconds must be between 0 and 86400, got {delay}.'
            flag = '/s' if act == 'shutdown' else '/r'
            flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
            res = subprocess.run(
                ['shutdown', flag, '/t', str(delay)],
                capture_output=True,
                text=True,
                timeout=10,
                creationflags=flags,
            )
            if res.returncode != 0:
                err = (res.stderr or res.stdout or '').strip()
                return f'FAILED: Windows rejected the {act} request. Reason: {err or f"exit code {res.returncode}"}'
            label = 'Shutdown' if act == 'shutdown' else 'Restart'
            return f'SUCCESS: {label} has been scheduled in {delay} second(s).'
    except Exception as exc:
        return f'FAILED: Windows rejected the {act} request. Reason: {exc}'
    return f'FAILED: Unknown power action "{action}".'


@register(
    {
        'type': 'function',
        'function': {
            'name': 'take_screenshot',
            'description': "Use when asked to capture a screenshot. Don't use when asked to open the screenshot folder or describe the screen. EN: 'Take a screenshot.' ID: 'Ambil tangkapan layar.'",
            'parameters': {
                'type': 'object',
                'properties': {
                    'path': {'type': 'string', 'description': 'Save path (default: approved workspace screenshots)', 'default': ''}
                },
                'required': []
            }
        }
    },
)
def _take_screenshot(path=''):
    try:
        from PIL import ImageGrab
        policy = get_policy_engine().path_policy
        if not path or not str(path).strip():
            ws = policy.get_approved_workspaces()[0]
            timestamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
            path = os.path.join(ws, 'screenshots', f'screenshot_{timestamp}.png')

        raw = str(path).strip()
        if not os.path.splitext(raw)[1]:
            raw += '.png'

        check = policy.validate_write(raw)
        if not check.allowed:
            return f'Screenshot error: {check.reason}'

        resolved = check.resolved_path
        parent = os.path.dirname(resolved)
        if parent:
            os.makedirs(parent, exist_ok=True)

        screenshot = ImageGrab.grab()
        screenshot.save(resolved)
        if not os.path.isfile(resolved):
            return f'Screenshot error: the image was not created at {resolved}'
        return f'Screenshot captured and saved to: {resolved}, Master.'
    except Exception as e:
        return f'Screenshot error: {str(e)}'
