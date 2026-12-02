"""Persistent SQLite Reminder Store, Natural-Language Schedule Parser,
Background Scheduler, and Native Win32 Notification Engine for S1LF1
"""

import atexit
import calendar
from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
import os
import re
import sqlite3
import threading
import time
import uuid

from s1lf1.config import DATA_DIR, load_config
from s1lf1.security.audit import redact_text

logger = logging.getLogger('s1lf1.reminders')

DEFAULT_REMINDERS_DB = os.path.join(DATA_DIR, 's1lf1_memory.db')
MISSED_GRACE_SECONDS = 300  # 5 minutes
VALID_STATUSES = frozenset({'pending', 'notified', 'completed', 'cancelled', 'missed'})

_WORD_NUMBERS = {
    'a': 1, 'an': 1, 'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5,
    'six': 6, 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10, 'eleven': 11,
    'twelve': 12, 'fifteen': 15, 'twenty': 20, 'thirty': 30, 'forty-five': 45,
    'satu': 1, 'dua': 2, 'tiga': 3, 'empat': 4, 'lima': 5, 'sepuluh': 10,
}

_WEEKDAYS = {
    'monday': 0, 'mon': 0, 'senin': 0,
    'tuesday': 1, 'tue': 1, 'tues': 1, 'selasa': 1,
    'wednesday': 2, 'wed': 2, 'rabu': 2,
    'thursday': 3, 'thu': 3, 'thurs': 3, 'kamis': 3,
    'friday': 4, 'fri': 4, 'jumat': 4,
    'saturday': 5, 'sat': 5, 'sabtu': 5,
    'sunday': 6, 'sun': 6, 'minggu': 6,
}

_ORDINALS = {
    'first': 1, '1st': 1, 'second': 2, '2nd': 2, 'third': 3, '3rd': 3,
    'fourth': 4, '4th': 4, 'fifth': 5, '5th': 5, 'tenth': 10, '10th': 10,
    'fifteenth': 15, '15th': 15, 'twentieth': 20, '20th': 20,
}


def local_now() -> datetime:
    return datetime.now().astimezone()


def format_tz_label(dt: datetime) -> str:
    offset = dt.strftime('%z')
    if offset and len(offset) >= 5:
        offset = f'UTC{offset[:3]}:{offset[3:5]}'
    name = dt.tzname() or 'Local'
    return f'{name} ({offset})' if offset and offset not in name else name


def format_local_dt(ts: float | None, ref_tz=None) -> str:
    if ts is None:
        return ''
    tz = ref_tz or local_now().tzinfo
    dt = datetime.fromtimestamp(float(ts), tz=tz)
    return dt.strftime('%Y-%m-%d %H:%M:%S %Z').strip()


@dataclass(frozen=True)
class ParsedSchedule:
    ok: bool
    scheduled_dt: datetime | None = None
    recurrence: str = ''
    error: str = ''


def _parse_number_token(tok: str) -> float | None:
    low = tok.strip().lower()
    if low in _WORD_NUMBERS:
        return float(_WORD_NUMBERS[low])
    try:
        return float(low)
    except ValueError:
        return None


def _extract_time_of_day(text: str) -> tuple[int, int] | None:
    """Extract explicit HH:MM / H AM/PM / jam H pagi/siang/sore/malam from text."""
    # Match "at 8:30 AM", "at 8 AM", "8:30 pm", "at 14:30", "jam 8 pagi"
    m_ampm = re.search(r'\b(?:at\s+|pukul\s+|jam\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)\b', text, re.I)
    if m_ampm:
        hr = int(m_ampm.group(1))
        mn = int(m_ampm.group(2) or 0)
        mer = m_ampm.group(3).lower().replace('.', '')
        if hr < 1 or hr > 12 or mn < 0 or mn > 59:
            return None
        if mer == 'pm' and hr != 12:
            hr += 12
        elif mer == 'am' and hr == 12:
            hr = 0
        return hr, mn

    m_id = re.search(r'\b(?:jam|pukul)\s+(\d{1,2})(?:[:.](\d{2}))?\s*(pagi|siang|sore|malam)?\b', text, re.I)
    if m_id:
        hr = int(m_id.group(1))
        mn = int(m_id.group(2) or 0)
        part = (m_id.group(3) or '').lower()
        if mn < 0 or mn > 59 or hr < 0 or hr > 23:
            return None
        if part in ('siang', 'sore', 'malam') and 1 <= hr <= 11:
            if part != 'siang' or hr < 11:
                hr += 12
        elif part == 'malam' and hr == 12:
            hr = 0
        return hr, mn

    m_24 = re.search(r'\b(?:at\s+)?([01]?\d|2[0-3]):([0-5]\d)\b', text)
    if m_24:
        return int(m_24.group(1)), int(m_24.group(2))
    return None


def _safe_month_day(year: int, month: int, day: int, hour: int, minute: int, tz) -> datetime:
    max_day = calendar.monthrange(year, month)[1]
    actual_day = min(max(1, day), max_day)
    return datetime(year, month, actual_day, hour, minute, 0, tzinfo=tz)


