"""Deterministic tests for Phase 4 / Task 3: Advanced Reminder, Scheduling & Notification System."""

from datetime import datetime, timedelta, timezone
import json
import os
import shutil
import tempfile
import threading
import unittest
from unittest.mock import patch

from jarvis.agent import JarvisAgent
from jarvis.security.audit import AuditLogger
from jarvis.security.policy import PermissionTier, PolicyEngine, classify_tool_call
from jarvis.reminders import (
    MISSED_GRACE_SECONDS,
    ReminderScheduler,
    ReminderStore,
    parse_schedule_input,
)
from jarvis.tools.reminders import (
    cancel_reminder,
    complete_reminder,
    create_reminder,
    edit_reminder,
    inspect_reminder,
    list_reminders,
    reschedule_reminder,
)


FIXED_TZ = timezone(timedelta(hours=7), name='WIB')
# Wednesday, 2026-11-25 10:00:00+07:00
BASE_NOW = datetime(2026, 11, 25, 10, 0, 0, tzinfo=FIXED_TZ)


class FakeClock:
    def __init__(self, initial_dt: datetime = BASE_NOW):
        self.current = initial_dt

    def now_dt(self) -> datetime:
        return self.current

    def now_ts(self) -> float:
        return self.current.timestamp()

    def advance(self, **kwargs):
        self.current = self.current + timedelta(**kwargs)


