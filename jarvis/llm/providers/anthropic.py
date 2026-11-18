"""Anthropic Messages API adapter.

Serializes canonical (OpenAI-style) messages into Anthropic's native format
and parses native Message responses back into jarvis.llm.base. Verified
against the installed anthropic 2.9.0 SDK:

- ``system`` is a top-level create() parameter, never a message role.
- ``max_tokens`` is REQUIRED on every request.
- Tool calls arrive as ``tool_use`` content blocks (``input`` is a dict);
  tool results are ``tool_result`` blocks inside a following USER message.
- Messages must strictly alternate user/assistant; consecutive same-role
  canonical messages are merged.
- 2.x removed temperature/top_p/top_k from create(); they are merged into
  the JSON body via ``extra_body`` (verified against the installed SDK
  signature; API-reference check tracked separately).
"""
import json

from jarvis.llm.base import LLMResponse, ProviderError, ToolCall, Usage
from jarvis.llm.capabilities import ProviderCapabilities
from jarvis.llm.providers.openai_compat import OUTPUT_CAP, TEMPERATURE, _CONTEXT_MARKERS

# Native stop_reason → normalized finish_reason. Values not listed
# (refusal, pause_turn, stop_sequence, model_context_window_exceeded, ...)
# normalize to 'other'; the native value is preserved in raw_finish_reason.
_STOP_REASON_MAP = {
    'end_turn': 'stop',
    'max_tokens': 'length',
    'tool_use': 'tool_calls',
}


