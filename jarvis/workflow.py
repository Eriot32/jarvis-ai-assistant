"""Bounded Cross-Application Workflow Orchestrator for J.A.R.V.I.S.

Coordinates existing registered tools (Browser, Windows UIA/App Automation,
Filesystem, Reminders) through `execute_tool()` -> `PolicyEngine`, tracking
per-step state, HWND/PID/browser-session bindings, verification, and cleanup.
"""

from dataclasses import dataclass, field
import json
import logging
import os
import threading
import time
import uuid

logger = logging.getLogger('jarvis.workflow')

MAX_WORKFLOW_STEPS = 12
DEFAULT_WORKFLOW_TIMEOUT_SECONDS = 120.0

_FAILURE_PREFIXES = (
    'FAILED:', 'Error', 'Permission denied', 'Security policy blocked',
    'BLOCKED_BY_DIALOG:', 'AMBIGUOUS:', 'NOT VERIFIED:',
)

_REMOVED_APP_AUTOMATION_TOOLS = frozenset({
    'list_open_windows',
    'launch_application_session',
    'focus_application_window',
    'close_application_window',
})


@dataclass
class WorkflowStep:
    name: str
    tool: str
    args: dict = field(default_factory=dict)
    verify_contains: str = ''
    status: str = 'pending'
    result: str = ''
    verified: bool = False

    def to_dict(self) -> dict:
        return {
            'name': self.name,
            'tool': self.tool,
            'status': self.status,
            'verified': self.verified,
            'result': self.result[:400],
        }


def _verify_file_write(tool_name: str, args: dict) -> tuple[bool, str]:
    """Independently verify that a filesystem write/append actually landed on disk."""
    raw_path = str((args or {}).get('path') or '').strip()
    if not raw_path:
        return False, 'NOT VERIFIED: No destination path provided for file write.'
    try:
        from jarvis.tools.files import _active_path_policy
        check = _active_path_policy().validate_write(raw_path)
        expanded = check.resolved_path or os.path.abspath(os.path.expandvars(os.path.expanduser(raw_path)))
    except Exception:
        expanded = os.path.abspath(os.path.expandvars(os.path.expanduser(raw_path)))
    if not os.path.exists(expanded):
        return False, f'NOT VERIFIED: File does not exist at {expanded}.'
    if not os.path.isfile(expanded):
        return False, f'NOT VERIFIED: Destination is not a regular file: {expanded}.'
    try:
        if os.path.getsize(expanded) <= 0:
            return False, f'NOT VERIFIED: File at {expanded} is empty (0 bytes).'
        with open(expanded, 'r', encoding='utf-8', errors='replace') as f:
            disk_content = f.read()
    except Exception as exc:
        return False, f'NOT VERIFIED: Could not read back {expanded}: {exc}'
    expected = (args or {}).get('content')
    if tool_name == 'write_file' and expected is not None and disk_content != str(expected):
        return False, f'NOT VERIFIED: Content on disk at {expanded} does not match expected content.'
    if tool_name == 'append_file' and expected is not None and str(expected) not in disk_content:
        return False, f'NOT VERIFIED: Appended content not found in {expanded}.'
    return True, ''