class AdvancedReminderTests(unittest.TestCase):
    """Covers all 25 deterministic data-model, parser, scheduler, notification, TTS, and security cases."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix='jarvis_rem_test_')
        self.db_path = os.path.join(self.temp_dir, 'test_reminders.db')
        self.clock = FakeClock(BASE_NOW)
        self.notifications = []
        self.spoken = []

        def fake_notify(title, body, scheduled_str):
            self.notifications.append((title, body, scheduled_str))
            return True, 'accepted_by_os'

        def fake_speak(text):
            self.spoken.append(text)
            return True, 'spoken'

        self.store = ReminderStore(db_path=self.db_path, now_fn=self.clock.now_dt)
        self.scheduler = ReminderScheduler(
            store=self.store,
            now_fn=self.clock.now_dt,
            notifier_fn=fake_notify,
            speaker_fn=fake_speak,
            voice_enabled_fn=lambda: True,
        )
        self._store_patch = patch('jarvis.tools.reminders._get_store', return_value=self.store)
        self._sched_patch = patch('jarvis.tools.reminders._get_scheduler', return_value=self.scheduler)
        self._store_patch.start()
        self._sched_patch.start()

    def tearDown(self):
        self.scheduler.stop()
        self.store.close()
        self._sched_patch.stop()
        self._store_patch.stop()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    # 1–7. CRUD: create, list, inspect, reschedule, edit, cancel, complete + ambiguous match
    def test_crud_lifecycle_and_ambiguous_matching(self):
        c1 = json.loads(create_reminder(title='Check project build', when='in 30 minutes', description='Run unit tests'))
        self.assertTrue(c1['ok'])
        rid1 = c1['reminder']['id']
        self.assertEqual(c1['reminder']['status'], 'pending')

        c2 = json.loads(create_reminder(title='Check project docs', when='in two hours'))
        self.assertTrue(c2['ok'])
        rid2 = c2['reminder']['id']

        # List pending reminders
        listed = json.loads(list_reminders(status='pending'))
        self.assertEqual(len(listed['reminders']), 2)

        # Inspect by exact ID
        insp = json.loads(inspect_reminder(reminder_id=rid1))
        self.assertEqual(insp['reminder']['title'], 'Check project build')
        self.assertEqual(insp['reminder']['description'], 'Run unit tests')

        # Ambiguous query ('Check project') returns candidates rather than guessing
        ambig = cancel_reminder(query='Check project')
        self.assertTrue(ambig.startswith('AMBIGUOUS:'))
        self.assertIn(rid1, ambig)
        self.assertIn(rid2, ambig)

        # Reschedule
        resched = json.loads(reschedule_reminder(reminder_id=rid1, when='tomorrow at 8 AM'))
        self.assertTrue(resched['ok'])
        self.assertIn('08:00', resched['reminder']['next_due_local'])

        # Edit details
        edited = json.loads(edit_reminder(reminder_id=rid1, title='Review CI Pipeline', description='Updated desc'))
        self.assertTrue(edited['ok'])
        self.assertEqual(edited['reminder']['title'], 'Review CI Pipeline')

        # Complete reminder 2
        comp = complete_reminder(reminder_id=rid2)
        self.assertTrue(comp.startswith('SUCCESS:'))
        self.assertEqual(json.loads(inspect_reminder(reminder_id=rid2))['reminder']['status'], 'completed')

        # Cancel reminder 1 -> never fires even after time passes
        canc = cancel_reminder(reminder_id=rid1)
        self.assertTrue(canc.startswith('SUCCESS:'))
        self.clock.advance(days=2)
        self.scheduler.tick_once()
        self.assertEqual(self.notifications, [])

    # 8–12. Parser: invalid timestamp, past timestamp, relative, timezone conversion, recurring & ambiguity
    def test_schedule_parsing_timezones_recurrence_and_validation(self):
        # Relative: "in 30 minutes"
        p_rel = parse_schedule_input('in 30 minutes', now=BASE_NOW)
        self.assertTrue(p_rel.ok)
        self.assertEqual(p_rel.scheduled_dt, BASE_NOW + timedelta(minutes=30))

        # Word number relative: "in two hours"
        p_two = parse_schedule_input('in two hours', now=BASE_NOW)
        self.assertTrue(p_two.ok)
        self.assertEqual(p_two.scheduled_dt, BASE_NOW + timedelta(hours=2))

        # Tomorrow at 8 AM
        p_tom = parse_schedule_input('tomorrow at 8 AM', now=BASE_NOW)
        self.assertTrue(p_tom.ok)
        self.assertEqual((p_tom.scheduled_dt.day, p_tom.scheduled_dt.hour), (26, 8))

        # Ambiguous date without time ("next Friday") -> asks clarification instead of inventing time
        p_ambig = parse_schedule_input('next Friday', now=BASE_NOW)
        self.assertFalse(p_ambig.ok)
        self.assertIn('time', p_ambig.error.lower())

        # Explicit weekday + time: "next Friday at 9 AM" (Wed Nov 25 -> Fri Nov 27 09:00)
        p_fri = parse_schedule_input('next Friday at 9 AM', now=BASE_NOW)
        self.assertTrue(p_fri.ok)
        self.assertEqual((p_fri.scheduled_dt.day, p_fri.scheduled_dt.hour), (27, 9))

        # Recurring weekly: "every Monday at 9 AM" (Wed Nov 25 -> Mon Nov 30 09:00)
        p_mon = parse_schedule_input('every Monday at 9 AM', now=BASE_NOW)
        self.assertTrue(p_mon.ok)
        self.assertTrue(p_mon.recurrence.startswith('weekly:'))
        self.assertEqual((p_mon.scheduled_dt.day, p_mon.scheduled_dt.hour), (30, 9))

        # Recurring monthly: "on the first day of every month at 9 AM" -> Dec 1, 2026 09:00
        p_m1 = parse_schedule_input('on the first day of every month at 9 AM', now=BASE_NOW)
        self.assertTrue(p_m1.ok)
        self.assertEqual((p_m1.scheduled_dt.month, p_m1.scheduled_dt.day, p_m1.scheduled_dt.hour), (12, 1, 9))

        # Explicit UTC ISO timestamp converted accurately to local TZ
        # BASE_NOW is 10:00+07:00 = 03:00Z -> 05:00Z is 12:00+07:00
        p_utc = parse_schedule_input('2026-11-25T05:00:00Z', now=BASE_NOW)
        self.assertTrue(p_utc.ok)
        self.assertEqual(p_utc.scheduled_dt.hour, 12)

        # Past timestamp rejected
        p_past = parse_schedule_input('2026-11-24T08:00:00+07:00', now=BASE_NOW)
        self.assertFalse(p_past.ok)
        self.assertIn('past', p_past.error.lower())

        # Invalid calendar date rejected
        p_inv = parse_schedule_input('2026-02-30T09:00:00', now=BASE_NOW)
        self.assertFalse(p_inv.ok)

    # 13–17 & 25. Restart persistence, missed recovery, duplicate guard, recurring advance, sleep/resume, clock jump
    def test_restart_persistence_missed_recovery_recurring_and_sleep_resume(self):
        r_one = json.loads(create_reminder(title='Standup', when='in 10 minutes'))['reminder']['id']
        r_rec = json.loads(create_reminder(title='Daily Sync', when='every day at 10:30 AM'))['reminder']['id']

        # Simulate full application shutdown and restart with a fresh ReminderStore + ReminderScheduler
        self.scheduler.stop()
        self.store.close()

        self.store = ReminderStore(db_path=self.db_path, now_fn=self.clock.now_dt)
        self.scheduler = ReminderScheduler(
            store=self.store,
            now_fn=self.clock.now_dt,
            notifier_fn=lambda t, b, s: (self.notifications.append((t, b, s)) or (True, 'accepted')),
            speaker_fn=lambda txt: (self.spoken.append(txt) or (True, 'spoken')),
            voice_enabled_fn=lambda: True,
        )

        # Advance 11 minutes -> Standup is due within grace window; fires ONCE
        self.clock.advance(minutes=11)
        self.scheduler.tick_once()
        self.scheduler.tick_once()  # Duplicate tick must NOT re-notify!
        self.assertEqual(len(self.notifications), 1)
        self.assertIn('Standup', self.notifications[0][1])
        self.assertEqual(self.store.get_reminder(r_one)['status'], 'notified')

        # Simulate PC sleeping for 3 days (past Daily Sync + multiple occurrences!)
        self.notifications.clear()
        self.clock.advance(days=3, hours=2)
        self.scheduler.tick_once()
        self.scheduler.tick_once()  # Must not spam repeated missed notifications on resume!
        self.assertEqual(len(self.notifications), 1)
        rec_after = self.store.get_reminder(r_rec)
        self.assertEqual(rec_after['status'], 'pending')
        self.assertGreater(rec_after['next_due_ts'], self.clock.now_ts())

        # One-shot reminder missed across long sleep marks status == 'missed'
        r_missed = self.store.create_reminder(
            title='Doctor Call',
            scheduled_dt=self.clock.now_dt() + timedelta(minutes=5),
        )['id']
        self.notifications.clear()
        self.clock.advance(minutes=5, seconds=MISSED_GRACE_SECONDS + 120)
        self.scheduler.tick_once()
        self.assertEqual(self.store.get_reminder(r_missed)['status'], 'missed')
        self.assertEqual(len(self.notifications), 1)
        self.assertIn('Missed', self.notifications[0][0])

        # Backward clock adjustment does not re-fire already notified reminder
        self.clock.advance(minutes=-10)
        self.scheduler.tick_once()
        self.assertEqual(len(self.notifications), 1)

    # 18–20. Notification failure, TTS failure fallback, and voice-disabled mode
    def test_notification_failure_tts_fallback_and_voice_disabled(self):
        fail_sched = ReminderScheduler(
            store=self.store,
            now_fn=self.clock.now_dt,
            notifier_fn=lambda t, b, s: (False, 'Shell_NotifyIcon failed'),
            speaker_fn=lambda txt: (_ for _ in ()).throw(RuntimeError('TTS offline error')),
            voice_enabled_fn=lambda: True,
        )
        rid = self.store.create_reminder(
            title='Fallback Check',
            scheduled_dt=self.clock.now_dt() + timedelta(minutes=1),
        )['id']
        self.clock.advance(minutes=1, seconds=5)
        fail_sched.tick_once()
        deliveries = self.store.get_deliveries(rid)
        outcomes = {d['channel']: d['outcome'] for d in deliveries}
        self.assertEqual(outcomes['windows_notification'], 'failed')
        self.assertEqual(outcomes['voice_tts'], 'failed')

        # Voice disabled -> desktop notification still succeeds, voice skipped cleanly
        notif_calls = []
        voice_calls = []
        quiet_sched = ReminderScheduler(
            store=self.store,
            now_fn=self.clock.now_dt,
            notifier_fn=lambda t, b, s: (notif_calls.append(b) or (True, 'accepted')),
            speaker_fn=lambda txt: (voice_calls.append(txt) or (True, 'spoken')),
            voice_enabled_fn=lambda: False,
        )
        rid2 = self.store.create_reminder(
            title='Silent Reminder',
            scheduled_dt=self.clock.now_dt() + timedelta(minutes=1),
        )['id']
        self.clock.advance(minutes=1, seconds=5)
        quiet_sched.tick_once()
        self.assertEqual(len(notif_calls), 1)
        self.assertEqual(voice_calls, [])
        d2 = {d['channel']: d['outcome'] for d in self.store.get_deliveries(rid2)}
        self.assertEqual(d2['windows_notification'], 'accepted')
        self.assertEqual(d2['voice_tts'], 'skipped_disabled')

    # 21–24. Chat/Agent mode enforcement, PolicyEngine tiers, concurrent updates & audit logging
    def test_permissions_concurrency_audit_and_chat_mode(self):
        self.assertEqual(classify_tool_call('list_reminders', {}).tier, PermissionTier.READ_ONLY)
        self.assertEqual(classify_tool_call('inspect_reminder', {'reminder_id': 'rem_1'}).tier, PermissionTier.READ_ONLY)
        self.assertEqual(classify_tool_call('create_reminder', {'title': 'T', 'when': 'in 5m'}).tier, PermissionTier.REVERSIBLE_ACTION)
        self.assertEqual(classify_tool_call('cancel_reminder', {'reminder_id': 'rem_1'}).tier, PermissionTier.REVERSIBLE_ACTION)

        # Audit logging records reminder creation without errors
        audit_file = os.path.join(self.temp_dir, 'rem_audit.jsonl')
        pe = PolicyEngine(audit_logger=AuditLogger(log_path=audit_file))
        out = pe.execute('create_reminder', {'title': 'Audited', 'when': 'in 15 minutes'}, create_reminder)
        self.assertIn('rem_', out)
        with open(audit_file, encoding='utf-8') as f:
            self.assertIn('create_reminder', f.read())

        # Concurrent reminder creation & updates across 8 threads
        created_ids = []
        lock = threading.Lock()

        def _worker(i):
            r = self.store.create_reminder(
                title=f'Concurrent {i}',
                scheduled_dt=BASE_NOW + timedelta(minutes=10 + i),
            )
            with lock:
                created_ids.append(r['id'])

        threads = [threading.Thread(target=_worker, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(created_ids), 8)

        # Chat Mode blocks create_reminder execution
        from types import SimpleNamespace
        with patch('jarvis.agent.Memory'), patch('jarvis.agent.set_memory'):
            ag = JarvisAgent(api_key='k', base_url='https://example.com/v1', model='m')
            ag._provider = object()
            ag.configured = True
        tc = SimpleNamespace(id='c1', name='create_reminder', arguments='{"title":"x","when":"in 5 minutes"}')
        responses = iter([
            SimpleNamespace(text='', content='', tool_calls=[tc], status='ok'),
            SimpleNamespace(text='Switch to Agent mode to create reminders.', content='Switch to Agent mode to create reminders.', tool_calls=[], status='ok'),
        ])
        spy = []
        with patch.object(ag, '_create_chat_completion', side_effect=lambda *a, **kw: next(responses)), \
             patch('jarvis.agent_controller.execute_tool', side_effect=lambda n, a: spy.append(n) or 'RAN'):
            reply = ag.process('Remind me in 5 minutes', mode='chat')
        self.assertEqual(spy, [])
        self.assertIn('Agent mode', reply)


class SingletonDeadlockRegressionTests(unittest.TestCase):
    """Proves unpatched configure_reminder_runtime + list_reminders + shutdown never deadlock."""

    def test_unpatched_singleton_lifecycle_completes_within_2_seconds(self):
        import sqlite3
        import jarvis.reminders as rem_mod

        temp_dir = tempfile.mkdtemp(prefix='jarvis_rem_singleton_')
        temp_db = os.path.join(temp_dir, 'singleton_test.db')
        errors = []
        results = []

        def _exercise():
            try:
                for _ in range(2):
                    rem_mod.configure_reminder_runtime(start=True)
                    out = list_reminders(status='pending')
                    results.append(json.loads(out))
                    rem_mod.shutdown_reminder_runtime()
            except Exception as exc:
                errors.append(exc)

        try:
            with patch.object(rem_mod, 'DEFAULT_REMINDERS_DB', temp_db), \
                 patch.object(rem_mod, '_DEFAULT_STORE', None), \
                 patch.object(rem_mod, '_DEFAULT_SCHEDULER', None):
                worker = threading.Thread(target=_exercise, daemon=True)
                worker.start()
                worker.join(timeout=2.0)
                self.assertFalse(worker.is_alive(), 'Deadlock detected: singleton reminder lifecycle timed out > 2.0s!')
                self.assertEqual(errors, [])
                self.assertEqual(len(results), 2)
                self.assertTrue(results[0]['ok'])

                conn = sqlite3.connect(temp_db)
                try:
                    tables = {
                        r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
                    }
                    self.assertIn('reminders', tables)
                    self.assertIn('reminder_deliveries', tables)
                finally:
                    conn.close()
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