def normalize_recurrence(raw_rec: str, fallback_dt: datetime | None = None) -> tuple[bool, str, str]:
    """Validate and canonicalize recurrence rule string."""
    s = str(raw_rec or '').strip().lower()
    if not s or s == 'none':
        return True, '', ''
    def_hm = fallback_dt.strftime('%H:%M') if fallback_dt else '09:00'

    if re.fullmatch(r'daily(?:@\d{2}:\d{2})?', s):
        return True, (s if '@' in s else f'daily@{def_hm}'), ''
    m_w = re.fullmatch(r'weekly:([0-6])(?:@(\d{2}:\d{2}))?', s)
    if m_w:
        wd, hm = int(m_w.group(1)), (m_w.group(2) or def_hm)
        return True, f'weekly:{wd}@{hm}', ''
    m_m = re.fullmatch(r'monthly:([1-9]|[12]\d|3[01])(?:@(\d{2}:\d{2}))?', s)
    if m_m:
        day, hm = int(m_m.group(1)), (m_m.group(2) or def_hm)
        return True, f'monthly:{day}@{hm}', ''
    m_i = re.fullmatch(r'interval:(\d+)', s)
    if m_i:
        sec = int(m_i.group(1))
        if sec < 60:
            return False, '', 'Recurring interval must be at least 60 seconds.'
        return True, f'interval:{sec}', ''
    return False, '', f'Invalid recurrence rule "{raw_rec}". Use daily, weekly:<0-6>, monthly:<1-31>, or natural phrasing.'


def compute_next_occurrence(recurrence: str, after_dt: datetime) -> datetime | None:
    """Compute the strictly next occurrence (> after_dt) for a canonical recurrence rule."""
    if not recurrence:
        return None
    tz = after_dt.tzinfo
    if recurrence.startswith('daily@'):
        hr, mn = (int(x) for x in recurrence.split('@', 1)[1].split(':'))
        cand = after_dt.replace(hour=hr, minute=mn, second=0, microsecond=0)
        if cand <= after_dt:
            cand += timedelta(days=1)
        return cand

    if recurrence.startswith('weekly:'):
        body = recurrence.split(':', 1)[1]
        wd_str, hm = body.split('@', 1)
        target_wd = int(wd_str)
        hr, mn = (int(x) for x in hm.split(':'))
        days_ahead = (target_wd - after_dt.weekday()) % 7
        cand = (after_dt + timedelta(days=days_ahead)).replace(hour=hr, minute=mn, second=0, microsecond=0)
        if cand <= after_dt:
            cand += timedelta(days=7)
        return cand

    if recurrence.startswith('monthly:'):
        body = recurrence.split(':', 1)[1]
        day_str, hm = body.split('@', 1)
        target_day = int(day_str)
        hr, mn = (int(x) for x in hm.split(':'))
        cand = _safe_month_day(after_dt.year, after_dt.month, target_day, hr, mn, tz)
        if cand <= after_dt:
            ny = after_dt.year + (1 if after_dt.month == 12 else 0)
            nm = 1 if after_dt.month == 12 else after_dt.month + 1
            cand = _safe_month_day(ny, nm, target_day, hr, mn, tz)
        return cand

    if recurrence.startswith('interval:'):
        sec = int(recurrence.split(':', 1)[1])
        return after_dt + timedelta(seconds=sec)
    return None


