"""Shared implementation for OpenAI Chat-Completions-compatible providers.

openai, groq, and openrouter all speak this protocol (verified against each
provider's official documentation). Differences live in small class
attributes plus provider-specific extras. Serialization is pass-through
because the canonical message/tool formats ARE OpenAI Chat Completions
formats; parsing canonicalizes the native response into jarvis.llm.base.
"""
from jarvis.llm.base import LLMResponse, ProviderError, ToolCall, Usage
from jarvis.llm.capabilities import ProviderCapabilities

#finish_reason → normalized mapping (OpenAI semantics)
_FINISH_MAP = {
    'stop': 'stop',
    'length': 'length',
    'tool_calls': 'tool_calls',
    'function_call': 'other',     # deprecated native field
    'content_filter': 'other',
}
# Documented markers of recoverable context-length rejections (§6).
_CONTEXT_MARKERS = (
    'context_length_exceeded', 'maximum context length',
    'prompt is too long', 'input token count exceeds',
)

OUTPUT_CAP = 500          # same cap semantics across adapters (§1.4)
TEMPERATURE = 0.35        # existing behavior, preserved


class OpenAICompatProvider:
    """Base adapter for one OpenAI-compatible endpoint."""

    PROVIDER_ID = None              # set by subclasses
    CAP_PARAM = 'max_tokens'        # output-cap parameter name (§1.4)
    DEFAULT_ENDPOINT = None         # None → SDK's own default endpoint

    def __init__(self, api_key, model, base_url=None, timeout=60.0, max_retries=1, client=None):
        self.api_key = api_key or ''
        self.model = model
        self.base_url = (base_url or '').strip() or self.DEFAULT_ENDPOINT
        self._client = client if client is not None else self._build_client(timeout, max_retries)

    def _build_client(self, timeout, max_retries):
        import openai as openai_sdk
        kwargs = {'api_key': self.api_key, 'timeout': timeout, 'max_retries': max_retries}
        if self.base_url:
            kwargs['base_url'] = self.base_url
        return openai_sdk.OpenAI(**kwargs)

    # -- serialization (pass-through: canonical == wire format) ----------

    def serialize_messages(self, messages):
        return list(messages)

    def serialize_tools(self, tools):
        return list(tools)

    # -- completion -------------------------------------------------------

    def complete(self, messages, tools):
        kwargs = {
            'model': self.model,
            'messages': self.serialize_messages(messages),
            'temperature': TEMPERATURE,
        }
        kwargs[self.CAP_PARAM] = OUTPUT_CAP
        if tools:
            kwargs['tools'] = self.serialize_tools(tools)
            kwargs['tool_choice'] = 'auto'
        try:
            raw = self._client.chat.completions.create(**kwargs)
        except Exception as exc:
            self.classify_exception(exc)
        return self.parse_response(raw)

    # -- response canonicalization ----------------------------------------

    def parse_response(self, raw):
        self._raise_if_in_body_error(raw)

        choices = getattr(raw, 'choices', None)
        if not choices:
            raise ProviderError(
                'Provider returned a completion with no choices.',
                provider=self.PROVIDER_ID, kind='malformed_response',
                api_key=self.api_key,
            )
        choice = choices[0]
        message = choice.message
        text = getattr(message, 'content', None) or ''
        native_calls = getattr(message, 'tool_calls', None) or ()

        tool_calls = tuple(
            ToolCall(
                id=tc.id,
                name=tc.function.name,
                arguments=tc.function.arguments,
            )
            for tc in native_calls
        )

        raw_finish = getattr(choice, 'finish_reason', None)
        finish = _FINISH_MAP.get(raw_finish, 'other')
        if finish != 'tool_calls' and tool_calls:
            # Normalized finish reflects content (matches OpenAI semantics):
            # tool calls present → 'tool_calls'.
            finish = 'tool_calls'

        status = 'ok' if (text or tool_calls) else 'empty'

        return LLMResponse(
            text=text,
            tool_calls=tool_calls,
            finish_reason=finish,
            raw_finish_reason=raw_finish,
            status=status,
            usage=self._parse_usage(raw),
            provider=self.PROVIDER_ID,
            model=getattr(raw, 'model', None) or self.model,
        )

    def _parse_usage(self, raw):
        usage = getattr(raw, 'usage', None)
        if usage is None:
            return None
        return Usage(
            input_tokens=getattr(usage, 'prompt_tokens', None),
            output_tokens=getattr(usage, 'completion_tokens', None),
            total_tokens=getattr(usage, 'total_tokens', None),
        )

    def _raise_if_in_body_error(self, raw):
        """OpenRouter may return errors in-body with HTTP 200 (documented)."""
        error = getattr(raw, 'error', None)
        if not error:
            return
        message = error.get('message', 'Provider returned an error.') if isinstance(error, dict) else str(error)
        code = error.get('code') if isinstance(error, dict) else None
        if code == 408:
            kind = 'connection'
        elif isinstance(code, int) and code >= 500:
            kind = 'server'
        else:
            # includes 402 insufficient credits
            kind = 'invalid_request'
        raise ProviderError(
            f'Provider error (HTTP {code}): {message}',
            provider=self.PROVIDER_ID, kind=kind, api_key=self.api_key,
        )

    # -- error classification (§6) -----------------------------------------

    def classify_exception(self, exc):
        """Convert an SDK exception into a raised ProviderError."""
        raise self._classify_exception(exc)

    def _classify_exception(self, exc):
        import openai as openai_sdk

        if isinstance(exc, openai_sdk.AuthenticationError):
            kind = 'auth'
        elif isinstance(exc, openai_sdk.RateLimitError):
            kind = 'rate_limit'
        elif isinstance(exc, openai_sdk.APIConnectionError):
            kind = 'connection'
        elif isinstance(exc, openai_sdk.BadRequestError):
            text = str(exc).lower()
            kind = ('context_length'
                    if any(marker in text for marker in _CONTEXT_MARKERS)
                    else 'invalid_request')
        elif isinstance(exc, openai_sdk.APIStatusError):
            kind = 'server' if getattr(exc, 'status_code', 0) >= 500 else 'invalid_request'
        else:
            kind = 'unknown'
        return ProviderError(
            str(exc) or exc.__class__.__name__,
            provider=self.PROVIDER_ID, kind=kind, api_key=self.api_key,
        )

    # -- capabilities -------------------------------------------------------

    def capabilities(self):
        return ProviderCapabilities(
            provider=self.PROVIDER_ID, tool_calling_default=True,
            supports_base_url_override=True,
        )
