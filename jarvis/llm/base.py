"""Canonical LLM contract owned by J.A.R.V.I.S.

Every provider adapter translates its native request/response formats into
the structures defined here. Provider-specific types must never leak past
the adapter layer into the agent core, tool registry, or UI.
"""
import json

# Normalized finish reasons (see M2.1 architecture report §1.1).
NORMALIZED_FINISH_REASONS = ('stop', 'length', 'tool_calls', 'other')
# Response statuses distinguishing normal completion / empty / malformed payload.
RESPONSE_STATUSES = ('ok', 'empty', 'malformed')

# Provider error kinds (§6). Only context_length is ever retried, and only once.
ERROR_KINDS = (
    'auth', 'rate_limit', 'connection', 'invalid_request', 'context_length',
    'capability', 'malformed_response', 'server', 'unknown',
)
RETRYABLE_KINDS = ('context_length',)


class ProviderError(Exception):
    """A classified provider failure.

    ``message`` may carry provider detail for logs; ``user_message`` is the
    sanitized variant shown to the user (API keys redacted).
    """

    def __init__(self, message, *, provider, kind, api_key=None):
        if kind not in ERROR_KINDS:
            raise ValueError(f'Unknown provider error kind: {kind!r}')
        # Redact BEFORE Exception.__init__ stores the message: str(err),
        # err.args, and tracebacks must all be safe for logs.
        message = self._redact(message, api_key)
        super().__init__(message)
        self.provider = provider
        self.kind = kind
        self.api_key = api_key
        self.user_message = message

    @property
    def retryable(self):
        return self.kind in RETRYABLE_KINDS

    @staticmethod
    def _redact(text, api_key):
        if api_key and api_key in text:
            return text.replace(api_key, '[redacted]')
        return text


def _validate_json_object_arguments(arguments, source):
    """Ensure tool-call arguments are a JSON object string (canonical form)."""
    try:
        parsed = json.loads(arguments)
    except (TypeError, ValueError) as exc:
        raise ProviderError(
            f'Malformed tool-call arguments from {source}: {arguments!r}',
            provider=source, kind='malformed_response',
        ) from exc
    if not isinstance(parsed, dict):
        raise ProviderError(
            f'Tool-call arguments must be a JSON object, got {type(parsed).__name__}',
            provider=source, kind='malformed_response',
        )


class ToolCall:
    """One requested tool invocation, in canonical form.

    ``arguments`` is a JSON object STRING — the shape the agent controller
    and history persistence already use.
    """

    __slots__ = ('id', 'name', 'arguments')

    def __init__(self, id, name, arguments):
        if not id:
            raise ProviderError(
                'Tool call id must not be empty', provider='core', kind='malformed_response'
            )
        if not name:
            raise ProviderError(
                'Tool call name must not be empty', provider='core', kind='malformed_response'
            )
        _validate_json_object_arguments(arguments, 'core')
        self.id = id
        self.name = name
        self.arguments = arguments

    def __repr__(self):
        return f'ToolCall(id={self.id!r}, name={self.name!r})'

    def __eq__(self, other):
        return (
            isinstance(other, ToolCall)
            and self.id == other.id
            and self.name == other.name
            and self.arguments == other.arguments
        )


class Usage:
    """Normalized token usage. Unknown values stay None — never invented."""

    __slots__ = ('input_tokens', 'output_tokens', 'total_tokens', 'reasoning_tokens')

    def __init__(self, input_tokens=None, output_tokens=None, total_tokens=None,
                 reasoning_tokens=None):
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.total_tokens = total_tokens
        self.reasoning_tokens = reasoning_tokens

    def __eq__(self, other):
        return (
            isinstance(other, Usage)
            and self.input_tokens == other.input_tokens
            and self.output_tokens == other.output_tokens
            and self.total_tokens == other.total_tokens
            and self.reasoning_tokens == other.reasoning_tokens
        )


class LLMResponse:
    """Canonical response every provider adapter must produce.

    Provider errors are NOT LLMResponses — they raise ProviderError.
    """

    __slots__ = (
        'text', 'tool_calls', 'finish_reason', 'raw_finish_reason',
        'status', 'usage', 'provider', 'model', 'continuation', 'reasoning',
    )

    def __init__(self, text, tool_calls, finish_reason, raw_finish_reason,
                 status, usage, provider, model, continuation=None, reasoning=None):
        if finish_reason not in NORMALIZED_FINISH_REASONS:
            raise ProviderError(
                f'Invalid normalized finish_reason: {finish_reason!r}',
                provider=provider, kind='malformed_response',
            )
        if status not in RESPONSE_STATUSES:
            raise ProviderError(
                f'Invalid response status: {status!r}',
                provider=provider, kind='malformed_response',
            )
        if not provider or not model:
            raise ProviderError(
                'LLMResponse requires provider and model identification',
                provider=provider or '?', kind='malformed_response',
            )
        self.text = text
        self.tool_calls = tuple(tool_calls)
        self.finish_reason = finish_reason
        self.raw_finish_reason = raw_finish_reason
        self.status = status
        self.usage = usage
        self.provider = provider
        self.model = model
        self.continuation = continuation
        self.reasoning = reasoning
