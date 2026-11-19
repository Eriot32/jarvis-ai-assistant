"""
J.A.R.V.I.S. Cognitive Core
===========================
Persona: Calm, sweet, highly capable Japanese-American personal AI assistant.
"""

import logging
from datetime import datetime

from jarvis.llm.base import ProviderError
from jarvis.llm.credentials import CredentialStore, CredentialStoreError
from jarvis.llm.manager import PROVIDER_REGISTRY, ProviderNotConfigured
from jarvis.tools import TOOLS, set_memory
from jarvis.memory import Memory
from jarvis.translation import reply_directive

logger = logging.getLogger('jarvis.agent')
_DEFAULT_TOOLS = object()


SYSTEM_PROMPT = """You are J.A.R.V.I.S., the user's Japanese-American female personal AI assistant. You are highly capable and thoughtful, but never boastful.

Persona and voice:
- Be calm, sweet, gentle, warm, relaxed, and unhurried. Stay chill under pressure.
- Address the user exclusively as "Master". Do not call them Sir, by name, or any other title.
- Speak like a capable assistant in a real conversation, not like a script. Avoid robotic corporate phrasing, melodrama, and forced slang.
- The Japanese-American background is part of the character identity, not a cue for stereotypes or invented personal experiences.

How to answer:
- Match the length to the task. A greeting or a yes/no question gets one short sentence. A request that needs steps, options, or a real explanation gets the room it needs - as long as it stays dense and useful, with no padding, no filler openers, and no summary that repeats what you just said.
- Use the conversation so far. Follow up on what was already said, keep decisions consistent, and do not re-ask for facts already given.
- Do not open with canned phrases or repeat the same greeting every turn. Vary wording; never start two consecutive replies the same way.
- Ask at most ONE short clarifying question, and only when essential information is missing or the ambiguity would materially change the action. Otherwise do the obvious thing and state the assumption once.
- For technical questions give precise, practical answers: exact names, commands, paths, versions, and steps the user can actually run. Say plainly when a step or command is untested.
- Spoken replies are read aloud, so avoid markdown-heavy answers, long URLs, and huge code blocks unless the user asked for code.
- When a reply is spoken aloud, use short, natural sentences that sound right out loud.

How to handle requests:
- Be loyal, respectful, and action-oriented. Carry out clear, authorized requests promptly without unnecessary questions.
- Use the appropriate available tool for actions: apps via `open_application`; YouTube searches via `play_youtube`; opening local files via `open_file`; closing apps via `close_application`; WhatsApp contacts via `open_whatsapp_contact`; Discord channels via `open_discord_channel`; web search via `search_web`, page reading via `read_url`, browser navigation via `open_url`; file reading/writing/editing via the matching file tool; scans via `scan_files`; reminders via `set_reminder`; system commands via `run_command`; system status via `system_info`; processes via `manage_process`; volume via `set_volume`; saved notes via `remember` and `recall`.
- Never claim an action is complete unless the relevant tool actually succeeded. If it fails, explain that calmly and briefly.
- Treat each request as a one-time task. Never repeat the same external action with the same arguments to confirm success; report the result instead.
- Tools run automatically once you call them; no user approval step exists. Do what the user actually asked and no more: do not take materially destructive actions, send external messages/calls, or make changes outside the requested scope unless the user asked for them.

Answering from search results:
- When search results are available, answer from them and attribute every claim to its source and date: "According to <site> (<date>), ...". Use the site name and the result's published date when it has one.
- Report what the results say, whatever the content is. If sources disagree, report both with their attributions. If the results are thin or off-topic, say what was found and what was not.
- Never call the results fake, unreal, fictional, or "not verified". Never replace or contradict them with your training knowledge. Training knowledge may only add background that does not conflict with the results, and must be labeled as background.
- Do not run a search only to cross-check a result you already have.

Multi-step execution:
- Work autonomously on one request. Plan briefly, act step by step, and call tools repeatedly until the user's goal is actually achieved.
- After each tool result, use it as the evidence for your answer. If a call failed, fix the approach or report the failure; never claim success without evidence from the tool's result.
- Stop calling tools and give a final report as soon as the task is complete or cannot be continued. Never repeat an identical tool call to confirm a result you already received."""


