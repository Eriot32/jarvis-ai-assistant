"""Persistent security execution audit logger with secret & content redaction.

Appends one JSON object per tool invocation to `data/security_audit.jsonl`.
Never stores API keys, passwords, tokens, clipboard bodies, or private file contents.
"""

from datetime import datetime, timezone
import json
import logging
import os
import re
import threading

from jarvis.config import DATA_DIR

logger = logging.getLogger('jarvis.security.audit')

_SENSITIVE_KEY_TOKENS = (
    'api_key', 'apikey', 'password', 'passwd', 'pwd', 'secret',
    'token', 'authorization', 'bearer', 'credential', 'private_key', 'pin',
)

_PAYLOAD_BODY_KEYS = frozenset({
    'content', 'find_text', 'replace_text', 'text',
})

_OUTPUT_REDACTED_TOOLS = frozenset({
    'read_file', 'clipboard', 'recall',
})

_SECRET_PATTERNS = (
    re.compile(r'\bsk-[A-Za-z0-9_-]{12,}\b'),
    re.compile(r'\bAIza[0-9A-Za-z_-]{20,}\b'),
    re.compile(r'\bgsk_[A-Za-z0-9_-]{16,}\b'),
    re.compile(r'\bgh[pousr]_[A-Za-z0-9]{16,}\b'),
    re.compile(r'(?i)\bBearer\s+[A-Za-z0-9._\-+/=]{12,}'),
    re.compile(r'\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b'),
    re.compile(r'(?i)((?:api[_-]?key|password|passwd|secret|token)\s*[:=]\s*)([^\s,;\"\']+)'),
)


def utc_iso_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds')


def redact_text(value: str, max_len: int = 400) -> str:
    """Scrub secret patterns from free-form text and cap length."""
    text = str(value or '')
    for idx, pat in enumerate(_SECRET_PATTERNS):
        if idx == len(_SECRET_PATTERNS) - 1:
            text = pat.sub(r'\1[REDACTED]', text)
        else:
            text = pat.sub('[REDACTED]', text)
    if len(text) > max_len:
        text = f'{text[:max_len]}… [truncated {len(text)} chars]'
    return text


def _looks_sensitive_name(name: str) -> bool:
    low = str(name or '').strip().lower()
    return any(tok in low for tok in _SENSITIVE_KEY_TOKENS)


def redact_arguments(tool_name: str, args: dict | None, for_ui: bool = False) -> dict:
    """Return a sanitized copy of tool arguments safe for audit logs (or UI display)."""
    if not isinstance(args, dict):
        return {}

    note_key_is_secret = (
        tool_name in ('remember', 'recall')
        and _looks_sensitive_name(str(args.get('key', '')))
    ) or (
        tool_name == 'browser_fill'
        and any(_looks_sensitive_name(str(args.get(f, ''))) for f in ('label', 'name', 'placeholder', 'test_id'))
    )

    clean = {}
    for k, v in args.items():
        k_str = str(k)
        if _looks_sensitive_name(k_str) or (note_key_is_secret and k_str == 'value'):
            clean[k_str] = '[REDACTED]'
            continue
        if not for_ui and k_str in _PAYLOAD_BODY_KEYS and isinstance(v, str):
            clean[k_str] = f'<redacted payload: {len(v)} chars>'
            continue
        if isinstance(v, dict):
            clean[k_str] = redact_arguments(tool_name, v, for_ui=for_ui)
        elif isinstance(v, list):
            clean[k_str] = [
                redact_text(item, max_len=200) if isinstance(item, str) else item
                for item in v[:25]
            ]
        elif isinstance(v, str):
            limit = 600 if for_ui else 300
            clean[k_str] = redact_text(v, max_len=limit)
        else:
            clean[k_str] = v
    return clean


def redact_result(tool_name: str, result_text: str, failed: bool) -> str:
    """Summarize or scrub tool output so private file/clipboard/note data stays out of logs."""
    raw = str(result_text or '')
    if not failed and tool_name in _OUTPUT_REDACTED_TOOLS:
        return f'<redacted {tool_name} output: {len(raw)} chars>'
    return redact_text(raw, max_len=400)


class AuditLogger:
    """Thread-safe persistent JSONL audit log for tool policy & execution."""

    MAX_BYTES = 5_000_000

    def __init__(self, log_path: str | None = None):
        self.log_path = log_path or os.path.join(DATA_DIR, 'security_audit.jsonl')
        self._lock = threading.Lock()

    def record(
        self,
        *,
        request_id: str,
        tool_name: str,
        arguments: dict | None,
        tier: str,
        tier_level: int,
        approval_decision: str,
        started_at: str,
        completed_at: str,
        actual_result: str,
        failure_reason: str | None = None,
    ) -> dict:
        failed = bool(failure_reason)
        entry = {
            'request_id': request_id,
            'tool_name': str(tool_name),
            'arguments': redact_arguments(tool_name, arguments, for_ui=False),
            'tier': str(tier),
            'tier_level': int(tier_level),
            'approval_decision': str(approval_decision),
            'started_at': started_at,
            'completed_at': completed_at,
            'actual_result': redact_result(tool_name, actual_result, failed=failed),
            'failure_reason': redact_text(failure_reason, max_len=300) if failure_reason else None,
        }
        line = json.dumps(entry, ensure_ascii=False) + '\n'
        with self._lock:
            try:
                parent = os.path.dirname(os.path.abspath(self.log_path))
                if parent:
                    os.makedirs(parent, exist_ok=True)
                if os.path.exists(self.log_path):
                    try:
                        if os.path.getsize(self.log_path) >= self.MAX_BYTES:
                            bak = self.log_path + '.1'
                            if os.path.exists(bak):
                                os.remove(bak)
                            os.replace(self.log_path, bak)
                    except OSError:
                        pass
                with open(self.log_path, 'a', encoding='utf-8') as f:
                    f.write(line)
            except Exception:
                logger.exception('Failed to write security audit record')
        return entry