def parse_schedule_input(when_str: str, recurrence: str = '', now: datetime | None = None) -> ParsedSchedule:
    """Parse natural-language or ISO-8601 schedule string relative to local `now`."""
    ref = now or local_now()
    if ref.tzinfo is None:
        ref = ref.astimezone()
    tz = ref.tzinfo

    raw = str(when_str or '').strip()
    if not raw:
        return ParsedSchedule(False, error='Schedule time ("when") cannot be empty.')
    low = re.sub(r'\s+', ' ', raw.lower())

    # 1. Explicit ISO-8601 date/time check (e.g. 2026-11-26T08:00:00, 2026-11-26 08:00, ...Z)
    if re.match(r'^\d{4}-\d{2}-\d{2}(?:[t\s]\d{2}:\d{2}(?::\d{2})?)?', low):
        if len(raw) <= 10:
            return ParsedSchedule(
                False,
                error=f'Date "{raw}" has no time of day. Please specify an exact time (e.g. "09:00").',
            )
        iso_norm = raw.replace('Z', '+00:00').replace('z', '+00:00')
        try:
            dt = datetime.fromisoformat(iso_norm)
        except ValueError as exc:
            return ParsedSchedule(False, error=f'Invalid calendar date or ISO timestamp "{raw}": {exc}')
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=tz)
        else:
            dt = dt.astimezone(tz)
        if dt <= ref:
            return ParsedSchedule(False, error=f'Scheduled time ({dt.strftime("%Y-%m-%d %H:%M %Z")}) is in the past.')
        ok_rec, norm_rec, rec_err = normalize_recurrence(recurrence, dt)
        if not ok_rec:
            return ParsedSchedule(False, error=rec_err)
        return ParsedSchedule(True, dt, norm_rec)

    # 2. Relative duration: "in 30 minutes", "in two hours", "30 menit lagi", "2 jam lagi"
    m_rel = re.match(
        r'^(?:in\s+)?([a-z0-9.-]+)\s*(seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h|days?|d|detik|menit|jam|hari)(?:\s+lagi|\s+from\s+now)?$',
        low,
    )
    if m_rel:
        val = _parse_number_token(m_rel.group(1))
        unit = m_rel.group(2)
        if val is None or val <= 0:
            return ParsedSchedule(False, error=f'Invalid relative duration in "{raw}".')
        if unit.startswith(('s', 'detik')):
            delta = timedelta(seconds=val)
        elif unit.startswith(('m', 'menit')):
            delta = timedelta(minutes=val)
        elif unit.startswith(('h', 'jam')):
            delta = timedelta(hours=val)
        else:
            delta = timedelta(days=val)
        dt = ref + delta
        ok_rec, norm_rec, rec_err = normalize_recurrence(recurrence, dt)
        if not ok_rec:
            return ParsedSchedule(False, error=rec_err)
        return ParsedSchedule(True, dt, norm_rec)

    # 3. Recurring natural expressions:
    # 3a. Monthly: "on the first day of every month [at 9 AM]" / "every month on day 15 at 10:00"
    if 'every month' in low or 'setiap bulan' in low:
        tod = _extract_time_of_day(low)
        if tod is None:
            return ParsedSchedule(
                False,
                error=f'Ambiguous schedule "{raw}": please specify the time of day (e.g. "at 9 AM").',
            )
        day_num = 1
        for word, num in _ORDINALS.items():
            if re.search(rf'\b{re.escape(word)}\b', low):
                day_num = num
                break
        m_day = re.search(r'\bday\s+(\d{1,2})\b|\btanggal\s+(\d{1,2})\b', low)
        if m_day:
            day_num = int(m_day.group(1) or m_day.group(2))
        if day_num < 1 or day_num > 31:
            return ParsedSchedule(False, error='Monthly day must be between 1 and 31.')
        rec_rule = f'monthly:{day_num}@{tod[0]:02d}:{tod[1]:02d}'
        nxt = compute_next_occurrence(rec_rule, ref)
        return ParsedSchedule(True, nxt, rec_rule)

    # 3b. Daily: "every day at 8 AM" / "daily at 08:00" / "setiap hari jam 8 pagi"
    if 'every day' in low or low.startswith('daily') or 'setiap hari' in low:
        tod = _extract_time_of_day(low)
        if tod is None:
            return ParsedSchedule(
                False,
                error=f'Ambiguous daily schedule "{raw}": please specify a time of day (e.g. "at 8 AM").',
            )
        rec_rule = f'daily@{tod[0]:02d}:{tod[1]:02d}'
        nxt = compute_next_occurrence(rec_rule, ref)
        return ParsedSchedule(True, nxt, rec_rule)

    # 3c. Weekly recurring: "every Monday at 9 AM" / "setiap Senin jam 9 pagi"
    if low.startswith(('every ', 'setiap ')):
        for wname, wd in _WEEKDAYS.items():
            if re.search(rf'\b{re.escape(wname)}\b', low):
                tod = _extract_time_of_day(low)
                if tod is None:
                    return ParsedSchedule(
                        False,
                        error=f'Ambiguous weekly schedule "{raw}": please specify a time of day (e.g. "at 9 AM").',
                    )
                rec_rule = f'weekly:{wd}@{tod[0]:02d}:{tod[1]:02d}'
                nxt = compute_next_occurrence(rec_rule, ref)
                return ParsedSchedule(True, nxt, rec_rule)

    # 4. Tomorrow / Today + explicit time
    if 'tomorrow' in low or 'besok' in low:
        tod = _extract_time_of_day(low)
        if tod is None:
            return ParsedSchedule(
                False,
                error=f'Ambiguous schedule "{raw}": please specify what time tomorrow (e.g. "tomorrow at 8 AM").',
            )
        dt = (ref + timedelta(days=1)).replace(hour=tod[0], minute=tod[1], second=0, microsecond=0)
        ok_rec, norm_rec, rec_err = normalize_recurrence(recurrence, dt)
        if not ok_rec:
            return ParsedSchedule(False, error=rec_err)
        return ParsedSchedule(True, dt, norm_rec)

    if 'today' in low or 'hari ini' in low or low.startswith('at '):
        tod = _extract_time_of_day(low)
        if tod is None:
            return ParsedSchedule(False, error=f'Could not determine time of day in "{raw}".')
        dt = ref.replace(hour=tod[0], minute=tod[1], second=0, microsecond=0)
        if dt <= ref:
            return ParsedSchedule(
                False,
                error=f'Time {dt.strftime("%H:%M")} today has already passed. Specify "tomorrow at ..." if intended.',
            )
        ok_rec, norm_rec, rec_err = normalize_recurrence(recurrence, dt)
        if not ok_rec:
            return ParsedSchedule(False, error=rec_err)
        return ParsedSchedule(True, dt, norm_rec)

    # 5. Next/named weekday: "next Friday at 9 AM" / "on Monday at 14:00"
    for wname, wd in _WEEKDAYS.items():
        if re.search(rf'\b{re.escape(wname)}\b', low):
            tod = _extract_time_of_day(low)
            if tod is None:
                return ParsedSchedule(
                    False,
                    error=f'Ambiguous schedule "{raw}": please specify the time of day on {wname.capitalize()} (e.g. "{raw} at 9 AM").',
                )
            days_ahead = (wd - ref.weekday()) % 7
            cand = (ref + timedelta(days=days_ahead)).replace(hour=tod[0], minute=tod[1], second=0, microsecond=0)
            if cand <= ref or ('next ' in low and days_ahead == 0):
                cand += timedelta(days=7)
            ok_rec, norm_rec, rec_err = normalize_recurrence(recurrence, cand)
            if not ok_rec:
                return ParsedSchedule(False, error=rec_err)
            return ParsedSchedule(True, cand, norm_rec)

    return ParsedSchedule(
        False,
        error=(
            f'Could not unambiguously parse schedule "{raw}". '
            'Use expressions like "in 30 minutes", "tomorrow at 8 AM", '
            '"every Monday at 9 AM", or an ISO timestamp "YYYY-MM-DDTHH:MM".'
        ),
    )