class CrossAppWorkflow:
    """Executes an ordered sequence of existing tools with state & cleanup."""

    def __init__(self, *, objective: str, steps: list[WorkflowStep],
                 conversation_id: str = 'default', executor=None,
                 cancel_event: threading.Event | None = None,
                 timeout_seconds: float = DEFAULT_WORKFLOW_TIMEOUT_SECONDS,
                 cleanup_browser: bool = True):
        if len(steps) > MAX_WORKFLOW_STEPS:
            raise ValueError(f'Workflow exceeds maximum of {MAX_WORKFLOW_STEPS} steps.')
        self.workflow_id = f'wf_{uuid.uuid4().hex[:8]}'
        self.objective = str(objective or '').strip()
        self.conversation_id = str(conversation_id or 'default')
        self.steps = list(steps)
        if executor is None:
            from jarvis.tools.registry import execute_tool
            self._executor = execute_tool
        else:
            self._executor = executor
        self._cancel_event = cancel_event
        self._timeout_seconds = max(1.0, float(timeout_seconds or DEFAULT_WORKFLOW_TIMEOUT_SECONDS))
        self._cleanup_browser = bool(cleanup_browser)

        self.browser_session_id: str = ''
        self.status: str = 'pending'
        self.verified: bool = False
        self.started_at: float | None = None
        self.completed_at: float | None = None
        self._started_browser_here: bool = False

    def _is_cancelled(self) -> bool:
        return bool(self._cancel_event is not None and self._cancel_event.is_set())

    def _resolve_args(self, raw_args: dict) -> dict:
        resolved = {}
        for k, v in (raw_args or {}).items():
            if v in ('$app_hwnd', '$app_pid'):
                raise ValueError(
                    f'Unsupported capability: "{v}" belonged to removed Windows Application Automation.'
                )
            elif v == '$browser_session_id' and self.browser_session_id:
                resolved[k] = self.browser_session_id
            else:
                resolved[k] = v
        return resolved

    def _capture_bindings(self, tool_name: str, result_str: str):
        try:
            data = json.loads(result_str)
        except Exception:
            return
        if not isinstance(data, dict):
            return
        if tool_name == 'browser_start' and data.get('session_id'):
            self.browser_session_id = str(data['session_id'])
            self._started_browser_here = True

    def run(self) -> dict:
        self.started_at = time.time()
        self.status = 'running'
        deadline = time.monotonic() + self._timeout_seconds
        any_failed = False
        any_not_verified = False

        try:
            for idx, step in enumerate(self.steps):
                if self._is_cancelled():
                    self.status = 'cancelled'
                    for rem in self.steps[idx:]:
                        rem.status = 'cancelled'
                    break
                if time.monotonic() >= deadline:
                    self.status = 'failed'
                    step.status = 'failed'
                    step.result = f'FAILED: Workflow exceeded {self._timeout_seconds:.0f}s timeout.'
                    any_failed = True
                    for rem in self.steps[idx + 1:]:
                        rem.status = 'skipped'
                    break

                step.status = 'running'
                if step.tool in _REMOVED_APP_AUTOMATION_TOOLS:
                    step.status = 'failed'
                    step.result = f'FAILED: Unsupported capability — "{step.tool}" (Windows Application Automation) has been removed.'
                    any_failed = True
                    for rem in self.steps[idx + 1:]:
                        rem.status = 'skipped'
                    break
                try:
                    args = self._resolve_args(step.args)
                except ValueError as exc:
                    step.status = 'failed'
                    step.result = f'FAILED: {exc}'
                    any_failed = True
                    for rem in self.steps[idx + 1:]:
                        rem.status = 'skipped'
                    break
                try:
                    raw_res = str(self._executor(step.tool, args))
                except Exception as exc:
                    raw_res = f'FAILED: {exc}'
                step.result = raw_res

                if raw_res.startswith(_FAILURE_PREFIXES):
                    step.status = 'failed'
                    any_failed = True
                    for rem in self.steps[idx + 1:]:
                        rem.status = 'skipped'
                    break

                self._capture_bindings(step.tool, raw_res)
                if step.tool in ('write_file', 'append_file'):
                    ok_fs, fs_err = _verify_file_write(step.tool, args)
                    if not ok_fs:
                        step.verified = False
                        step.status = 'not_verified'
                        step.result = f'{raw_res}\n{fs_err}'.strip()
                        any_not_verified = True
                        for rem in self.steps[idx + 1:]:
                            rem.status = 'skipped'
                        break
                if step.verify_contains:
                    if step.verify_contains in raw_res:
                        step.verified = True
                        step.status = 'completed'
                    else:
                        step.verified = False
                        step.status = 'not_verified'
                        any_not_verified = True
                        for rem in self.steps[idx + 1:]:
                            rem.status = 'skipped'
                        break
                else:
                    step.verified = True
                    step.status = 'completed'

            if self.status == 'running':
                if any_failed:
                    self.status = 'failed'
                elif any_not_verified:
                    self.status = 'not_verified'
                else:
                    self.status = 'completed'
                    self.verified = all(s.verified for s in self.steps)
        finally:
            if self._cleanup_browser and self._started_browser_here and self.browser_session_id:
                try:
                    self._executor('browser_close', {'session_id': self.browser_session_id})
                except Exception:
                    pass
            self.completed_at = time.time()

        return {
            'workflow_id': self.workflow_id,
            'conversation_id': self.conversation_id,
            'objective': self.objective,
            'status': self.status,
            'verified': self.verified,
            'browser_session_id': self.browser_session_id,
            'started_at': self.started_at,
            'completed_at': self.completed_at,
            'steps': [s.to_dict() for s in self.steps],
        }
