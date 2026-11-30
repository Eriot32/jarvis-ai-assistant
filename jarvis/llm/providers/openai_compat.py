"""Shared implementation for OpenAI Chat-Completions-compatible providers.

openai, groq, and openrouter all speak this protocol (verified against each
provider's official documentation). Differences live in small class
attributes plus provider-specific extras. Serialization is pass-through
because the canonical message/tool formats ARE OpenAI Chat Completions
formats; parsing canonicalizes the native response into jarvis.llm.base.
"""
import logging

from jarvis.llm.base import LLMResponse, ProviderError, ToolCall, Usage
from jarvis.llm.capabilities import ProviderCapabilities
from jarvis.observability import log_event

logger = logging.getLogger('jarvis.llm.request')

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

OUTPUT_CAP = 500          # fallback when config gives no budget (§1.4)
TEMPERATURE = 0.35        # existing behavior, preserved
# Reasoning-text fields seen across OpenAI-compatible endpoints. First
# non-empty wins; add a vendor here when it invents another name.
REASONING_FIELDS = ('reasoning_content', 'reasoning', 'thinking')


class OpenAICompatProvider:
    """Base adapter for one OpenAI-compatible endpoint."""

    PROVIDER_ID = None              # set by subclasses
    CAP_PARAM = 'max_tokens'        # output-cap parameter name (§1.4)
    DEFAULT_ENDPOINT = None         # None → SDK's own default endpoint

    def __init__(self, api_key, model, base_url=None, timeout=60.0, max_retries=1,
                 client=None, output_cap=None, extra_body=None):
        self.api_key = api_key or ''
        self.model = model
        self.base_url = (base_url or '').strip() or self.DEFAULT_ENDPOINT
        self.output_cap = output_cap or OUTPUT_CAP
        self.extra_body = dict(extra_body or {})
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

    def serialize_tool_choice(self, tool_choice):
        """Canonical auto/required/forced choice -> OpenAI wire format."""
        if isinstance(tool_choice, dict):
            name = tool_choice.get('name') or tool_choice.get('tool')
            if name:
                return {'type': 'function', 'function': {'name': str(name)}}
            return 'auto'
        mode = str(tool_choice or 'auto').lower()
        if mode in ('required', 'any'):
            return 'required'
        if mode == 'none':
            return 'none'
        return 'auto'

    @staticmethod
    def _reasoning_value(obj):
        """First non-empty reasoning field on a delta/message, else None."""
        for field in REASONING_FIELDS:
            value = getattr(obj, field, None)
            if value:
                return value
        return None

    # -- completion -------------------------------------------------------

    def complete(self, messages, tools, tool_choice='auto'):
        kwargs = {
            'model': self.model,
            'messages': self.serialize_messages(messages),
            'temperature': TEMPERATURE,
        }
        kwargs[self.CAP_PARAM] = self.output_cap
        if self.extra_body:
            # The SDK forwards extra_body verbatim into the JSON body; vendor
            # keys placed at the top level would be rejected as kwargs.
            kwargs['extra_body'] = dict(self.extra_body)
        if tools:
            kwargs['tools'] = self.serialize_tools(tools)
            kwargs['tool_choice'] = self.serialize_tool_choice(tool_choice)
        # Exact body sent to the endpoint (the API key lives on the client, so
        # it is never part of this payload).
        log_event(
            logger, 'llm.request', provider=self.PROVIDER_ID, model=self.model,
            stream=False, payload=kwargs,
        )
        try:
            raw = self._client.chat.completions.create(**kwargs)
        except Exception as exc:
            self.classify_exception(exc)
        return self.parse_response(raw)

    def stream_complete(self, messages, tools, on_delta=None, cancel_event=None,
                        tool_choice='auto', on_reasoning=None):
        """Stream content deltas while preserving complete()'s semantics.

        Tool-call deltas accumulate by index; the returned LLMResponse is
        canonical like complete()'s, with usage=None (never invented). When
        cancel_event fires mid-stream the partial response keeps the text
        that arrived but carries NO tool calls: their JSON may be partial
        and executing it would be wrong.
        """
        kwargs = {
            'model': self.model,
            'messages': self.serialize_messages(messages),
            'temperature': TEMPERATURE,
            'stream': True,
        }
        kwargs[self.CAP_PARAM] = self.output_cap
        if self.extra_body:
            # The SDK forwards extra_body verbatim into the JSON body; vendor
            # keys placed at the top level would be rejected as kwargs.
            kwargs['extra_body'] = dict(self.extra_body)
        if tools:
            kwargs['tools'] = self.serialize_tools(tools)
            kwargs['tool_choice'] = self.serialize_tool_choice(tool_choice)

        text_parts = []
        reasoning_parts = []
        calls = {}
        raw_finish = None
        chunk_model = None
        log_event(
            logger, 'llm.request', provider=self.PROVIDER_ID, model=self.model,
            stream=True, payload=kwargs,
        )
        try:
            stream = self._client.chat.completions.create(**kwargs)
            for chunk in stream:
                if cancel_event is not None and cancel_event.is_set():
                    break
                self._raise_if_in_body_error(chunk)
                choices = getattr(chunk, 'choices', None) or ()
                if not choices:
                    continue
                choice = choices[0]
                delta = getattr(choice, 'delta', None)
                if delta is not None:
                    thought = self._reasoning_value(delta)
                    if thought:
                        reasoning_parts.append(thought)
                        if on_reasoning is not None:
                            on_reasoning(thought)
                    piece = getattr(delta, 'content', None)
                    if piece:
                        text_parts.append(piece)
                        if on_delta is not None:
                            on_delta(piece)
                    for tc in getattr(delta, 'tool_calls', None) or ():
                        idx = getattr(tc, 'index', None)
                        if idx is None:
                            idx = len(calls)
                        slot = calls.setdefault(idx, {'id': '', 'name': '', 'arguments': ''})
                        if getattr(tc, 'id', None):
                            slot['id'] = tc.id
                        fn = getattr(tc, 'function', None)
                        if fn is not None:
                            if getattr(fn, 'name', None):
                                slot['name'] += fn.name
                            if getattr(fn, 'arguments', None):
                                slot['arguments'] += fn.arguments
                raw_finish = getattr(choice, 'finish_reason', None) or raw_finish
                chunk_model = getattr(chunk, 'model', None) or chunk_model
        except Exception as exc:
            self.classify_exception(exc)

        model = chunk_model or self.model
        text = ''.join(text_parts)
        reasoning = ''.join(reasoning_parts) or None
        cancelled = cancel_event is not None and cancel_event.is_set()
        if cancelled:
            return LLMResponse(
                text=text, tool_calls=(), finish_reason='other',
                raw_finish_reason=raw_finish,
                status='ok' if text else 'empty',
                usage=None, provider=self.PROVIDER_ID, model=model,
                reasoning=reasoning,
            )

        tool_calls = tuple(
            ToolCall(id=slot['id'], name=slot['name'], arguments=slot['arguments'])
            for _, slot in sorted(calls.items())
        )
        finish = _FINISH_MAP.get(raw_finish, 'other')
        if finish != 'tool_calls' and tool_calls:
            finish = 'tool_calls'
        status = 'ok' if (text or tool_calls) else 'empty'
        return LLMResponse(
            text=text, tool_calls=tool_calls, finish_reason=finish,
            raw_finish_reason=raw_finish, status=status,
            usage=None, provider=self.PROVIDER_ID, model=model,
            reasoning=reasoning,
        )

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
        reasoning = self._reasoning_value(message)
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
            reasoning=reasoning,
        )

    def _parse_usage(self, raw):
        usage = getattr(raw, 'usage', None)
        if usage is None:
            return None
        details = getattr(usage, 'completion_tokens_details', None)
        return Usage(
            input_tokens=getattr(usage, 'prompt_tokens', None),
            output_tokens=getattr(usage, 'completion_tokens', None),
            total_tokens=getattr(usage, 'total_tokens', None),
            reasoning_tokens=getattr(details, 'reasoning_tokens', None) if details else None,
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
        if isinstance(exc, ProviderError):
            raise exc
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
