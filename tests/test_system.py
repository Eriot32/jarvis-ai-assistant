"""Unit tests for system and screenshot tools."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests._platform import ensure_winreg_stub
ensure_winreg_stub()

from jarvis.tools import system


class ScreenshotTests(unittest.TestCase):
    def test_screenshot_creates_parent_directory_and_saves_png(self):
        class FakeScreenshot:
            def save(self, path):
                self.saved_path = path
                Path(path).write_bytes(b"fake-png")

        fake = FakeScreenshot()

        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "nested" / "capture.png"

            with patch("PIL.ImageGrab.grab", return_value=fake):
                result = system._take_screenshot(str(target))

            self.assertIn("Screenshot captured and saved", result)
            self.assertTrue(target.is_file())
            self.assertEqual(fake.saved_path, str(target))

    def test_capture_failure_is_reported(self):
        with patch(
            "PIL.ImageGrab.grab",
            side_effect=RuntimeError("desktop unavailable")
        ):
            result = system._take_screenshot("capture.png")

        self.assertIn("Screenshot error: desktop unavailable", result)

    def test_missing_extension_defaults_to_png(self):
        class FakeScreenshot:
            def save(self, path):
                Path(path).write_bytes(b"fake-png")

        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "capture"

            with patch("PIL.ImageGrab.grab", return_value=FakeScreenshot()):
                result = system._take_screenshot(str(target))

            self.assertIn("Screenshot captured and saved", result)
            self.assertTrue(Path(str(target) + ".png").is_file())


class ReminderSecurityTests(unittest.TestCase):
    def tearDown(self):
        if hasattr(system, "cancel_all_reminders"):
            system.cancel_all_reminders()

    def test_malicious_reminder_strings_never_invoke_powershell_or_expand_dollars(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import MagicMock
        from jarvis.reminders import ReminderStore
        import jarvis.tools.reminders as rem_tools

        malicious_payloads = [
            '$(calc.exe); Remove-Item -Recurse C:\\',
            '"; Start-Process cmd; "',
            'Pay $50 rent $(whoami)',
            '`nInvoke-Expression "evil"',
        ]

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            store = ReminderStore(db_path=str(Path(tmpdir) / "reminders.sqlite3"))
            fake_scheduler = MagicMock()
            try:
                with patch.object(rem_tools, "_get_store", return_value=store), \
                     patch.object(rem_tools, "_get_scheduler", return_value=fake_scheduler), \
                     patch.object(system.threading, "Timer") as mock_timer:
                    for payload in malicious_payloads:
                        with self.subTest(payload=payload), \
                             patch.object(system.subprocess, "run") as mock_run, \
                             patch.object(system.subprocess, "Popen") as mock_popen:
                            out = system._set_reminder(payload, 60)
                            self.assertIn("Reminder scheduled", out)
                            mock_run.assert_not_called()
                            mock_popen.assert_not_called()
                    mock_timer.assert_not_called()

                stored_titles = [r["title"] for r in store.list_reminders(status="pending", limit=10)]
                for payload in malicious_payloads:
                    self.assertIn(payload, stored_titles)
            finally:
                store.conn.close()

    def test_reminder_rejects_invalid_duration(self):
        res = system._set_reminder("Test", 0)
        self.assertIn("Error", res)


class ProcessAndPowerSafetyTests(unittest.TestCase):
    def test_manage_process_list_includes_zero_cpu_first_sample_processes(self):
        class FakeProc:
            def __init__(self, pid, name, cpu, mem):
                self.info = {"pid": pid, "name": name, "cpu_percent": cpu, "memory_percent": mem}

        fake_procs = [
            FakeProc(101, "python.exe", 0.0, 4.5),
            FakeProc(202, "notepad.exe", 0.0, 1.2),
        ]
        with patch.object(system.psutil, "process_iter", return_value=fake_procs):
            out = system._manage_process("list")

        self.assertIn("python.exe", out)
        self.assertIn("notepad.exe", out)

    def test_manage_process_kill_uses_exact_match_not_substring_and_protects_system(self):
        terminated = []

        class FakeProc:
            def __init__(self, pid, name):
                self.info = {"pid": pid, "name": name}

            def terminate(self):
                terminated.append(self.info["name"])

        fake_procs = [
            FakeProc(10, "svchost.exe"),
            FakeProc(11, "conhost.exe"),
            FakeProc(12, "chromedriver.exe"),
            FakeProc(13, "chrome.exe"),
        ]
        with patch.object(system.psutil, "process_iter", return_value=fake_procs), \
             patch.object(system.psutil, "wait_procs", return_value=([], [])):
            res_host = system._manage_process("kill", "host")
            res_sys = system._manage_process("kill", "svchost.exe")
            res_chrome = system._manage_process("kill", "chrome")

        self.assertIn("No process found", res_host)
        self.assertIn("protected", res_sys.lower())
        self.assertEqual(terminated, ["chrome.exe"])
        self.assertIn("chrome.exe", res_chrome)

    def test_set_volume_reports_failure_instead_of_false_success(self):
        from jarvis.tools.audio import AudioControlError
        with patch('jarvis.tools.audio.set_master_volume', side_effect=AudioControlError("COM endpoint unavailable")):
            res = system._set_volume(action='set', level=50)
        self.assertIn("FAILED:", res)
        self.assertNotIn("SUCCESS", res)

        with patch('jarvis.tools.audio.set_master_volume', side_effect=RuntimeError("timeout")):
            res_exc = system._set_volume(action='set', level=50)
        self.assertIn("FAILED:", res_exc)
        self.assertIn("FAILED:", res_exc)
        self.assertNotIn("executed, Master", res_exc)

    def test_shutdown_system_uses_safe_apis_and_accurate_messages(self):
        with patch.object(system.subprocess, "Popen") as mock_popen, \
             patch.object(system, "_lock_workstation", return_value=True, create=True) as mock_lock:
            res = system._shutdown_system("lock")
        mock_popen.assert_not_called()
        mock_lock.assert_called_once()
        self.assertNotIn("in 5 seconds", res)
        self.assertIn("lock", res.lower())


if __name__ == "__main__":
    unittest.main()


class WindowsCoreAudioVolumeTests(unittest.TestCase):
    """Deterministic unit tests for Windows Core Audio volume & mute control."""

    def _mock_audio(self, initial_level=40, muted=False, device_name='Speakers (Test Audio)'):
        state = {'level': initial_level, 'muted': muted, 'device_name': device_name}

        def get_vol():
            return {
                'level': state['level'],
                'scalar': state['level'] / 100.0,
                'muted': state['muted'],
                'device_name': state['device_name'],
            }

        def set_vol(level):
            target = max(0, min(100, int(level)))
            state['level'] = target
            return {
                'requested': target,
                'level': state['level'],
                'scalar': state['level'] / 100.0,
                'muted': state['muted'],
                'device_name': state['device_name'],
            }

        def set_mute(want_muted):
            state['muted'] = bool(want_muted)
            return {
                'requested_muted': bool(want_muted),
                'muted': state['muted'],
                'level': state['level'],
                'scalar': state['level'] / 100.0,
                'device_name': state['device_name'],
            }

        return state, get_vol, set_vol, set_mute

    def test_absolute_volumes_and_clamping(self):
        from jarvis.tools.system import _set_volume
        _, get_v, set_v, set_m = self._mock_audio(initial_level=50)
        with unittest.mock.patch('jarvis.tools.audio.get_master_volume', side_effect=get_v), \
             unittest.mock.patch('jarvis.tools.audio.set_master_volume', side_effect=set_v), \
             unittest.mock.patch('jarvis.tools.audio.set_master_mute', side_effect=set_m):
            for target in (20, 40, 100, 0):
                out = _set_volume(action='set', level=target)
                self.assertIn(f'SUCCESS: Windows system master volume is now {target}%', out)
            self.assertIn('100%', _set_volume(action='set', level=150))
            self.assertIn('0%', _set_volume(action='set', level=-10))

    def test_relative_increase_and_decrease(self):
        from jarvis.tools.system import _set_volume
        state, get_v, set_v, set_m = self._mock_audio(initial_level=40)
        with unittest.mock.patch('jarvis.tools.audio.get_master_volume', side_effect=get_v), \
             unittest.mock.patch('jarvis.tools.audio.set_master_volume', side_effect=set_v), \
             unittest.mock.patch('jarvis.tools.audio.set_master_mute', side_effect=set_m):
            out_up = _set_volume(action='increase', delta=10)
            self.assertIn('50%', out_up)
            self.assertEqual(state['level'], 50)
            out_down = _set_volume(action='decrease', delta=15)
            self.assertIn('35%', out_down)
            self.assertEqual(state['level'], 35)

    def test_mute_unmute_and_get_volume(self):
        from jarvis.tools.system import _get_volume, _set_volume
        state, get_v, set_v, set_m = self._mock_audio(initial_level=44, muted=False)
        with unittest.mock.patch('jarvis.tools.audio.get_master_volume', side_effect=get_v), \
             unittest.mock.patch('jarvis.tools.audio.set_master_volume', side_effect=set_v), \
             unittest.mock.patch('jarvis.tools.audio.set_master_mute', side_effect=set_m):
            self.assertIn('44% (unmuted)', _get_volume())
            self.assertIn('muted', _set_volume(action='mute'))
            self.assertTrue(state['muted'])
            self.assertIn('44% (muted)', _get_volume())
            self.assertIn('unmuted', _set_volume(action='unmute'))
            self.assertFalse(state['muted'])

    def test_invalid_inputs_and_missing_device_and_readback_mismatch(self):
        from jarvis.tools.audio import AudioControlError
        from jarvis.tools.system import _get_volume, _set_volume

        self.assertIn('FAILED:', _set_volume(action='bogus'))
        self.assertIn('FAILED:', _set_volume(action='set', level=None))
        self.assertIn('FAILED:', _set_volume(action='set', level='abc'))
        self.assertIn('FAILED:', _set_volume(action='increase', delta=-5))

        with unittest.mock.patch('jarvis.tools.audio.get_master_volume', side_effect=AudioControlError('No active Windows playback device found')):
            self.assertIn('FAILED:', _get_volume())

        with unittest.mock.patch('jarvis.tools.audio.set_master_volume', return_value={'requested': 40, 'level': 35, 'scalar': 0.35, 'muted': False, 'device_name': 'Speakers'}):
            out = _set_volume(action='set', level=40)
            self.assertIn('VERIFICATION FAILED: Requested 40%, Windows reports 35%', out)

    def test_default_endpoint_switching_reads_fresh_device(self):
        from jarvis.tools.system import _get_volume
        devices = iter([
            {'level': 30, 'scalar': 0.30, 'muted': False, 'device_name': 'Speakers (Realtek)'},
            {'level': 70, 'scalar': 0.70, 'muted': False, 'device_name': 'Headphones (USB)'},
        ])
        with unittest.mock.patch('jarvis.tools.audio.get_master_volume', side_effect=lambda: next(devices)):
            self.assertIn('Speakers (Realtek)', _get_volume())
            self.assertIn('Headphones (USB)', _get_volume())


class WindowsProcessManagementTests(unittest.TestCase):
    """Deterministic unit tests for Windows process listing, inspection, and safe kill."""

    def _fake_proc(self, pid, name, cpu=0.0, mem=1.0, rss_mb=50.0, exe='C:\\app\\test.exe', create_time=1000.0):
        p = unittest.mock.Mock()
        p.pid = pid
        p.name.return_value = name
        p.create_time.return_value = create_time
        mem_info = unittest.mock.Mock(rss=int(rss_mb * 1024 * 1024))
        p.info = {
            'pid': pid,
            'name': name,
            'cpu_percent': cpu,
            'memory_percent': mem,
            'memory_info': mem_info,
            'exe': exe,
            'create_time': create_time,
        }
        return p

    def test_list_includes_zero_cpu_and_filters_and_paginates(self):
        from jarvis.tools.system import _manage_process
        procs = [
            self._fake_proc(101, 'idle_app.exe', cpu=0.0, mem=0.5, rss_mb=20.0),
            self._fake_proc(102, 'python.exe', cpu=2.5, mem=1.5, rss_mb=80.0),
            self._fake_proc(103, 'python.exe', cpu=0.0, mem=1.0, rss_mb=40.0),
        ]
        with patch.object(system.psutil, 'process_iter', return_value=procs):
            out_all = _manage_process('list', limit=2, offset=0)
            self.assertIn('Showing 1-2 of 3', out_all)
            self.assertIn('idle_app.exe', _manage_process('list', target='idle_app'))
            out_py = _manage_process('list', target='python')
            self.assertIn('2 process(es)', out_py)

    def test_kill_refuses_ambiguous_multiple_matches(self):
        from jarvis.tools.system import _manage_process
        procs = [
            self._fake_proc(201, 'python.exe'),
            self._fake_proc(202, 'python.exe'),
        ]
        with patch.object(system.psutil, 'process_iter', return_value=procs):
            out = _manage_process('kill', target='python')
        self.assertIn('FAILED: Multiple processes (2)', out)
        procs[0].terminate.assert_not_called()
        procs[1].terminate.assert_not_called()

    def test_kill_pid_reuse_and_verification(self):
        from jarvis.tools.system import _manage_process
        p = self._fake_proc(9999, 'notepad.exe', create_time=1000.0)
        # Simulate PID reuse: create_time changes between initial read and pre-terminate check
        p.create_time.side_effect = [1000.0, 2000.0]
        with patch.object(system.psutil, 'Process', return_value=p):
            out_reuse = _manage_process('kill', target='9999')
        self.assertIn('PID 9999 was reused', out_reuse)
        p.terminate.assert_not_called()

        # Simulate process still alive after wait_procs
        p2 = self._fake_proc(8888, 'notepad.exe', create_time=1000.0)
        with patch.object(system.psutil, 'Process', return_value=p2), \
             patch.object(system.psutil, 'wait_procs', return_value=([], [p2])):
            out_alive = _manage_process('kill', target='8888')
        self.assertIn('FAILED:', out_alive)

        # Simulate successful termination
        p3 = self._fake_proc(7777, 'notepad.exe', create_time=1000.0)
        with patch.object(system.psutil, 'Process', return_value=p3), \
             patch.object(system.psutil, 'wait_procs', return_value=([p3], [])):
            out_ok = _manage_process('kill', target='7777')
        self.assertIn('SUCCESS: Process notepad.exe (PID 7777) terminated.', out_ok)


class WindowsPowerManagementTests(unittest.TestCase):
    """Deterministic unit tests for lock, sleep, shutdown, restart, delay, and cancel."""

    def test_lock_and_sleep_success_and_failure(self):
        from jarvis.tools.system import _shutdown_system
        with patch.object(system, '_lock_workstation', return_value=True):
            self.assertIn('SUCCESS: Windows accepted the lock request.', _shutdown_system('lock'))
        with patch.object(system, '_lock_workstation', return_value=False):
            self.assertIn('FAILED: Windows rejected the lock request.', _shutdown_system('lock'))

        with patch.object(system, '_suspend_system', return_value=True):
            self.assertIn('SUCCESS: Windows accepted the sleep request.', _shutdown_system('sleep'))
        with patch.object(system, '_suspend_system', return_value=False):
            self.assertIn('FAILED: Windows rejected the sleep request.', _shutdown_system('sleep'))
        with patch.object(system, '_suspend_system', side_effect=OSError('powrprof unavailable')):
            self.assertIn('FAILED:', _shutdown_system('sleep'))

    def test_shutdown_restart_delay_and_cancel(self):
        from jarvis.tools.system import _shutdown_system
        ok_proc = unittest.mock.Mock(returncode=0, stdout='', stderr='')
        fail_proc = unittest.mock.Mock(returncode=5, stdout='', stderr='Access is denied.')

        with patch.object(system.subprocess, 'run', return_value=ok_proc) as mock_run:
            out_s = _shutdown_system('shutdown', delay_seconds=30)
            self.assertIn('SUCCESS: Shutdown has been scheduled in 30 second(s).', out_s)
            mock_run.assert_called_with(
                ['shutdown', '/s', '/t', '30'],
                capture_output=True, text=True, timeout=10,
                creationflags=getattr(system.subprocess, 'CREATE_NO_WINDOW', 0),
            )

            out_r = _shutdown_system('restart', delay_seconds=10)
            self.assertIn('SUCCESS: Restart has been scheduled in 10 second(s).', out_r)

            out_c = _shutdown_system('cancel')
            self.assertIn('SUCCESS: Scheduled Windows shutdown/restart has been cancelled.', out_c)

        with patch.object(system.subprocess, 'run', return_value=fail_proc):
            self.assertIn('FAILED: Windows rejected the shutdown request.', _shutdown_system('shutdown'))
            self.assertIn('FAILED: Windows rejected the restart request.', _shutdown_system('restart'))
            self.assertIn('FAILED: Could not cancel', _shutdown_system('cancel'))

        self.assertIn('FAILED:', _shutdown_system('shutdown', delay_seconds=-1))
        self.assertIn('FAILED:', _shutdown_system('shutdown', delay_seconds='abc'))
        self.assertIn('FAILED: Unknown power action', _shutdown_system('hibernate'))

    def test_power_operations_require_tier2_approval(self):
        from jarvis.security.policy import PermissionTier, classify_tool_call
        for act in ('lock', 'sleep', 'shutdown', 'restart', 'cancel'):
            ev = classify_tool_call('shutdown_system', {'action': act})
            self.assertEqual(ev.tier, PermissionTier.PRIVILEGED_OR_DESTRUCTIVE)