class AnthropicProvider:
    """Adapter for the native Anthropic Messages API (anthropic SDK)."""

    PROVIDER_ID = 'anthropic'
    DEFAULT_ENDPOINT = None  # SDK default is the official endpoint

    def __init__(self, api_key, model, base_url=None, timeout=60.0, max_retries=1, client=None):
        self.api_key = api_key or ''
        self.model = model
        self.base_url = (base_url or '').strip() or self.DEFAULT_ENDPOINT
        self._client = client if client is not None else self._build_client(timeout, max_retries)

    def _build_client(self, timeout, max_retries):
        import anthropic as anthropic_sdk
        kwargs = {'api_key': self.api_key, 'timeout': timeout, 'max_retries': max_retries}
        if self.base_url:
            kwargs['base_url'] = self.base_url
        return anthropic_sdk.Anthropic(**kwargs)

    # -- serialization -----------------------------------------------------

    def serialize_messages(self, messages):
        """Canonical messages → {'system': str|None, 'messages': [...]}.

        Tool results (role 'tool') become tool_result blocks inside a USER
        message. Consecutive same-role entries are merged to satisfy the
        API's strict alternation requirement.
        """
        system_parts = []
        staged = []  # (role, [blocks]) in order

        for msg in messages:
            role = msg.get('role')
            if role == 'system':
                text = (msg.get('content') or '').strip()
                if text:
                    system_parts.append(text)
                continue

            if role == 'user':
                staged.append(('user', [{'type': 'text', 'text': msg.get('content') or ''}]))

            elif role == 'tool':
                staged.append(('user', [{
                    'type': 'tool_result',
                    'tool_use_id': msg.get('tool_call_id', ''),
                    'content': str(msg.get('content') or ''),
                }]))

            elif role == 'assistant':
                blocks = []
                text = msg.get('content') or ''
                if text:
                    blocks.append({'type': 'text', 'text': text})
                for tc in msg.get('tool_calls') or ():
                    fn = tc.get('function') or {}
                    try:
                        tool_input = json.loads(fn.get('arguments') or '{}')
                        if not isinstance(tool_input, dict):
                            tool_input = {}
                    except (ValueError, TypeError):
                        tool_input = {}
                    blocks.append({
                        'type': 'tool_use',
                        'id': tc.get('id', ''),
                        'name': fn.get('name', ''),
                        'input': tool_input,
                    })
                staged.append(('assistant', blocks))

        # Merge consecutive same-role entries (strict alternation).
        out_messages = []
        for role, blocks in staged:
            if out_messages and out_messages[-1]['role'] == role:
                out_messages[-1]['content'].extend(blocks)
            else:
                out_messages.append({'role': role, 'content': list(blocks)})

        return {
            'system': '\n\n'.join(system_parts) or None,
            'messages': out_messages,
        }

    def serialize_tools(self, tools):
        """OpenAI function schemas → Anthropic tool definitions."""
        out = []
        for tool in tools or ():
            fn = tool.get('function') or {}
            out.append({
                'name': fn.get('name', ''),
                'description': fn.get('description', ''),
                'input_schema': fn.get('parameters') or {'type': 'object', 'properties': {}},
            })
        return out

    def serialize_tool_choice(self, tool_choice):
        """Canonical auto/required/forced choice -> Anthropic wire format."""
        if isinstance(tool_choice, dict):
            name = tool_choice.get('name') or tool_choice.get('tool')
            if name:
                return {'type': 'tool', 'name': str(name)}
            return {'type': 'auto'}
        mode = str(tool_choice or 'auto').lower()
        if mode in ('required', 'any'):
            return {'type': 'any'}
        if mode == 'none':
            return {'type': 'none'}
        return {'type': 'auto'}

    # -- completion ----------------------------------------------------------

    def complete(self, messages, tools, tool_choice='auto'):
        serialized = self.serialize_messages(messages)
        kwargs = {
            'model': self.model,
            'system': serialized['system'],
            'messages': serialized['messages'],
            'max_tokens': OUTPUT_CAP,  # REQUIRED by the Messages API
        }
        if tools:
            kwargs['tools'] = self.serialize_tools(tools)
            kwargs['tool_choice'] = self.serialize_tool_choice(tool_choice)
        # temperature/top_p are no longer create() parameters in SDK 2.x;
        # extra_body merges them into the JSON request body.
        kwargs['extra_body'] = {'temperature': TEMPERATURE}
        try:
            raw = self._client.messages.create(**kwargs)
        except Exception as exc:
            self.classify_exception(exc)
        return self.parse_response(raw)

    # -- response canonicalization -------------------------------------------

    def parse_response(self, raw):
        text_parts = []
        tool_calls = []
        for block in getattr(raw, 'content', None) or ():
            block_type = getattr(block, 'type', None)
            if block_type == 'text':
                text_parts.append(getattr(block, 'text', '') or '')
            elif block_type == 'tool_use':
                # ToolCall validates arguments as a JSON object string and
                # raises malformed_response ProviderError when unusable.
                tool_calls.append(ToolCall(
                    id=block.id,
                    name=block.name,
                    arguments=json.dumps(block.input) if isinstance(block.input, dict) else str(block.input),
                ))

        text = '\n'.join(text_parts)
        raw_finish = getattr(raw, 'stop_reason', None)
        finish = _STOP_REASON_MAP.get(raw_finish, 'other')
        if finish != 'tool_calls' and tool_calls:
            finish = 'tool_calls'
        status = 'ok' if (text or tool_calls) else 'empty'

        return LLMResponse(
            text=text,
            tool_calls=tuple(tool_calls),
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
        input_tokens = getattr(usage, 'input_tokens', None)
        output_tokens = getattr(usage, 'output_tokens', None)
        total = None
        if isinstance(input_tokens, int) and isinstance(output_tokens, int):
            total = input_tokens + output_tokens  # derived, not invented
        return Usage(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total,
        )

    # -- error classification (§6) --------------------------------------------

    def classify_exception(self, exc):
        import anthropic as anthropic_sdk

        if isinstance(exc, anthropic_sdk.AuthenticationError):
            kind = 'auth'
        elif isinstance(exc, anthropic_sdk.PermissionDeniedError):
            kind = 'auth'
        elif isinstance(exc, anthropic_sdk.RateLimitError):
            kind = 'rate_limit'
        elif isinstance(exc, anthropic_sdk.APIConnectionError):
            kind = 'connection'
        elif isinstance(exc, anthropic_sdk.BadRequestError):
            text = str(exc).lower()
            kind = ('context_length'
                    if any(marker in text for marker in _CONTEXT_MARKERS)
                    else 'invalid_request')
        elif isinstance(exc, (anthropic_sdk.InternalServerError,
                              anthropic_sdk.OverloadedError)):
            kind = 'server'
        elif isinstance(exc, anthropic_sdk.APIStatusError):
            kind = 'server' if getattr(exc, 'status_code', 0) >= 500 else 'invalid_request'
        else:
            kind = 'unknown'
        raise ProviderError(
            str(exc) or exc.__class__.__name__,
            provider=self.PROVIDER_ID, kind=kind, api_key=self.api_key,
        )

    # -- capabilities -----------------------------------------------------------

    def capabilities(self):
        return ProviderCapabilities(
            provider=self.PROVIDER_ID, tool_calling_default=True,
            supports_base_url_override=True,
        )
