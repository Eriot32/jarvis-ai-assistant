"""Registered tools for Phase 4 / Task 3: Persistent Reminder & Scheduling Management."""

import json

from jarvis.reminders import (
    get_reminder_scheduler,
    get_reminder_store,
    normalize_recurrence,
    parse_schedule_input,
)
from jarvis.tools.registry import register


def _schema(name, description, parameters):
    return {
        'type': 'function',
        'function': {
            'name': name,
            'description': description,
            'parameters': parameters,
        },
    }


def _get_store():
    return get_reminder_store()


def _get_scheduler():
    sched = get_reminder_scheduler()
    sched.start()
    return sched


def _resolve_target_reminder(store, reminder_id: str = '', query: str = '', active_only: bool = False):
    rid = str(reminder_id or '').strip()
    if rid:
        found = store.get_reminder(rid)
        if found is None:
            return None, f'FAILED: Reminder "{rid}" does not exist.'
        return found, ''
    q = str(query or '').strip()
    if not q:
        return None, 'FAILED: Provide either reminder_id or query.'
    matches = store.find_by_query(q, active_only=active_only)
    if not matches:
        return None, f'FAILED: No reminder matched "{q}".'
    if len(matches) > 1:
        cands = [
            {'id': m['id'], 'title': m['title'], 'status': m['status'], 'next_due_local': m['next_due_local']}
            for m in matches[:6]
        ]
        return None, f'AMBIGUOUS: Multiple reminders matched "{q}": {json.dumps(cands, ensure_ascii=False)}'
    return matches[0], ''


@register(_schema(
    'create_reminder',
    (
        "Use when asked to set any reminder (relative delay, specific time, or recurring). "
        "Don't use when saving unscheduled notes. "
        'EN: "remind me in 10 minutes" ID: "ingatkan saya besok jam 8 pagi"'
    ),
    {
        'type': 'object',
        'properties': {
            'title': {'type': 'string', 'description': 'Short reminder title.'},
            'when': {'type': 'string', 'description': 'Schedule e.g. "in 30 minutes", "tomorrow at 8 AM", "every Monday at 9 AM", or ISO timestamp.'},
            'description': {'type': 'string', 'description': 'Optional extra details.'},
            'recurrence': {'type': 'string', 'description': 'Optional explicit recurrence rule.'},
            'notify_voice': {'type': 'boolean', 'description': 'Announce verbally if voice is enabled (default true).'},
        },
        'required': ['title', 'when'],
    },
))
def create_reminder(title, when, description='', recurrence='', notify_voice=True):
    store = _get_store()
    parsed = parse_schedule_input(when, recurrence=recurrence, now=store._now_fn())
    if not parsed.ok or parsed.scheduled_dt is None:
        return f'FAILED: {parsed.error}'
    try:
        rec = store.create_reminder(
            title=title,
            scheduled_dt=parsed.scheduled_dt,
            description=description,
            recurrence=parsed.recurrence,
            notify_desktop=True,
            notify_voice=bool(notify_voice),
        )
    except ValueError as exc:
        return f'FAILED: {exc}'
    _get_scheduler().wake()
    return json.dumps({'ok': True, 'reminder': rec}, ensure_ascii=False)


@register(_schema(
    'list_reminders',
    (
        "Use when listing upcoming, pending, missed, or past scheduled reminders. "
        "Don't use when recalling general memory notes. "
        'EN: "list my upcoming reminders" ID: "lihat daftar pengingat saya"'
    ),
    {
        'type': 'object',
        'properties': {
            'status': {
                'type': 'string',
                'enum': ['pending', 'notified', 'completed', 'cancelled', 'missed', 'all'],
                'description': 'Filter by status (default pending).',
            },
            'limit': {'type': 'integer', 'description': 'Maximum records to return (default 20).'},
        },
        'required': [],
    },
))
def list_reminders(status='pending', limit=20):
    store = _get_store()
    try:
        items = store.list_reminders(status=status, limit=limit)
    except ValueError as exc:
        return f'FAILED: {exc}'
    return json.dumps({'ok': True, 'count': len(items), 'reminders': items}, ensure_ascii=False)


@register(_schema(
    'inspect_reminder',
    (
        "Use when inspecting full details and delivery history of one reminder. "
        "Don't use when listing all reminders. "
        'EN: "inspect reminder rem_1234abcd" ID: "periksa detail pengingat rem_1234abcd"'
    ),
    {
        'type': 'object',
        'properties': {
            'reminder_id': {'type': 'string', 'description': 'Exact reminder ID e.g. rem_1234abcd.'},
            'query': {'type': 'string', 'description': 'Title keyword if ID is unknown.'},
        },
        'required': [],
    },
))
def inspect_reminder(reminder_id='', query=''):
    store = _get_store()
    rec, err = _resolve_target_reminder(store, reminder_id=reminder_id, query=query, active_only=False)
    if err:
        return err
    deliveries = store.get_deliveries(rec['id'])
    return json.dumps({'ok': True, 'reminder': rec, 'deliveries': deliveries}, ensure_ascii=False)


