"""Google Gemini provider adapter (google-genai SDK, MLDev API).

Translates J.A.R.V.I.S.' canonical OpenAI-style messages into Gemini
``Content``/``Part`` structures and normalizes Gemini responses back into
the shared :mod:`jarvis.llm.base` contract.

Notes:
- System prompts travel via ``GenerateContentConfig.system_instruction``,
  never as a message role (Gemini has no system role).
- Function responses use the REST-documented ``user`` role; the SDK README
  shows ``role='tool'`` in one example.  The role lives in a single constant
  so a doc-confirmed correction is a one-line change.
- Gemini does not require client-generated call IDs; when the model omits
  them the parser synthesizes stable per-turn IDs (``call_0``, ``call_1``...)
  so tool results can still be matched.
- ``HttpOptions.timeout`` is in MILLISECONDS, so every timeout in this module
  carries an ``_ms`` suffix.  ``HttpRetryOptions.attempts`` counts the
  original request, so ``max_retries`` becomes ``attempts = max_retries + 1``.
"""

import json

from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types
import httpx2

from jarvis.llm.base import LLMResponse, ProviderError, ToolCall, Usage
from jarvis.llm.providers.openai_compat import _CONTEXT_MARKERS, OUTPUT_CAP

# google-genai's HttpOptions.timeout is milliseconds (SDK field description).
DEFAULT_TIMEOUT_MS = 60_000
DEFAULT_MAX_RETRIES = 1

# SDK retry defaults: exponential backoff with jitter, transient codes only.
_RETRY_INITIAL_DELAY_S = 1.0
_RETRY_MAX_DELAY_S = 8.0
_RETRY_EXP_BASE = 2.0
_RETRY_HTTP_STATUS_CODES = [408, 429, 500, 502, 503, 504]

# Models that advertise generateContent but return non-text payloads.
_NON_TEXT_MODEL_MARKERS = ("embedding", "-image", "-tts", "-audio",
                           "imagen", "veo")

# Sanitized connection-test messages keyed by ProviderError.kind.
_CONNECTION_MESSAGES = {
    "auth": "Authentication failed: check the Gemini API key.",
    "rate_limit": "Gemini is rate limiting this key. Try again shortly.",
    "connection": "Network error: could not reach the Gemini API.",
    "server": "Gemini returned a server error. Try again later.",
    "invalid_request": ("Gemini rejected the request. Check the model ID "
                        "and base URL."),
}

# REST API documents only 'user' and 'model' roles; function responses ride
# in a user-role content part.  (SDK README shows role='tool'; pending
# official-doc verification -- flip this constant if confirmed.)
GEMINI_TOOL_RESPONSE_ROLE = "user"

_MODEL_ROLE = "model"
_USER_ROLE = "user"

_CONNECTION_ERROR_NAMES = (
    "ConnectError", "ConnectTimeout", "ReadError", "ReadTimeout",
    "WriteError", "RemoteProtocolError",
)


def _connection_errors():
    return tuple(e for e in (getattr(httpx2, n, None)
                             for n in _CONNECTION_ERROR_NAMES) if e)


