"""Human-in-the-loop approval coordinator for Tier 2 operations.

Guarantees:
- Never executes before explicit approval (`approved is True`)
- 60-second default timeout -> defaults to Deny
- No approval callback attached -> defaults to Deny immediately
- Safe cancellation on conversation switch, user stop, or application shutdown
"""

from dataclasses import dataclass
import logging
import threading
import time
import uuid

DEFAULT_APPROVAL_TIMEOUT_SECONDS = 60.0

logger = logging.getLogger('jarvis.security.approval')


@dataclass(frozen=True)
class ApprovalRequest:
    request_id: str
    tool_name: str
    arguments: dict
    tier: str
    impact: str
    timeout_seconds: float
    created_at: float
    conversation_id: str | None = None

    def to_dict(self) -> dict:
        return {
            'requestId': self.request_id,
            'toolName': self.tool_name,
            'arguments': dict(self.arguments),
            'tier': self.tier,
            'impact': self.impact,
            'timeoutSeconds': self.timeout_seconds,
            'createdAt': self.created_at,
            'conversationId': self.conversation_id,
        }


@dataclass(frozen=True)
class ApprovalOutcome:
    approved: bool
    decision: str  # 'approved' | 'denied' | 'timeout' | 'cancelled' | 'no_approver'
    reason: str


class _PendingSlot:
    def __init__(self, request: ApprovalRequest):
        self.request = request
        self.event = threading.Event()
        self.outcome: ApprovalOutcome | None = None


class ApprovalManager:
    """Thread-safe manager for pending human approval requests."""

    def __init__(self, default_timeout: float = DEFAULT_APPROVAL_TIMEOUT_SECONDS):
        self.default_timeout = float(default_timeout)
        self._lock = threading.Lock()
        self._pending: dict[str, _PendingSlot] = {}
        self._prompt_cb = None
        self._resolved_cb = None

    def set_prompt_callback(self, callback):
        with self._lock:
            self._prompt_cb = callback

    def set_resolved_callback(self, callback):
        with self._lock:
            self._resolved_cb = callback

    def pending_requests(self) -> list[ApprovalRequest]:
        with self._lock:
            return [slot.request for slot in self._pending.values()]

    def request_approval(
        self,
        *,
        tool_name: str,
        arguments: dict,
        tier: str,
        impact: str,
        timeout: float | None = None,
        cancel_event: threading.Event | None = None,
        conversation_id: str | None = None,
    ) -> ApprovalOutcome:
        if cancel_event is not None and cancel_event.is_set():
            return ApprovalOutcome(False, 'cancelled', 'Cancelled before approval prompt.')

        with self._lock:
            prompt_cb = self._prompt_cb

        if prompt_cb is None:
            return ApprovalOutcome(
                False,
                'no_approver',
                'Tier 2 operation denied: no interactive user approval channel is active.',
            )

        eff_timeout = self.default_timeout if timeout is None else max(0.01, float(timeout))
        req = ApprovalRequest(
            request_id=str(uuid.uuid4()),
            tool_name=tool_name,
            arguments=dict(arguments or {}),
            tier=tier,
            impact=impact,
            timeout_seconds=eff_timeout,
            created_at=time.time(),
            conversation_id=conversation_id,
        )
        slot = _PendingSlot(req)
        with self._lock:
            self._pending[req.request_id] = slot

        try:
            prompt_cb(req)
        except Exception as exc:
            logger.exception('Approval prompt callback failed')
            with self._lock:
                self._pending.pop(req.request_id, None)
            return ApprovalOutcome(False, 'denied', f'Approval UI error: {exc}')

        deadline = time.monotonic() + eff_timeout
        while not slot.event.is_set():
            if cancel_event is not None and cancel_event.is_set():
                self._finalize_slot(
                    req.request_id,
                    ApprovalOutcome(False, 'cancelled', 'Operation cancelled while awaiting approval.'),
                )
                break
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self._finalize_slot(
                    req.request_id,
                    ApprovalOutcome(
                        False,
                        'timeout',
                        f'Approval timed out after {eff_timeout:g}s (defaulted to Deny).',
                    ),
                )
                break
            wait_slice = min(0.05, remaining) if cancel_event is not None else remaining
            slot.event.wait(timeout=wait_slice)

        return slot.outcome or ApprovalOutcome(False, 'denied', 'Denied by default.')

    def _finalize_slot(self, request_id: str, outcome: ApprovalOutcome) -> bool:
        with self._lock:
            slot = self._pending.pop(request_id, None)
            resolved_cb = self._resolved_cb
            if slot is None:
                return False
            if slot.outcome is None:
                slot.outcome = outcome
            slot.event.set()

        if resolved_cb is not None:
            try:
                resolved_cb(request_id, outcome.approved, outcome.decision, outcome.reason)
            except Exception:
                logger.exception('Approval resolved callback failed')
        return True

    def resolve(self, request_id: str, approved: bool, reason: str = '') -> bool:
        is_approved = approved is True
        decision = 'approved' if is_approved else 'denied'
        default_reason = 'Approved by user.' if is_approved else 'Denied by user.'
        outcome = ApprovalOutcome(is_approved, decision, reason or default_reason)
        return self._finalize_slot(str(request_id or ''), outcome)

    def cancel_all(self, reason: str = 'cancelled') -> int:
        with self._lock:
            ids = list(self._pending.keys())
        count = 0
        for rid in ids:
            if self._finalize_slot(
                rid,
                ApprovalOutcome(False, 'cancelled', f'Approval denied ({reason}).'),
            ):
                count += 1
        return count
