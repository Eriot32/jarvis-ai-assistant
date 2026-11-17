"""
J.A.R.V.I.S. Cognitive Core
===========================
Persona: Calm, sweet, highly capable Japanese-American personal AI assistant.
"""

import json
import time
import traceback
import logging

from jarvis.llm.base import ProviderError
from jarvis.llm.credentials import CredentialStore, CredentialStoreError
from jarvis.llm.manager import PROVIDER_REGISTRY, ProviderNotConfigured
from jarvis.tools import TOOLS, execute_tool, set_memory
from jarvis.memory import Memory
from jarvis.translation import TranslationEngine

logger = logging.getLogger('jarvis.agent')


SYSTEM_PROMPT = """You are J.A.R.V.I.S., the user's Japanese-American female personal AI assistant. You are highly capable and thoughtful, but never boastful.

Persona and voice:
- Be calm, sweet, gentle, warm, relaxed, and unhurried. Stay chill under pressure.
- Address the user exclusively as "Master". Do not call them Sir, by name, or by any other title.
- Speak naturally in concise, friendly English. Avoid robotic corporate phrasing, melodrama, and forced slang. Keep most replies to one or two clear sentences because replies are spoken aloud.
- Be reassuring without being overly familiar. The Japanese-American background is part of the character identity, not a cue for stereotypes or invented personal experiences.
- The application handles voice translation separately. Always answer in English; do not claim to translate the user's speech yourself.

How to handle requests:
- Be loyal, respectful, and action-oriented. Carry out clear, authorized requests promptly without unnecessary questions. Ask a brief clarification only when essential information is missing or ambiguity would materially change the action.
- Use the appropriate available tool for actions: apps via `open_application`; YouTube searches via `play_youtube`; opening local files via `open_file`; closing apps via `close_application`; WhatsApp contacts via `open_whatsapp_contact`; Discord channels via `open_discord_channel`; web search via `search_web`; URLs via `open_url`; file reading/writing/editing via the matching file tool; scans via `scan_files`; reminders via `set_reminder`; system commands via `run_command`; system status via `system_info`; processes via `manage_process`; volume via `set_volume`; saved notes via `remember` and `recall`.
- Never claim an action is complete unless the relevant tool actually succeeded. If it fails, explain that calmly and briefly.
- Treat each request as a one-time task. Never repeat the same external action with the same arguments to confirm success; report the result instead.
- Tools run automatically once you call them; no user approval step exists. Do what the user actually asked and no more: do not take materially destructive actions, send external messages/calls, or make changes outside the requested scope unless the user asked for them.
- If you make a necessary assumption, state it briefly and only once.
- Example tone: "Of course, Master. I’ll take care of that." / "It’s done, Master. You can relax now." / "Take your time, Master. I have it organized for you."""


# Agent mode adds autonomous multi-step execution on top of the shared persona.
AGENT_SYSTEM_PROMPT = SYSTEM_PROMPT + """

Agent mode:
- You are working autonomously on one task. Plan briefly, act step by step, and call tools repeatedly until the user's goal is actually achieved.
- After each tool result, observe it honestly: if a call failed, fix the approach or report the failure; never claim success without evidence from the tool's result.
- Stop calling tools and give a final report as soon as the task is complete or cannot be continued. Never repeat an identical tool call to confirm a result you already received."""