class GeminiProvider:
    """Gemini adapter implementing the shared provider contract."""

    provider = "gemini"
    DEFAULT_ENDPOINT = "https://generativelanguage.googleapis.com"

    def __init__(self, api_key, model, base_url=None,
                 timeout_ms=DEFAULT_TIMEOUT_MS,
                 max_retries=DEFAULT_MAX_RETRIES, client=None,
                 output_cap=None, extra_body=None):
        self.api_key = (api_key or "").strip()
        self.model = model
        self.base_url = (base_url or "").strip() or None
        self.timeout_ms = int(timeout_ms)
        self.max_retries = max(0, int(max_retries))
        self.output_cap = output_cap or OUTPUT_CAP
        self.extra_body = dict(extra_body or {})
        self._client = client

    @property
    def client(self):
        if self._client is None:
            # attempts counts the original request: 0 retries means 1 attempt.
            retry_options = genai_types.HttpRetryOptions(
                attempts=self.max_retries + 1,
                initial_delay=_RETRY_INITIAL_DELAY_S,
                max_delay=_RETRY_MAX_DELAY_S,
                exp_base=_RETRY_EXP_BASE,
                http_status_codes=list(_RETRY_HTTP_STATUS_CODES),
            )
            options = genai_types.HttpOptions(
                timeout=self.timeout_ms,
                retry_options=retry_options,
            )
            if self.base_url:
                options.base_url = self.base_url
            self._client = genai.Client(api_key=self.api_key, http_options=options)
        return self._client

    def capabilities(self):
        from jarvis.llm.capabilities import ProviderCapabilities
        return ProviderCapabilities(provider=self.provider, tool_calling_default=True)

    def list_models(self):
        """Return text-generation models as ``[{'id': ..., 'name': ...}]``.

        Iterating the SDK Pager transparently fetches every page.  The ``id``
        is the bare model name (e.g. ``gemini-3-pro``) that
        ``generate_content`` expects; ``name`` is a readable display name.
        Models without ``generateContent`` and non-text generators are
        skipped, and a missing ``name`` is never fatal.
        """
        try:
            listed = self.client.models.list(config={'page_size': 100})
            models = []
            for model in listed:
                info = self._model_info(model)
                if info is not None:
                    models.append(info)
            return models
        except ProviderError:
            raise
        except Exception as exc:
            raise self.classify_exception(exc) from exc

    @staticmethod
    def _model_info(model):
        name = str(getattr(model, 'name', '') or '').strip()
        if not name:
            return None
        actions = getattr(model, 'supported_actions', None) or ()
        if 'generateContent' not in actions:
            return None
        # Public API uses 'models/x', Vertex uses '.../models/x'.
        if '/models/' in name:
            model_id = name.rsplit('/models/', 1)[-1]
        elif name.startswith('models/'):
            model_id = name[len('models/'):]
        else:
            model_id = name
        lowered = model_id.lower()
        if any(marker in lowered for marker in _NON_TEXT_MODEL_MARKERS):
            return None
        display = str(getattr(model, 'display_name', '') or '').strip()
        return {'id': model_id, 'name': display or model_id}

    def discover_models(self):
        """Verify connectivity and auth, returning ``(ok, message, models)``.

        Discovery is enough to prove the key works and spends no tokens.
        """
        try:
            models = self.list_models()
        except ProviderError as exc:
            return False, _CONNECTION_MESSAGES.get(
                exc.kind, 'Could not verify the Gemini connection.'), []
        if not models:
            return False, ('Connected, but no text-generation models are '
                           'available for this key.'), []
        return True, f'Connection OK ({len(models)} text models available).', models

    def test_connection(self):
        """Verify connectivity and auth via model discovery (no tokens).

        Returns ``(ok, message)`` with a sanitized message; the API key is
        never included.  This fails unless the API actually answered.
        """
        ok, message, _models = self.discover_models()
        return ok, message

    def test_model(self):
        """Prove the selected model can generate, not just appear in a list.

        Uses the documented generateContent request with the selected
        model. This call makes a real generation and consumes API quota;
        callers must not run it automatically.
        """
        try:
            raw = self.client.models.generate_content(
                model=self.model,
                contents=[genai_types.Content(
                    role=_USER_ROLE,
                    parts=[genai_types.Part(
                        text='Explain how AI works in a few words')])])
        except Exception as exc:
            error = self.classify_exception(exc)
            return False, _CONNECTION_MESSAGES.get(
                error.kind, 'Could not verify the selected model.')
        try:
            parsed = self.parse_response(raw)
        except ProviderError:
            return False, f'{self.model} returned no content.'
        if parsed.status != 'ok':
            return False, f'{self.model} returned no content.'
        return True, f'{self.model} can generate content.'

    # ------------------------------------------------------------------
    # Serialization: canonical messages -> Gemini contents
    # ------------------------------------------------------------------

    def serialize_messages(self, messages):
        """Return (system_instruction, [Content, ...]) from canonical messages."""
        system_parts = []
        contents = []

        def _append(role, new_part):
            if contents and contents[-1].role == role:
                contents[-1].parts.append(new_part)
            else:
                contents.append(genai_types.Content(
                    role=role, parts=[new_part]))

        for message in messages:
            role = message.get("role")
            text = message.get("content") or ""
            if role == "system":
                system_parts.append(text)
            elif role == "user":
                _append(_USER_ROLE, genai_types.Part(text=text))
            elif role == "assistant":
                if text:
                    _append(_MODEL_ROLE, genai_types.Part(text=text))
                for call in message.get("tool_calls") or []:
                    fn = call["function"]
                    try:
                        args = json.loads(fn.get("arguments") or "{}")
                    except (json.JSONDecodeError, TypeError):
                        args = {}
                    _append(_MODEL_ROLE, genai_types.Part(
                        function_call=genai_types.FunctionCall(
                            id=call.get("id"), name=fn.get("name"), args=args)))
            elif role == "tool":
                _append(GEMINI_TOOL_RESPONSE_ROLE, genai_types.Part(
                    function_response=genai_types.FunctionResponse(
                        id=message.get("tool_call_id"),
                        name=message.get("name"),
                        response={"result": text})))
        return ("\n\n".join(system_parts) if system_parts else None), contents

    def serialize_tools(self, tools):
        """OpenAI function schemas -> one Tool with function declarations."""
        if not tools:
            return None
        declarations = [
            genai_types.FunctionDeclaration(
                name=tool["function"]["name"],
                description=tool["function"].get("description", ""),
                parameters_json_schema=tool["function"].get("parameters"),
            )
            for tool in tools
        ]
        return [genai_types.Tool(function_declarations=declarations)]

    # ------------------------------------------------------------------
    # Request
    # ------------------------------------------------------------------

    def _build_config(self, system, tools, tool_choice='auto'):
        config = genai_types.GenerateContentConfig(
            temperature=0.35,
            max_output_tokens=self.output_cap,
            automatic_function_calling=genai_types.AutomaticFunctionCallingConfig(
                disable=True),
            automatic_continuation=False,
        )
        if system:
            config.system_instruction = system
        if tools:
            config.tools = self.serialize_tools(tools)
            mode = "AUTO"
            allowed = None
            if isinstance(tool_choice, dict):
                name = tool_choice.get('name') or tool_choice.get('tool')
                if name:
                    mode = "ANY"
                    allowed = [str(name)]
            else:
                choice = str(tool_choice or 'auto').lower()
                if choice in ('required', 'any'):
                    mode = "ANY"
                elif choice == 'none':
                    mode = "NONE"
            config.tool_config = genai_types.ToolConfig(
                function_calling_config=genai_types.FunctionCallingConfig(
                    mode=mode, allowed_function_names=allowed))
        return config

    def complete(self, messages, tools, tool_choice='auto'):
        system, contents = self.serialize_messages(messages)
        try:
            raw = self.client.models.generate_content(
                model=self.model,
                contents=contents,
                config=self._build_config(system, tools, tool_choice),
            )
        except Exception as exc:
            raise self.classify_exception(exc) from exc
        return self.parse_response(raw)

    def stream_complete(self, messages, tools, on_delta=None, cancel_event=None,
                        tool_choice='auto'):
        """Stream text deltas from Gemini while accumulating tool calls."""
        system, contents = self.serialize_messages(messages)
        text_parts = []
        tool_calls = []
        raw_finish = None
        try:
            stream = self.client.models.generate_content_stream(
                model=self.model,
                contents=contents,
                config=self._build_config(system, tools, tool_choice),
            )
            for chunk in stream:
                if cancel_event is not None and cancel_event.is_set():
                    break
                candidates = getattr(chunk, 'candidates', None) or []
                if not candidates:
                    continue
                cand = candidates[0]
                raw_finish = getattr(cand, 'finish_reason', None) or raw_finish
                content = getattr(cand, 'content', None)
                for part in list(getattr(content, 'parts', None) or []):
                    piece = getattr(part, 'text', None)
                    if piece:
                        text_parts.append(piece)
                        if on_delta is not None:
                            on_delta(piece)
                    call = getattr(part, 'function_call', None)
                    if call is not None:
                        try:
                            tool_calls.append(ToolCall(
                                id=getattr(call, 'id', None) or f'call_{len(tool_calls)}',
                                name=call.name,
                                arguments=json.dumps(getattr(call, 'args', None) or {}),
                            ))
                        except Exception:
                            pass
        except Exception as exc:
            raise self.classify_exception(exc) from exc

        text = ''.join(text_parts)
        cancelled = cancel_event is not None and cancel_event.is_set()
        if cancelled:
            return LLMResponse(
                text=text, tool_calls=(), finish_reason='other',
                raw_finish_reason=raw_finish,
                status='ok' if text else 'empty',
                usage=None, provider='gemini', model=self.model,
            )
        return LLMResponse(
            text=text,
            tool_calls=tuple(tool_calls),
            finish_reason='tool_calls' if tool_calls else ('stop' if text else 'other'),
            raw_finish_reason=raw_finish,
            status='ok' if (text or tool_calls) else 'empty',
            usage=None,
            provider='gemini',
            model=self.model,
        )

    # ------------------------------------------------------------------
    # Response parsing
    # ------------------------------------------------------------------

    def parse_response(self, raw):
        candidates = getattr(raw, "candidates", None) or []
        parts = []
        raw_finish = None
        if candidates:
            raw_finish = getattr(candidates[0], "finish_reason", None)
            response_content = getattr(candidates[0], "content", None)
            parts = list(getattr(response_content, "parts", None) or [])

        text_parts = [
            p.text for p in parts
            if getattr(p, "text", None) and not getattr(p, "thought", False)
        ]
        text = "\n".join(text_parts)
        thought_parts = [
            p.text for p in parts
            if getattr(p, "text", None) and getattr(p, "thought", False)
        ]
        reasoning = "\n".join(thought_parts) or None

        tool_calls = []
        for index, p in enumerate(parts):
            call = getattr(p, "function_call", None)
            if call is None:
                continue
            try:
                tool_calls.append(ToolCall(
                    id=getattr(call, "id", None) or f"call_{index}",
                    name=call.name,
                    arguments=json.dumps(getattr(call, "args", None) or {}),
                ))
            except ProviderError:
                raise
            except Exception as exc:
                raise ProviderError(
                    f"Gemini tool call could not be normalized: {exc}",
                    provider=self.provider, kind="malformed_response") from exc

        finish_name = getattr(raw_finish, "name", None) or str(raw_finish or "")
        if tool_calls:
            finish_reason = "tool_calls"
        elif finish_name == "STOP":
            finish_reason = "stop"
        elif finish_name == "MAX_TOKENS":
            finish_reason = "length"
        else:
            finish_reason = "other"

        status = "ok"
        if finish_name == "MALFORMED_FUNCTION_CALL":
            status = "malformed"
            finish_reason = "other"
        elif not tool_calls and not text:
            status = "empty"

        usage = self._parse_usage(raw)
        model = getattr(raw, "model_version", None) or self.model

        return LLMResponse(
            text=text,
            tool_calls=tuple(tool_calls),
            finish_reason=finish_reason,
            raw_finish_reason=finish_name or None,
            status=status,
            usage=usage,
            provider=self.provider,
            model=model,
            reasoning=reasoning,
        )

    @staticmethod
    def _parse_usage(raw):
        usage_meta = getattr(raw, "usage_metadata", None)
        if usage_meta is None:
            return None
        return Usage(
            input_tokens=getattr(usage_meta, "prompt_token_count", None),
            output_tokens=getattr(usage_meta, "candidates_token_count", None),
            total_tokens=getattr(usage_meta, "total_token_count", None),
            reasoning_tokens=getattr(usage_meta, "thoughts_token_count", None),
        )

    # ------------------------------------------------------------------
    # Error classification
    # ------------------------------------------------------------------

    def classify_exception(self, exc):
        if isinstance(exc, ProviderError):
            return exc
        if isinstance(exc, genai_errors.ClientError):
            code = getattr(exc, "code", None) or 0
            if code == 429:
                return self._error(exc, "rate_limit")
            if code in (401, 403):
                return self._error(exc, "auth")
            if code == 400:
                message = str(exc)
                if any(marker in message for marker in _CONTEXT_MARKERS):
                    return self._error(exc, "context_length")
                return self._error(exc, "invalid_request")
            return self._error(exc, "invalid_request")
        if isinstance(exc, genai_errors.ServerError):
            return self._error(exc, "server")
        if isinstance(exc, _connection_errors()):
            return self._error(exc, "connection")
        return self._error(exc, "unknown")

    def _error(self, exc, kind):
        message = str(exc) or exc.__class__.__name__
        if len(message) > 300:
            message = message[:300] + "..."
        return ProviderError(message, provider=self.provider, kind=kind,
                             api_key=self.api_key)
