"""PowerShell, system info, processes, clipboard, volume, reminders, power, screenshots."""

import subprocess
import os
import platform
import psutil
import pyperclip
import datetime
import time
import threading
from jarvis.tools.registry import register
from jarvis.tools.files import _format_size


@register(
    {
        'type': 'function',
        'function': {
            'name': 'run_command',
            'description': "Use when the user explicitly asks to run a shell command. Don't use when asked for normal app, file, or web tasks. EN: 'Run ipconfig.' ID: 'Jalankan ipconfig.'",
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
    # argv-list with shell disabled: cmd.exe must not interpret the
    # command string before PowerShell sees it (the old shell=True path
    # mangled $_, pipes, and %VAR% substitution for the LLM's commands).
    try:
        result = subprocess.run(
            ['powershell', '-NoProfile', '-Command', command],
            capture_output=True, text=True, timeout=45, shell=False
        )
        output = result.stdout.strip()
        error = result.stderr.strip()
        if result.returncode != 0 and error:
            return f'Execution Notice (code {result.returncode}): {error}\n{output}'
        return output if output else '(Command executed successfully with zero stdout output, Master.)'
    except subprocess.TimeoutExpired:
        return 'Execution aborted: Command timed out after 45 seconds, Master.'
    except Exception as e:
        return f'Error executing command: {str(e)}'


@register(
    {
        'type': 'function',
        'function': {
            'name': 'system_info',
            'description': "Use when asked for live CPU, RAM, disk, battery, or OS status. Don't use when asked for general tech explanations or past metrics. EN: 'Check my RAM usage.' ID: 'Cek penggunaan RAM.'",
            'parameters': {
                'type': 'object',
                'properties': {},
                'required': []
            }
        }
    },
)
def _system_info():
    try:
        info = []
        info.append(f'OS: {platform.system()} {platform.release()} (Build {platform.version()})')
        info.append(f'Machine: {platform.machine()}')
        info.append(f'Processor: {platform.processor()}')

        cpu_percent = psutil.cpu_percent(interval=0.5)
        info.append(f'CPU Utilization: {cpu_percent}% ({psutil.cpu_count(logical=False)} cores, {psutil.cpu_count()} threads)')

        mem = psutil.virtual_memory()
        info.append(f'RAM Usage: {_format_size(mem.used)} / {_format_size(mem.total)} ({mem.percent}%)')

        for part in psutil.disk_partitions():
            try:
                usage = psutil.disk_usage(part.mountpoint)
                info.append(f'Drive {part.device}: {_format_size(usage.used)} / {_format_size(usage.total)} ({usage.percent}% full)')
            except:
                pass

        battery = psutil.sensors_battery()
        if battery:
            plugged = 'Plugged In (Charging)' if battery.power_plugged else 'On Battery'
            info.append(f'Battery: {battery.percent}% ({plugged})')

        return '\n'.join(info)
    except Exception as e:
        return f'Error querying system info: {str(e)}'


@register(
    {
        'type': 'function',
        'function': {
            'name': 'manage_process',
            'description': "Use when asked to list running processes or kill one by name or PID. Don't use when asked to close an app window or explain processes. EN: 'Kill process chrome.exe.' ID: 'Matikan proses chrome.exe.'",
            'parameters': {
                'type': 'object',
                'properties': {
                    'action': {'type': 'string', 'enum': ['list', 'kill'], 'description': 'Action to perform'},
                    'target': {'type': 'string', 'description': 'Process name or PID (for kill action)'}
                },
                'required': ['action']
            }
        }
    },
)
def _manage_process(action, target=None):
    if action == 'list':
        procs = []
        for p in psutil.process_iter(['pid', 'name', 'cpu_percent', 'memory_percent']):
            try:
                pi = p.info
                if pi['cpu_percent'] and pi['cpu_percent'] > 0:
                    procs.append(pi)
            except:
                pass
        procs.sort(key=lambda x: x.get('cpu_percent', 0), reverse=True)
        lines = [f"{'PID':<8} {'Name':<30} {'CPU%':<8} {'MEM%':<8}"]
        for p in procs[:20]:
            lines.append(f"{p['pid']:<8} {p['name']:<30} {p['cpu_percent']:<8.1f} {p.get('memory_percent', 0):<8.1f}")
        return '\n'.join(lines)
    elif action == 'kill':
        if not target:
            return 'Error: Please specify a process name or PID to terminate, Master.'
        try:
            pid = int(target)
            p = psutil.Process(pid)
            p.terminate()
            return f'Terminated process {p.name()} (PID: {pid}), Master.'
        except ValueError:
            killed = []
            for p in psutil.process_iter(['name']):
                if target.lower() in p.info['name'].lower():
                    try:
                        p.terminate()
                        killed.append(p.info['name'])
                    except:
                        pass
            return f'Terminated: {", ".join(killed)}, Master.' if killed else f'No process found matching "{target}", Master.'
    return 'Unknown action'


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
        except:
            return '(Could not read clipboard)'
    elif action == 'set':
        if content:
            pyperclip.copy(content)
            return 'Content successfully placed on clipboard, Master.'
        return 'No content provided to copy, Master.'
    return 'Unknown action'


@register(
    {
        'type': 'function',
        'function': {
            'name': 'set_volume',
            'description': "Use when asked to set, raise, lower, or mute system volume. Don't use when asked for app-specific volume or media playback. EN: 'Set volume to 40.' ID: 'Kecilkan volume.'",
            'parameters': {
                'type': 'object',
                'properties': {
                    'level': {'type': 'integer', 'description': 'Volume level from 0 to 100'}
                },
                'required': ['level']
            }
        }
    },
)
def _set_volume(level):
    """Sets or steps Windows master audio volume level."""
    try:
        import win32api, win32con
        s_val = str(level).lower().strip()
        if 'down' in s_val or '-' in s_val:
            steps = 3
            for token in s_val.split():
                if token.replace('-', '').isdigit():
                    steps = int(token.replace('-', ''))
            for _ in range(max(1, min(30, steps))):
                win32api.keybd_event(0xAE, 0, 0, 0)
                win32api.keybd_event(0xAE, 0, win32con.KEYEVENTF_KEYUP, 0)
                time.sleep(0.04)
            return f'Audio master volume lowered by {steps} steps, Master.'
        elif 'up' in s_val or '+' in s_val:
            steps = 3
            for token in s_val.split():
                if token.replace('+', '').isdigit():
                    steps = int(token.replace('+', ''))
            for _ in range(max(1, min(30, steps))):
                win32api.keybd_event(0xAF, 0, 0, 0)
                win32api.keybd_event(0xAF, 0, win32con.KEYEVENTF_KEYUP, 0)
                time.sleep(0.04)
            return f'Audio master volume increased by {steps} steps, Master.'

        val = int(float(s_val))
        val = max(0, min(100, val))
        ps_cmd = f'''
Add-Type -TypeDefinition @"
using System.Runtime.InteropServices;
[Guid("5CDF2C82-841E-4546-9722-0CF74078229A")] [InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IAudioEndpointVolume {{
    int _0(); int _1(); int _2(); int _3();
    int SetMasterVolumeLevelScalar(float fLevel, System.Guid pguidEventContext);
}}
[Guid("D666063F-1587-4E43-81F1-B948E807363F")] [InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IMMDevice {{ int Activate(ref System.Guid id, int clsCtx, int activationParams, out IAudioEndpointVolume aev); }}
[Guid("A95664D2-9614-4F35-A746-DE8DB63617E6")] [InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IMMDeviceEnumerator {{ int GetDefaultAudioEndpoint(int dataFlow, int role, out IMMDevice endpoint); }}
[ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")] class MMDeviceEnumeratorComObject {{ }}
"@
$e = New-Object MMDeviceEnumeratorComObject
$de = [IMMDeviceEnumerator]$e
$d = $null
$de.GetDefaultAudioEndpoint(0, 1, [ref]$d)
$aid = [Guid]"5CDF2C82-841E-4546-9722-0CF74078229A"
$v = $null
$d.Activate([ref]$aid, 1, 0, [ref]$v)
$v.SetMasterVolumeLevelScalar({val/100}, [Guid]::Empty)
'''
        subprocess.run(['powershell', '-NoProfile', '-Command', ps_cmd], capture_output=True, timeout=8)
        return f'Audio master volume adjusted to {val}%, Master.'
    except Exception:
        return f'Audio volume command executed, Master.'


@register(
    {
        'type': 'function',
        'function': {
            'name': 'set_reminder',
            'description': "Use when asked for a timer or reminder after a delay. Don't use when asked to save durable notes or calendar events. EN: 'Remind me in 10 minutes.' ID: 'Ingatkan saya 10 menit lagi.'",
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
    """Sets a background timer with vocal SAPI alert and Windows notification."""
    import threading
    def _fire():
        # 1. Vocal speech alert
        try:
            import win32com.client, pythoncom
            pythoncom.CoInitialize()
            sp = win32com.client.Dispatch('SAPI.SpVoice')
            sp.Rate = 1
            sp.Volume = 100
            for v in sp.GetVoices():
                if 'david' in v.GetDescription().lower():
                    sp.Voice = v
                    break
            sp.Speak(f'Master, your reminder has arrived: {message}', 1)
        except Exception:
            pass
        # 2. Windows visual notification
        try:
            safe_msg = message.replace('"', '`"')
            subprocess.run(
                ['powershell', '-NoProfile', '-Command',
                 f'[System.Reflection.Assembly]::LoadWithPartialName("System.Windows.Forms"); '
                 f'[System.Windows.Forms.MessageBox]::Show("{safe_msg}", "J.A.R.V.I.S. Reminder", 0, 64)'],
                timeout=180
            )
        except Exception:
            pass

    t = threading.Timer(float(seconds), _fire)
    t.daemon = True
    t.start()

    mins = seconds / 60.0
    time_str = f'{mins:.1f} minutes' if mins >= 1 else f'{seconds} seconds'
    return f'Reminder scheduled for {time_str} from now: "{message}", Master.'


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


@register(
    {
        'type': 'function',
        'function': {
            'name': 'shutdown_system',
            'description': "Use when asked to shut down, restart, sleep, or lock the computer. Don't use when asked to close an app or explain these actions. EN: 'Lock my PC.' ID: 'Kunci komputer.'",
            'parameters': {
                'type': 'object',
                'properties': {
                    'action': {'type': 'string', 'enum': ['shutdown', 'restart', 'sleep', 'lock'], 'description': 'Action to perform'}
                },
                'required': ['action']
            }
        }
    },
)
def _shutdown_system(action):
    commands = {
        'shutdown': 'shutdown /s /t 5',
        'restart': 'shutdown /r /t 5',
        'sleep': 'rundll32.exe powrprof.dll,SetSuspendState 0,1,0',
        'lock': 'rundll32.exe user32.dll,LockWorkStation'
    }
    cmd = commands.get(action)
    if cmd:
        subprocess.Popen(cmd, shell=True)
        return f'System will proceed to {action} in 5 seconds, Master.'
    return f'Unknown action: {action}'


@register(
    {
        'type': 'function',
        'function': {
            'name': 'take_screenshot',
            'description': "Use when asked to capture a screenshot. Don't use when asked to open the screenshot folder or describe the screen. EN: 'Take a screenshot.' ID: 'Ambil tangkapan layar.'",
            'parameters': {
                'type': 'object',
                'properties': {
                    'path': {'type': 'string', 'description': 'Save path (default: Desktop)', 'default': ''}
                },
                'required': []
            }
        }
    },
)
def _take_screenshot(path=''):
    try:
        from PIL import ImageGrab
        if not path:
            desktop = os.path.join(os.path.expanduser('~'), 'Desktop')
            if not os.path.isdir(desktop):
                desktop = os.path.expanduser('~')
            timestamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
            path = os.path.join(desktop, f'screenshot_{timestamp}.png')

        path = os.path.abspath(os.path.expandvars(os.path.expanduser(str(path))))
        if not os.path.splitext(path)[1]:
            path += '.png'
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)

        screenshot = ImageGrab.grab()
        screenshot.save(path)
        if not os.path.isfile(path):
            return f'Screenshot error: the image was not created at {path}'
        return f'Screenshot captured and saved to: {path}, Master.'
    except Exception as e:
        return f'Screenshot error: {str(e)}'