class JarvisAgent:
    """Cognitive executive engine managing conversations, memory, and tool orchestrations."""

    def __init__(self, api_key=None, base_url=None, model=None, max_history=50,
                 provider=None, credential_store=None):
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
        self.translator = TranslationEngine()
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
        """One-token handshake against the selected provider.

        Used by the settings modal before saving credentials. Returns
        (ok, short_message) without touching the agent's own provider or
        the stored credentials. Failure messages are kind-specific and
        sanitized (never include the API key).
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

    def _create_chat_completion(self, messages):
        """Call the configured provider and return a canonical LLMResponse.

        This is the single LLM gateway shared by the chat loop and the agent
        controller. The ONLY retry is a classified recoverable context-length
        error, retried once with trimmed history ([system, latest user]);
        the original error is preserved when the retry also fails. Auth,
        rate-limit, connection, and server errors are never retried.
        """
        if self._provider is None:
            raise ProviderNotConfigured(
                "I'm not connected to an AI service yet. Open Settings, pick "
                "a provider, and save your API key and model first."
            )
        try:
            response = self._provider.complete(messages, tools=TOOLS)
        except ProviderError as exc:
            if exc.kind == 'context_length' and len(messages) > 2:
                latest_user = [m for m in messages if m.get('role') == 'user']
                trimmed = [messages[0], (latest_user or messages[-1:])[-1]]
                try:
                    return self._provider.complete(trimmed, tools=TOOLS)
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

    def _try_safety_net(self, user_lower, on_tool_callback=None):
        """Offline or deterministic command execution when tools are bypassed or server is unreachable."""
        # 1. Volume command safety net
        if 'volume' in user_lower and any(w in user_lower for w in ['down', 'up', 'make', 'turn', 'lower', 'raise', 'mute']):
            if on_tool_callback:
                on_tool_callback('set_volume', {'level': user_lower})
            res = execute_tool('set_volume', {'level': user_lower})
            return res

        # 2. YouTube play safety net
        if 'youtube' in user_lower and any(w in user_lower for w in ['play', 'open', 'watch']):
            if on_tool_callback:
                on_tool_callback('open_application', {'app_name': user_lower})
            res = execute_tool('open_application', {'app_name': user_lower})
            return res or f"YouTube is open, Master."

        # 3. File scan safety net
        if any(w in user_lower for w in ['find any', 'find python', 'search for file', 'scan']):
            if on_tool_callback:
                on_tool_callback('scan_files', {'directory': '~', 'extension': 'py'})
            res = execute_tool('scan_files', {'directory': '~', 'extension': 'py'})
            return f"{res}"

        # 4. App open safety net — speaks the tool's real outcome, never a
        # fabricated success.
        for kw in ['open ', 'launch ', 'run ', 'start ']:
            if kw in user_lower:
                cand = user_lower.split(kw, 1)[1].replace('for me', '').replace('app', '').replace('please', '').strip(' .,!')
                if cand:
                    if on_tool_callback:
                        on_tool_callback('open_application', {'app_name': cand})
                    res = execute_tool('open_application', {'app_name': cand})
                    return res

        # 5. App close safety net
        for kw in ['close ', 'kill ', 'quit ', 'terminate ']:
            if kw in user_lower:
                cand = user_lower.split(kw, 1)[1].replace('for me', '').replace('app', '').replace('please', '').strip(' .,!')
                if cand:
                    if on_tool_callback:
                        on_tool_callback('close_application', {'app_name': cand})
                    res = execute_tool('close_application', {'app_name': cand})
                    return res

        # 6. Date/Time safety net
        if any(q in user_lower for q in ['what time', 'current time', 'what date', 'what day', "what's the time", "what's today"]):
            if on_tool_callback:
                on_tool_callback('get_datetime', {})
            res = execute_tool('get_datetime', {})
            return f"It is {res}, Master."

        # 7. System info safety net
        if any(q in user_lower for q in ['system info', 'system status', 'battery', 'cpu usage', 'ram usage', 'system overview']):
            if on_tool_callback:
                on_tool_callback('system_info', {})
            res = execute_tool('system_info', {})
            return f"Here is the system status, Master:\n{res}"

        # 8. Screenshot safety net
        if any(q in user_lower for q in ['take screenshot', 'take a screenshot', 'capture screen']):
            if on_tool_callback:
                on_tool_callback('take_screenshot', {})
            res = execute_tool('take_screenshot', {})
            return f"{res}, Master."

        return None

    def _trim_history(self):
        if len(self.conversation_history) > self.max_history:
            self.conversation_history = self.conversation_history[-self.max_history:]

    def process(self, user_input, on_tool_callback=None, is_voice_command=False, on_status=None):
        """
        Orchestrates Master's request through OpenAI-compatible function calling.

        ``on_status`` is an optional callback invoked with a status constant
        (e.g. ``AGENT_WAITING_MODEL``) at each blocking phase, so callers can
        show activity while the model works.
        """
        if not user_input or not user_input.strip():
            return "Of course, Master. What would you like me to take care of?"

        if not self.configured:
            return ("I'm not connected to an AI service yet, Master. "
                    "Open Settings (or data/config.json) and add your own "
                    "API endpoint and key, then I'm at your service.")

        self.last_spoken_response = ''
        model_input = user_input

        try:
            # Voice translation is a program boundary, never an instruction for the
            # AI model.  Indonesian reaches the model in English and is translated
            # back only after the model has finished its reply.
            reply_language = 'en'
            if is_voice_command:
                model_input, reply_language = self.translator.prepare_voice_input(user_input)

            self.conversation_history.append({'role': 'user', 'content': model_input})
            self._save_message('user', model_input)
            self._trim_history()

            messages = [{'role': 'system', 'content': SYSTEM_PROMPT}] + self.conversation_history

            if on_status:
                on_status('AGENT_WAITING_MODEL')
            response = self._create_chat_completion(messages)

            iteration = 0
            # Tool chaining is useful for read-then-answer tasks, but it must never
            # repeatedly perform the same real-world action.  This set is scoped to
            # one user request, so a later explicit request can still run normally.
            executed_calls = set()
            max_iterations = 4

            # Deterministic safety net: If Master issued an action command and model answered without tool calls
            user_lower = model_input.lower().strip()
            if not response.tool_calls:
                safety_reply = self._try_safety_net(user_lower, on_tool_callback)
                if safety_reply:
                    self.conversation_history.append({'role': 'assistant', 'content': safety_reply})
                    self._save_message('assistant', safety_reply)
                    self._trim_history()
                    return safety_reply

            while response.tool_calls and iteration < max_iterations:
                iteration += 1
                tool_msg = {
                    'role': 'assistant',
                    'content': response.text or '',
                    'tool_calls': [
                        {
                            'id': tc.id,
                            'type': 'function',
                            'function': {
                                'name': tc.name,
                                'arguments': tc.arguments
                            }
                        } for tc in response.tool_calls
                    ]
                }
                self.conversation_history.append(tool_msg)

                for tc in response.tool_calls:
                    fn_name = tc.name
                    try:
                        fn_args = json.loads(tc.arguments)
                    except json.JSONDecodeError:
                        fn_args = {}

                    # Providers occasionally resend an identical tool call after
                    # receiving its result.  Treat it as a duplicate rather than
                    # opening another app/window or running the command again.
                    try:
                        call_key = (fn_name, json.dumps(fn_args, sort_keys=True, separators=(',', ':')))
                    except (TypeError, ValueError):
                        call_key = (fn_name, str(fn_args))
                    if call_key in executed_calls:
                        self.conversation_history.append({
                            'role': 'tool',
                            'tool_call_id': tc.id,
                            'content': 'Skipped: this exact action was already completed for the current request.'
                        })
                        continue
                    executed_calls.add(call_key)

                    if on_tool_callback:
                        on_tool_callback(fn_name, fn_args)

                    result = execute_tool(fn_name, fn_args)

                    self.conversation_history.append({
                        'role': 'tool',
                        'tool_call_id': tc.id,
                        'content': str(result)
                    })

                messages = [{'role': 'system', 'content': SYSTEM_PROMPT}] + self.conversation_history
                if on_status:
                    on_status('AGENT_WAITING_MODEL')
                response = self._create_chat_completion(messages)

            english_reply = response.text or "All taken care of, Master."
            # Keep both the displayed and spoken response in English. Indonesian
            # voice is translated only on the way into the AI, never on the way
            # back to the user.
            self.last_spoken_response = english_reply
            reply = english_reply
            self.conversation_history.append({'role': 'assistant', 'content': reply})
            self._save_message('assistant', reply)
            self._trim_history()
            return reply

        except Exception as e:
            try:
                user_lower = (model_input or user_input or '').lower().strip()
                safety_reply = self._try_safety_net(user_lower, on_tool_callback)
                if safety_reply:
                    self.conversation_history.append({'role': 'assistant', 'content': safety_reply})
                    self._save_message('assistant', safety_reply)
                    self._trim_history()
                    self.last_spoken_response = safety_reply
                    return safety_reply
            except Exception:
                pass

            try:
                logger.error('Agent request failed:\n%s', traceback.format_exc())
            except Exception:
                pass

            err_msg = str(e)
            if any(term in err_msg for term in ["Connection error", "actively refused", "ConnectError", "WinError 10061"]):
                return f"I cannot reach the AI model server at {self.base_url}, Master. Please check the endpoint URL and key in Settings."
            return f"I ran into a small issue, Master: {err_msg}"

    def clear_history(self):
        self.conversation_history = []
        self.memory.clear_history()
        return "Done, Master. We can start fresh."

    def close(self):
        self.memory.close()