class ReminderStore:
    """Thread-safe SQLite reminder persistence inside s1lf1_memory.db."""

    def __init__(self, db_path: str | None = None, now_fn=None):
        self.db_path = db_path or DEFAULT_REMINDERS_DB
        os.makedirs(os.path.dirname(os.path.abspath(self.db_path)), exist_ok=True)
        self._now_fn = now_fn or local_now
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(self.db_path, timeout=10.0, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._init_db()

    def _init_db(self):
        with self._lock:
            cur = self.conn.cursor()
            cur.execute('PRAGMA journal_mode=WAL')
            cur.execute('PRAGMA busy_timeout=5000')
            cur.execute('''
                CREATE TABLE IF NOT EXISTS reminders (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    scheduled_ts REAL NOT NULL,
                    next_due_ts REAL,
                    timezone TEXT NOT NULL,
                    recurrence TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL,
                    created_ts REAL NOT NULL,
                    updated_ts REAL NOT NULL,
                    last_notified_ts REAL,
                    notified_for_due_ts REAL,
                    notify_desktop INTEGER NOT NULL DEFAULT 1,
                    notify_voice INTEGER NOT NULL DEFAULT 1
                )
            ''')
            cur.execute('CREATE INDEX IF NOT EXISTS idx_reminders_status_due ON reminders(status, next_due_ts)')
            cur.execute('''
                CREATE TABLE IF NOT EXISTS reminder_deliveries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    reminder_id TEXT NOT NULL,
                    due_ts REAL NOT NULL,
                    attempted_ts REAL NOT NULL,
                    channel TEXT NOT NULL,
                    outcome TEXT NOT NULL,
                    detail TEXT NOT NULL DEFAULT ''
                )
            ''')
            self.conn.commit()

    def _row_to_dict(self, row: sqlite3.Row | None) -> dict | None:
        if row is None:
            return None
        ref_tz = self._now_fn().tzinfo
        d = dict(row)
        d['notify_desktop'] = bool(d['notify_desktop'])
        d['notify_voice'] = bool(d['notify_voice'])
        d['scheduled_local'] = format_local_dt(d['scheduled_ts'], ref_tz)
        d['next_due_local'] = format_local_dt(d['next_due_ts'], ref_tz)
        d['last_notified_local'] = format_local_dt(d['last_notified_ts'], ref_tz)
        return d

    def create_reminder(self, *, title: str, scheduled_dt: datetime, description: str = '',
                        recurrence: str = '', notify_desktop: bool = True,
                        notify_voice: bool = True) -> dict:
        clean_title = redact_text(str(title or '').replace('\x00', '').strip(), max_len=200)
        if not clean_title:
            raise ValueError('Reminder title cannot be empty.')
        clean_desc = redact_text(str(description or '').replace('\x00', '').strip(), max_len=600)
        now_dt = self._now_fn()
        now_ts = now_dt.timestamp()
        due_ts = scheduled_dt.timestamp()
        tz_label = format_tz_label(scheduled_dt)
        rid = f'rem_{uuid.uuid4().hex[:8]}'

        with self._lock:
            self.conn.execute(
                '''INSERT INTO reminders (
                    id, title, description, scheduled_ts, next_due_ts, timezone,
                    recurrence, status, created_ts, updated_ts, notify_desktop, notify_voice
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?)''',
                (
                    rid, clean_title, clean_desc, due_ts, due_ts, tz_label,
                    recurrence or '', now_ts, now_ts,
                    1 if notify_desktop else 0, 1 if notify_voice else 0,
                ),
            )
            self.conn.commit()
            return self.get_reminder(rid)

    def get_reminder(self, reminder_id: str) -> dict | None:
        rid = str(reminder_id or '').strip()
        if not rid:
            return None
        with self._lock:
            row = self.conn.execute('SELECT * FROM reminders WHERE id = ?', (rid,)).fetchone()
            return self._row_to_dict(row)

    def find_by_query(self, query: str, active_only: bool = False) -> list[dict]:
        q = str(query or '').strip().lower()
        if not q:
            return []
        with self._lock:
            if active_only:
                rows = self.conn.execute(
                    "SELECT * FROM reminders WHERE status = 'pending' ORDER BY next_due_ts ASC"
                ).fetchall()
            else:
                rows = self.conn.execute('SELECT * FROM reminders ORDER BY updated_ts DESC').fetchall()
        matches = []
        for r in rows:
            if q == r['id'].lower() or q in r['title'].lower() or q in (r['description'] or '').lower():
                matches.append(self._row_to_dict(r))
        return matches

    def list_reminders(self, status: str = 'pending', limit: int = 20) -> list[dict]:
        cap = max(1, min(int(limit or 20), 100))
        st = str(status or 'pending').strip().lower()
        with self._lock:
            if st == 'all':
                rows = self.conn.execute(
                    'SELECT * FROM reminders ORDER BY COALESCE(next_due_ts, scheduled_ts) ASC LIMIT ?',
                    (cap,),
                ).fetchall()
            else:
                if st not in VALID_STATUSES:
                    raise ValueError(f'Invalid status filter "{status}".')
                rows = self.conn.execute(
                    'SELECT * FROM reminders WHERE status = ? ORDER BY COALESCE(next_due_ts, scheduled_ts) ASC LIMIT ?',
                    (st, cap),
                ).fetchall()
            return [self._row_to_dict(r) for r in rows]

    def reschedule_reminder(self, reminder_id: str, new_dt: datetime, recurrence: str | None = None) -> dict | None:
        now_ts = self._now_fn().timestamp()
        due_ts = new_dt.timestamp()
        tz_label = format_tz_label(new_dt)
        with self._lock:
            existing = self.get_reminder(reminder_id)
            if existing is None:
                return None
            rec_val = existing['recurrence'] if recurrence is None else recurrence
            self.conn.execute(
                '''UPDATE reminders
                   SET scheduled_ts = ?, next_due_ts = ?, timezone = ?, recurrence = ?,
                       status = 'pending', notified_for_due_ts = NULL, updated_ts = ?
                   WHERE id = ?''',
                (due_ts, due_ts, tz_label, rec_val, now_ts, reminder_id),
            )
            self.conn.commit()
            return self.get_reminder(reminder_id)

    def edit_reminder(self, reminder_id: str, *, title: str | None = None,
                      description: str | None = None, recurrence: str | None = None) -> dict | None:
        now_ts = self._now_fn().timestamp()
        with self._lock:
            existing = self.get_reminder(reminder_id)
            if existing is None:
                return None
            new_title = existing['title'] if not title else redact_text(title.strip(), max_len=200)
            new_desc = existing['description'] if description is None else redact_text(description.strip(), max_len=600)
            new_rec = existing['recurrence'] if recurrence is None else recurrence
            self.conn.execute(
                'UPDATE reminders SET title = ?, description = ?, recurrence = ?, updated_ts = ? WHERE id = ?',
                (new_title, new_desc, new_rec, now_ts, reminder_id),
            )
            self.conn.commit()
            return self.get_reminder(reminder_id)

    def set_status(self, reminder_id: str, new_status: str) -> dict | None:
        if new_status not in VALID_STATUSES:
            raise ValueError(f'Invalid status: {new_status}')
        now_ts = self._now_fn().timestamp()
        clear_due = new_status in ('cancelled', 'completed', 'notified', 'missed')
        with self._lock:
            existing = self.get_reminder(reminder_id)
            if existing is None:
                return None
            self.conn.execute(
                '''UPDATE reminders
                   SET status = ?, next_due_ts = CASE WHEN ? THEN NULL ELSE next_due_ts END, updated_ts = ?
                   WHERE id = ?''',
                (new_status, 1 if clear_due else 0, now_ts, reminder_id),
            )
            self.conn.commit()
            return self.get_reminder(reminder_id)

    def claim_due_reminders(self, now_dt: datetime) -> list[tuple[dict, float, bool]]:
        """Atomically claim all pending reminders with next_due_ts <= now_dt.

        Returns list of (reminder_snapshot, claimed_due_ts, is_missed_overdue).
        Idempotent: updates notified_for_due_ts / next_due_ts / status inside one transaction
        so neither concurrent ticks nor sleep/resume wakeups can double-fire!
        """
        now_ts = now_dt.timestamp()
        claimed = []
        with self._lock:
            cur = self.conn.cursor()
            cur.execute('BEGIN IMMEDIATE')
            try:
                rows = cur.execute(
                    '''SELECT * FROM reminders
                       WHERE status = 'pending' AND next_due_ts IS NOT NULL AND next_due_ts <= ?
                       ORDER BY next_due_ts ASC''',
                    (now_ts,),
                ).fetchall()
                for row in rows:
                    due_ts = float(row['next_due_ts'])
                    already_notified = row['notified_for_due_ts']
                    if already_notified is not None and abs(float(already_notified) - due_ts) < 1e-3:
                        continue
                    overdue = (now_ts - due_ts) > MISSED_GRACE_SECONDS
                    rec = row['recurrence'] or ''
                    if rec:
                        nxt_dt = compute_next_occurrence(rec, now_dt)
                        nxt_ts = nxt_dt.timestamp() if nxt_dt else None
                        new_status = 'pending' if nxt_ts else 'notified'
                    else:
                        nxt_ts = None
                        new_status = 'missed' if overdue else 'notified'

                    cur.execute(
                        '''UPDATE reminders
                           SET status = ?, next_due_ts = ?, last_notified_ts = ?,
                               notified_for_due_ts = ?, updated_ts = ?
                           WHERE id = ?''',
                        (new_status, nxt_ts, now_ts, due_ts, now_ts, row['id']),
                    )
                    snap = self._row_to_dict(row)
                    snap['status'] = new_status
                    snap['next_due_ts'] = nxt_ts
                    claimed.append((snap, due_ts, overdue))
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise
        return claimed

    def record_delivery(self, reminder_id: str, due_ts: float, channel: str,
                        outcome: str, detail: str = ''):
        now_ts = self._now_fn().timestamp()
        with self._lock:
            self.conn.execute(
                '''INSERT INTO reminder_deliveries
                   (reminder_id, due_ts, attempted_ts, channel, outcome, detail)
                   VALUES (?, ?, ?, ?, ?, ?)''',
                (reminder_id, float(due_ts), now_ts, channel, outcome, str(detail or '')[:300]),
            )
            self.conn.commit()

    def get_deliveries(self, reminder_id: str) -> list[dict]:
        with self._lock:
            rows = self.conn.execute(
                'SELECT * FROM reminder_deliveries WHERE reminder_id = ? ORDER BY id ASC',
                (reminder_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def close(self):
        with self._lock:
            try:
                self.conn.close()
            except Exception:
                pass


class WindowsBalloonNotifier:
    """Non-blocking native Win32 system notification using Shell_NotifyIcon (zero PowerShell)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._hwnd = 0
        self._added = False
        self._hicon = 0
        self._ready = threading.Event()
        self._thread = None
        self._error = ''

    def _run_window_thread(self):
        """Create the hidden tray window on this thread and run its message pump.

        Win32 windows belong to the thread that created them, so the window is
        destroyed here as well. The pump also handles TaskbarCreated so the tray
        icon survives an Explorer restart.
        """
        try:
            import win32con
            import win32gui

            class_name = f'S1LF1ReminderTray_{os.getpid()}_{id(self)}'
            wc = win32gui.WNDCLASS()
            wc.hInstance = win32gui.GetModuleHandle(None)
            wc.lpszClassName = class_name
            wc.lpfnWndProc = {
                win32con.WM_CLOSE: self._on_close,
                win32con.WM_DESTROY: self._on_destroy,
                win32gui.RegisterWindowMessage('TaskbarCreated'): self._on_taskbar_created,
            }
            try:
                atom = win32gui.RegisterClass(wc)
            except Exception:
                atom = class_name
            hwnd = win32gui.CreateWindow(
                atom, 'S1LF1 Reminders', 0, 0, 0, 0, 0,
                0, 0, wc.hInstance, None,
            )
        except Exception as exc:
            self._error = str(exc)
            self._ready.set()
            return

        self._hwnd = hwnd
        self._ready.set()
        try:
            win32gui.PumpMessages()
        finally:
            if self._hwnd == hwnd:
                self._hwnd = 0

    def _on_close(self, hwnd, msg, wp, lp):
        try:
            import win32gui
            if self._added:
                win32gui.Shell_NotifyIcon(win32gui.NIM_DELETE, (hwnd, 1))
            win32gui.DestroyWindow(hwnd)
        except Exception:
            pass
        self._added = False
        return 0

    def _on_destroy(self, hwnd, msg, wp, lp):
        try:
            import win32gui
            win32gui.PostQuitMessage(0)
        except Exception:
            pass
        return 0

    def _on_taskbar_created(self, hwnd, msg, wp, lp):
        try:
            import win32con
            import win32gui
            if self._added and self._hicon:
                win32gui.Shell_NotifyIcon(
                    win32gui.NIM_ADD,
                    (hwnd, 1, win32gui.NIF_ICON | win32gui.NIF_TIP,
                     win32con.WM_USER + 20, self._hicon, 'S1LF1 Reminder'),
                )
        except Exception:
            pass
        return 0

    def _ensure_window_locked(self):
        if self._hwnd:
            return self._hwnd
        self._ready.clear()
        self._error = ''
        self._thread = threading.Thread(
            target=self._run_window_thread,
            name='S1LF1ReminderTray',
            daemon=True,
        )
        self._thread.start()
        if not self._ready.wait(timeout=2.0):
            raise RuntimeError('reminder tray window did not start')
        if not self._hwnd:
            raise RuntimeError(self._error or 'reminder tray window unavailable')
        return self._hwnd

    def notify(self, title: str, body: str, scheduled_str: str = '') -> tuple[bool, str]:
        full_body = f'{body}\nScheduled: {scheduled_str}' if scheduled_str else body
        info_title = (title or 'S1LF1 Reminder')[:60]
        info_body = full_body[:250]
        try:
            import win32con
            import win32gui

            with self._lock:
                hwnd = self._ensure_window_locked()
                hicon = win32gui.LoadIcon(0, win32con.IDI_INFORMATION)
                self._hicon = hicon
                if not self._added:
                    win32gui.Shell_NotifyIcon(
                        win32gui.NIM_ADD,
                        (hwnd, 1, win32gui.NIF_ICON | win32gui.NIF_TIP, win32con.WM_USER + 20, hicon, 'S1LF1 Reminder'),
                    )
                    self._added = True
                flags = win32gui.NIF_ICON | win32gui.NIF_TIP | win32gui.NIF_INFO
                nid = (
                    hwnd, 1, flags, win32con.WM_USER + 20, hicon,
                    'S1LF1 Reminder', info_body, 10000, info_title,
                    getattr(win32gui, 'NIIF_INFO', 1),
                )
                win32gui.Shell_NotifyIcon(win32gui.NIM_MODIFY, nid)
                return True, 'accepted_by_shell_notify_icon'
        except Exception as tray_exc:
            # Fallback to non-blocking Win32 MessageBoxTimeoutW on a short-lived daemon thread
            # when Explorer taskbar tray registration is unavailable in the session.
            try:
                import ctypes
                user32 = ctypes.windll.user32
                if not hasattr(user32, 'MessageBoxTimeoutW'):
                    raise RuntimeError('MessageBoxTimeoutW unavailable') from tray_exc

                MB_ICONINFORMATION = 0x00000040
                MB_TOPMOST = 0x00040000
                started = threading.Event()
                err_holder = []

                def _show_popup():
                    try:
                        started.set()
                        rc = user32.MessageBoxTimeoutW(
                            0, full_body[:500], info_title,
                            MB_ICONINFORMATION | MB_TOPMOST, 0, 12000,
                        )
                        if rc == 0:
                            err_holder.append('MessageBoxTimeoutW returned 0')
                    except Exception as inner_exc:
                        err_holder.append(str(inner_exc))
                        started.set()

                t = threading.Thread(target=_show_popup, name='S1LF1ReminderPopup', daemon=True)
                t.start()
                started.wait(timeout=0.5)
                if err_holder:
                    return False, err_holder[0]
                return True, 'accepted_by_messagebox_timeout'
            except Exception as exc:
                logger.warning('Windows notification failed: %s (tray: %s)', exc, tray_exc)
                return False, f'{exc} (tray: {tray_exc})'

    def shutdown(self):
        with self._lock:
            hwnd = self._hwnd
            self._hwnd = 0
        if not hwnd:
            return
        try:
            import win32con
            import win32gui
            win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
        except Exception:
            pass


class ReminderScheduler:
    """Durable background scheduler polling SQLite with sleep/resume & TTS serialization."""

    def __init__(self, store: ReminderStore, *, now_fn=None, notifier_fn=None,
                 speaker_fn=None, voice_enabled_fn=None, ui_emit_fn=None,
                 poll_seconds: float = 1.0):
        self.store = store
        self._now_fn = now_fn or local_now
        self._notifier = WindowsBalloonNotifier() if notifier_fn is None else None
        self._notifier_fn = notifier_fn or self._notifier.notify
        self._speaker_fn = speaker_fn
        self._voice_enabled_fn = voice_enabled_fn or (
            lambda: bool(load_config().get('voice_enabled', True))
        )
        self._ui_emit_fn = ui_emit_fn
        self._poll_seconds = max(0.2, float(poll_seconds))
        self._wake_event = threading.Event()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._voice_lock = threading.Lock()
        self._lock = threading.Lock()

    def start(self):
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._wake_event.clear()
            self._thread = threading.Thread(
                target=self._loop,
                name='S1LF1ReminderScheduler',
                daemon=True,
            )
            self._thread.start()

    def wake(self):
        self._wake_event.set()

    def stop(self):
        self._stop_event.set()
        self._wake_event.set()
        with self._lock:
            t = self._thread
            self._thread = None
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=3.0)

    def _loop(self):
        try:
            while not self._stop_event.is_set():
                try:
                    self.tick_once()
                except Exception as exc:
                    logger.warning('ReminderScheduler tick error: %s', exc)
                self._wake_event.wait(timeout=self._poll_seconds)
                self._wake_event.clear()
        finally:
            if self._notifier is not None:
                self._notifier.shutdown()

    def tick_once(self) -> int:
        """Process all currently due reminders atomically. Returns count fired."""
        now_dt = self._now_fn()
        claimed = self.store.claim_due_reminders(now_dt)
        for snap, due_ts, is_missed in claimed:
            self._deliver(snap, due_ts, is_missed, now_dt.tzinfo)
        return len(claimed)

    def _deliver(self, snap: dict, due_ts: float, is_missed: bool, tz):
        rid = snap['id']
        due_str = format_local_dt(due_ts, tz)
        header = 'S1LF1 Missed Reminder' if is_missed else 'S1LF1 Reminder'
        body = snap['title']
        if snap.get('description'):
            body = f"{snap['title']} — {snap['description']}"

        # 1. Windows desktop notification
        if snap.get('notify_desktop', True):
            try:
                ok_n, detail_n = self._notifier_fn(header, body, due_str)
                self.store.record_delivery(
                    rid, due_ts, 'windows_notification',
                    'accepted' if ok_n else 'failed', detail_n,
                )
            except Exception as exc:
                self.store.record_delivery(rid, due_ts, 'windows_notification', 'failed', str(exc))
        else:
            self.store.record_delivery(rid, due_ts, 'windows_notification', 'skipped_disabled', '')

        # 2. Optional UI event hook (if window open)
        if self._ui_emit_fn is not None:
            try:
                self._ui_emit_fn(snap, due_str, is_missed)
                self.store.record_delivery(rid, due_ts, 'ui_event', 'accepted', '')
            except Exception as exc:
                self.store.record_delivery(rid, due_ts, 'ui_event', 'failed', str(exc))

        # 3. Serialized Voice TTS announcement (independent of microphone activity!)
        if not snap.get('notify_voice', True) or not self._voice_enabled_fn():
            self.store.record_delivery(rid, due_ts, 'voice_tts', 'skipped_disabled', '')
            return
        if self._speaker_fn is None:
            self.store.record_delivery(rid, due_ts, 'voice_tts', 'skipped_disabled', 'no_speaker_configured')
            return

        prefix = 'Master, you missed an earlier reminder: ' if is_missed else 'Master, reminder: '
        spoken_line = f"{prefix}{snap['title']}."
        with self._voice_lock:
            try:
                ok_s, detail_s = self._speaker_fn(spoken_line)
                self.store.record_delivery(
                    rid, due_ts, 'voice_tts',
                    'accepted' if ok_s else 'failed', detail_s,
                )
            except Exception as exc:
                logger.warning('Reminder voice announcement failed: %s', exc)
                self.store.record_delivery(rid, due_ts, 'voice_tts', 'failed', str(exc))


_SINGLETON_LOCK = threading.RLock()
_DEFAULT_STORE: ReminderStore | None = None
_DEFAULT_SCHEDULER: ReminderScheduler | None = None


def get_reminder_store() -> ReminderStore:
    global _DEFAULT_STORE
    with _SINGLETON_LOCK:
        if _DEFAULT_STORE is None:
            _DEFAULT_STORE = ReminderStore()
        return _DEFAULT_STORE


def get_reminder_scheduler() -> ReminderScheduler:
    global _DEFAULT_SCHEDULER
    with _SINGLETON_LOCK:
        if _DEFAULT_SCHEDULER is None:
            store = get_reminder_store()
            _DEFAULT_SCHEDULER = ReminderScheduler(store=store)
        return _DEFAULT_SCHEDULER


def configure_reminder_runtime(*, speaker_fn=None, voice_enabled_fn=None, ui_emit_fn=None, start: bool = True):
    logger.info('Reminder scheduler initialization started.')
    sched = get_reminder_scheduler()
    if speaker_fn is not None:
        sched._speaker_fn = speaker_fn
    if voice_enabled_fn is not None:
        sched._voice_enabled_fn = voice_enabled_fn
    if ui_emit_fn is not None:
        sched._ui_emit_fn = ui_emit_fn
    if start:
        sched.start()
    logger.info('Reminder scheduler initialization completed.')
    return sched


def shutdown_reminder_runtime():
    global _DEFAULT_SCHEDULER, _DEFAULT_STORE
    with _SINGLETON_LOCK:
        sched = _DEFAULT_SCHEDULER
        store = _DEFAULT_STORE
        _DEFAULT_SCHEDULER = None
        _DEFAULT_STORE = None
    if sched is not None:
        sched.stop()
    if store is not None:
        store.close()


atexit.register(shutdown_reminder_runtime)