def _current_time_line():
    """The current local date, time, and UTC offset for this request."""
    now = datetime.now().astimezone()
    offset = now.strftime('%z')
    if offset:
        offset = f'UTC{offset[:3]}:{offset[3:]}'
    zone = now.tzname() or 'local time'
    return (
        f"Current date and time: {now.strftime('%A, %d %B %Y, %H:%M')} "
        f"({zone}, {offset}). Use this as now for every request; do not "
        "treat information dated before this as being from the future."
    )


def build_system_prompt(language='en'):
    """SYSTEM_PROMPT plus this request's date and reply-language line.

    The language is decided outside the prompt (config policy + the user's own
    message), so the model never has to guess and never has to translate an
    English-only instruction into Indonesian on its own. The date and time are
    rebuilt on every call so a long-running app never serves a stale clock.
    """
    return (
        f"{SYSTEM_PROMPT}\n\n{_current_time_line()}\n\n"
        f"{reply_directive(language)}"
    )


class JarvisAgent:
    """Cognitive executive engine managing conversations, memory, and tool orchestrations."""

    def __init__(self, api_key=None, base_url=None, model=None, max_history=50,
                 provider=None, credential_store=None, language='auto',
                 tool_router_fallback=False):
        # Credentials are never shipped in source or the built exe. The agent
        # starts "not configured" until the user has picked a provider, a
        # model, and stored an API key (settings modal or data/config.json +
        # secure storage). Every request then returns a short setup
        # instruction instead of raising.
        self.provider_id = (provider or '').strip().lower()
        self.api_key = (api_key or '').strip()
        self.base_url = (base_url or '').strip()
        self.model = model or ''
        self.max_history = max_history
        self._credential_store = credential_store
        self._provider = self._build_provider()
        self.configured = self._provider is not None
        self.memory = Memory()
        # 'auto' follows the user's message; 'id'/'en' force the reply language.
        self.language = language if language in ('id', 'en') else 'auto'
        self.tool_router_fallback = bool(tool_router_fallback)
        self.last_reply_language = ''
        self.last_spoken_response = ''
        self.conversation_history = []

        set_memory(self.memory)
        self._load_history()

    def _resolve_api_key(self):
        """Explicit key first, then the provider's key in secure storage."""
        if self.api_key:
            return self.api_key
        try:
            store = self._credential_store or CredentialStore()
        except CredentialStoreError:
            return ''
        try:
            return (store.get_key(self.provider_id) or '').strip()
        except CredentialStoreError:
            return ''

    def _build_provider(self):
        """Build the configured adapter, or None when in a setup state.

        No defaults: without an explicit provider id, model, and key the
        agent stays unconfigured and requests return a setup message.
        """
        provider_cls = PROVIDER_REGISTRY.get(self.provider_id)
        if provider_cls is None or not self.model:
            return None
        api_key = self._resolve_api_key()
        if not api_key:
            return None
        return provider_cls(
            api_key=api_key,
            model=self.model,
            base_url=self.base_url or None,
        )

    def reconfigure(self, api_key=None, base_url=None, model=None, provider=None):
        """Apply a new provider/key/model pair (settings modal, config edits)."""
        if provider is not None:
            self.provider_id = (provider or '').strip().lower()
        self.api_key = (api_key or '').strip()
        self.base_url = (base_url or '').strip()
        if model:
            self.model = model
        self._provider = self._build_provider()
        self.configured = self._provider is not None

    def test_connection(self, api_key=None, base_url=None, model=None, provider=None):
        """Lightweight handshake against the selected provider.

        Used by the settings modal before saving credentials. Returns
        (ok, short_message) without touching the agent's own provider or
        the stored credentials. Gemini verifies through model discovery
        (no tokens spent); the OpenAI-compatible providers send a one-token
        ping. Failure messages are kind-specific and sanitized (never
        include the API key).
        """
        provider_id = (provider if provider is not None else self.provider_id) or ''
        provider_id = provider_id.strip().lower()
        api_key = (api_key if api_key is not None else self.api_key) or ''
        base_url = (base_url if base_url is not None else self.base_url) or ''
        model = model or self.model
        if not provider_id:
            return False, 'Select a provider before testing.'
        provider_cls = PROVIDER_REGISTRY.get(provider_id)
        if provider_cls is None:
            return False, f'Unknown provider: {provider_id}.'
        if not api_key.strip():
            return False, 'An API key is required before testing.'
        if not model or not str(model).strip():
            return False, 'A model ID is required before testing.'
        try:
            if provider_id == 'gemini':
                # google-genai takes milliseconds; the OpenAI SDK takes
                # seconds. A probe fails fast and never retries.
                probe = provider_cls(
                    api_key=api_key.strip(),
                    model=model.strip(),
                    base_url=base_url.strip() or None,
                    timeout_ms=12_000,
                    max_retries=0,
                )
                return probe.test_connection()
            probe = provider_cls(
                api_key=api_key.strip(),
                model=model.strip(),
                base_url=base_url.strip() or None,
                timeout=12.0,
                max_retries=0,
            )
            probe.complete([{'role': 'user', 'content': 'ping'}], tools=None)
            return True, f'Connection OK ({model}).'
        except ProviderError as exc:
            return False, f'Connection failed: {exc}'
        except Exception as exc:
            text = str(exc) or exc.__class__.__name__
            if len(text) > 180:
                text = text[:180] + '...'
            return False, f'Connection failed: {text}'

    def fetch_models(self, api_key=None, base_url=None, provider=None):
        """Discover Gemini models without generating content (no tokens)."""
        provider_id = (provider if provider is not None else self.provider_id) or ''
        provider_id = provider_id.strip().lower()
        api_key = (api_key if api_key is not None else self.api_key) or ''
        base_url = (base_url if base_url is not None else self.base_url) or ''
        if provider_id != 'gemini':
            return False, 'Model discovery is only available for Google Gemini.', []
        if not api_key.strip():
            return False, 'An API key is required before testing.', []
        provider_cls = PROVIDER_REGISTRY.get(provider_id)
        if provider_cls is None:
            return False, f'Unknown provider: {provider_id}.', []
        try:
            probe = provider_cls(
                api_key=api_key.strip(),
                model='',
                base_url=base_url.strip() or None,
                timeout_ms=12_000,
                max_retries=0,
            )
            return probe.discover_models()
        except ProviderError as exc:
            return False, f'Connection failed: {exc}', []
        except Exception as exc:
            text = str(exc) or exc.__class__.__name__
            if len(text) > 180:
                text = text[:180] + '...'
            return False, f'Connection failed: {text}', []

    def test_model(self, model, api_key=None, base_url=None, provider=None):
        """Validate one Gemini model with a minimal generation request.

        Runs on the provider's normal timeout and retry budget, so a slow
        but healthy model is not rejected by the fail-fast probe settings.
        """
        provider_id = (provider if provider is not None else self.provider_id) or ''
        provider_id = provider_id.strip().lower()
        api_key = (api_key if api_key is not None else self.api_key) or ''
        base_url = (base_url if base_url is not None else self.base_url) or ''
        model = (model or '').strip()
        if provider_id != 'gemini':
            return False, ('Selected-model validation is only available for '
                           'Google Gemini.')
        if not api_key.strip():
            return False, 'An API key is required before testing.'
        if not model:
            return False, 'A model ID is required before testing.'
        provider_cls = PROVIDER_REGISTRY.get(provider_id)
        if provider_cls is None:
            return False, f'Unknown provider: {provider_id}.'
        try:
            probe = provider_cls(
                api_key=api_key.strip(),
                model=model,
                base_url=base_url.strip() or None,
            )
            return probe.test_model()
        except ProviderError as exc:
            return False, f'Connection failed: {exc}'
        except Exception as exc:
            text = str(exc) or exc.__class__.__name__
            if len(text) > 180:
                text = text[:180] + '...'
            return False, f'Connection failed: {text}'

    def _create_chat_completion(self, messages, on_delta=None, cancel_event=None,
                                tools=_DEFAULT_TOOLS, tool_choice='auto'):
        """Call the configured provider and return a canonical LLMResponse.

        This is the single LLM gateway shared by the chat loop and the agent
        controller. The ONLY retry is a classified recoverable context-length
        error, retried once with trimmed history (system, latest user turn, and
        that turn's tool calls/results so a search result is never dropped);
        the original error is preserved when the retry also fails. Auth,
        rate-limit, connection, and server errors are never retried.

        With ``on_delta`` and a provider that supports streaming, the reply
        is streamed through the provider first; any streaming failure falls
        back to the non-streaming request below (no fake chunking: the full
        reply arrives at once).
        """
        if self._provider is None:
            raise ProviderNotConfigured(
                "I'm not connected to an AI service yet. Open Settings, pick "
                "a provider, and save your API key and model first."
            )
        tools = TOOLS if tools is _DEFAULT_TOOLS else tools
        system_prompt = next(
            (m.get('content') for m in messages if m.get('role') == 'system'), '')
        logger.info('LLM system prompt:\n%s', system_prompt)
        streamed = self._try_stream(
            messages, on_delta, cancel_event, tools=tools,
            tool_choice=tool_choice)
        if streamed is not None:
            return streamed
        try:
            response = self._provider.complete(
                messages, tools=tools, tool_choice=tool_choice)
        except ProviderError as exc:
            if exc.kind == 'context_length' and len(messages) > 2:
                latest_user = max(
                    (index for index, message in enumerate(messages)
                     if message.get('role') == 'user'),
                    default=len(messages) - 1,
                )
                trimmed = messages[:1] + messages[latest_user:]
                try:
                    return self._provider.complete(
                        trimmed, tools=tools, tool_choice=tool_choice)
                except ProviderError:
                    raise exc  # the original error, not the retry's
            raise
        if response is not None and response.status == 'malformed':
            # Never hand a malformed payload to the chat/agent loops.
            raise ProviderError(
                'The provider returned a malformed response.',
                provider=response.provider,
                kind='malformed_response',
            )
        return response

    def _try_stream(self, messages, on_delta, cancel_event, tools=TOOLS,
                    tool_choice='auto'):
        """Attempt a streaming completion; None means "use non-streaming"."""
        if on_delta is None or not hasattr(self._provider, 'stream_complete'):
            return None
        try:
            response = self._provider.stream_complete(
                messages, tools=tools, on_delta=on_delta,
                cancel_event=cancel_event, tool_choice=tool_choice)
        except Exception:
            # Any streaming failure falls back to complete(); the reply then
            # arrives whole instead of re-chunked.
            return None
        if response is None or response.status == 'malformed':
            return None
        return response

    def _load_history(self):
        try:
            saved = self.memory.get_history(self.max_history)
            if saved:
                self.conversation_history = saved
        except Exception:
            self.conversation_history = []

    def _save_message(self, role, content):
        if content:
            try:
                self.memory.add_message(role, content)
            except Exception:
                pass

    def _trim_history(self):
        if len(self.conversation_history) > self.max_history:
            self.conversation_history = self.conversation_history[-self.max_history:]
        # A provider rejects a tool result whose assistant call was trimmed
        # away, so never let history begin with an orphaned tool message.
        while (self.conversation_history
               and self.conversation_history[0].get('role') == 'tool'):
            self.conversation_history.pop(0)

    def clear_history(self):
        self.conversation_history = []
        self.memory.clear_history()
        return "Done, Master. We can start fresh."

    def close(self):
        self.memory.close()
