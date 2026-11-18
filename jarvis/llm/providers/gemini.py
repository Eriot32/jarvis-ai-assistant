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
"""

import json

from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types
import httpx2

from jarvis.llm.base import LLMResponse, ProviderError, ToolCall, Usage
from jarvis.llm.providers.openai_compat import _CONTEXT_MARKERS, OUTPUT_CAP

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

    def __init__(self, api_key, model, base_url=None, timeout=60,
                 max_retries=1, client=None):
        self.api_key = (api_key or "").strip()
        self.model = model
        self.base_url = (base_url or "").strip() or None
        self.timeout = timeout
        self.max_retries = max_retries
        self._client = client

    @property
    def client(self):
        if self._client is None:
            options = genai_types.HttpOptions(timeout=self.timeout)
            if self.base_url:
                options.base_url = self.base_url
            self._client = genai.Client(api_key=self.api_key, http_options=options)
        return self._client

    def capabilities(self):
        from jarvis.llm.capabilities import ProviderCapabilities
        return ProviderCapabilities(provider=self.provider, tool_calling_default=True)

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
            max_output_tokens=OUTPUT_CAP,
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

        text_parts = [p.text for p in parts if getattr(p, "text", None)]
        text = "\n".join(text_parts)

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