@register(_schema(
    'reschedule_reminder',
    (
        "Use when changing the scheduled time or recurrence of an existing reminder. "
        "Don't use when creating a brand new reminder. "
        'EN: "move my standup reminder to 10 AM tomorrow" ID: "jadwalkan ulang pengingat saya"'
    ),
    {
        'type': 'object',
        'properties': {
            'when': {'type': 'string', 'description': 'New schedule time or natural expression.'},
            'reminder_id': {'type': 'string', 'description': 'Exact reminder ID.'},
            'query': {'type': 'string', 'description': 'Title search if ID is unknown.'},
        },
        'required': ['when'],
    },
))
def reschedule_reminder(when, reminder_id='', query=''):
    store = _get_store()
    rec, err = _resolve_target_reminder(store, reminder_id=reminder_id, query=query, active_only=False)
    if err:
        return err
    parsed = parse_schedule_input(when, recurrence=rec.get('recurrence', ''), now=store._now_fn())
    if not parsed.ok or parsed.scheduled_dt is None:
        return f'FAILED: {parsed.error}'
    updated = store.reschedule_reminder(rec['id'], parsed.scheduled_dt, recurrence=parsed.recurrence)
    _get_scheduler().wake()
    return json.dumps({'ok': True, 'reminder': updated}, ensure_ascii=False)


@register(_schema(
    'edit_reminder',
    (
        "Use when updating the title, description, or recurrence of an existing reminder. "
        "Don't use when cancelling a reminder. "
        'EN: "rename reminder rem_1234 to Team Sync" ID: "ubah judul pengingat rem_1234"'
    ),
    {
        'type': 'object',
        'properties': {
            'reminder_id': {'type': 'string', 'description': 'Exact reminder ID.'},
            'query': {'type': 'string', 'description': 'Title search if ID is unknown.'},
            'title': {'type': 'string', 'description': 'Updated title.'},
            'description': {'type': 'string', 'description': 'Updated description.'},
            'recurrence': {'type': 'string', 'description': 'Updated recurrence rule.'},
        },
        'required': [],
    },
))
def edit_reminder(reminder_id='', query='', title='', description=None, recurrence=None):
    store = _get_store()
    rec, err = _resolve_target_reminder(store, reminder_id=reminder_id, query=query, active_only=False)
    if err:
        return err
    norm_rec = None
    if recurrence is not None:
        ok_r, norm_rec, r_err = normalize_recurrence(recurrence)
        if not ok_r:
            return f'FAILED: {r_err}'
    updated = store.edit_reminder(
        rec['id'],
        title=title or None,
        description=description,
        recurrence=norm_rec,
    )
    _get_scheduler().wake()
    return json.dumps({'ok': True, 'reminder': updated}, ensure_ascii=False)


@register(_schema(
    'cancel_reminder',
    (
        "Use when cancelling a scheduled or recurring reminder so it no longer fires. "
        "Don't use when cancelling Windows system shutdown. "
        'EN: "cancel my 8 AM reminder" ID: "batalkan pengingat jam 8 saya"'
    ),
    {
        'type': 'object',
        'properties': {
            'reminder_id': {'type': 'string', 'description': 'Exact reminder ID.'},
            'query': {'type': 'string', 'description': 'Title search if ID is unknown.'},
        },
        'required': [],
    },
))
def cancel_reminder(reminder_id='', query=''):
    store = _get_store()
    rec, err = _resolve_target_reminder(store, reminder_id=reminder_id, query=query, active_only=True)
    if err:
        return err
    store.set_status(rec['id'], 'cancelled')
    _get_scheduler().wake()
    return f'SUCCESS: Cancelled reminder "{rec["title"]}" ({rec["id"]}).'


@register(_schema(
    'complete_reminder',
    (
        "Use when marking an existing reminder as completed/done. "
        "Don't use when creating a reminder. "
        'EN: "mark reminder rem_1234 as completed" ID: "tandai pengingat rem_1234 selesai"'
    ),
    {
        'type': 'object',
        'properties': {
            'reminder_id': {'type': 'string', 'description': 'Exact reminder ID.'},
            'query': {'type': 'string', 'description': 'Title search if ID is unknown.'},
        },
        'required': [],
    },
))
def complete_reminder(reminder_id='', query=''):
    store = _get_store()
    rec, err = _resolve_target_reminder(store, reminder_id=reminder_id, query=query, active_only=False)
    if err:
        return err
    store.set_status(rec['id'], 'completed')
    _get_scheduler().wake()
    return f'SUCCESS: Marked reminder "{rec["title"]}" ({rec["id"]}) as completed.'
