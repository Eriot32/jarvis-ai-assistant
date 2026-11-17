"""
J.A.R.V.I.S. Cognitive Core
===========================
Persona: Calm, sweet, highly capable Japanese-American personal AI assistant.
"""

import json
import time
import traceback
import logging

from openai import OpenAI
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

    def __init__(self, api_key, base_url, model='openrouter/openai/gpt-4o-mini', max_history=50):
        # Credentials are never shipped in source or the built exe. The agent
        # starts "not configured" when the user has not supplied their own API
        # key/endpoint yet; every request then returns a short instruction
        # instead of raising. The settings modal (or a hand-edited
        # data/config.json) turns the agent on.
        self.api_key = (api_key or '').strip()
        self.base_url = (base_url or '').strip()
        self.model = model
        self.configured = bool(self.api_key and self.base_url)
        # Bound API stalls so a dead local proxy cannot leave the UI appearing
        # busy for the SDK's default ten-minute timeout. Keep one retry for
        # transient network failures without allowing long retry cascades.
        self.client = None
        if self.configured:
            self.client = OpenAI(
                api_key=self.api_key,
                base_url=self.base_url,
                timeout=60.0,
                max_retries=1,
            )
        self.max_history = max_history
        self.memory = Memory()
        self.translator = TranslationEngine()
        self.last_spoken_response = ''
        self.conversation_history = []

        set_memory(self.memory)
        self._load_history()

    def reconfigure(self, api_key, base_url, model=None):
        """Apply a new endpoint/key/model pair (settings modal, config edits)."""
        self.api_key = (api_key or '').strip()
        self.base_url = (base_url or '').strip()
        if model:
            self.model = model
        self.configured = bool(self.api_key and self.base_url)
        self.client = None
        if self.configured:
            self.client = OpenAI(
                api_key=self.api_key,
                base_url=self.base_url,
                timeout=60.0,
                max_retries=1,
            )

    def test_connection(self, api_key=None, base_url=None, model=None):
        """One-token handshake against an OpenAI-compatible endpoint.

        Used by the settings modal before saving credentials. Returns
        (ok, short_message) without touching the agent's own client.
        """
        api_key = (api_key if api_key is not None else self.api_key) or ''
        base_url = (base_url if base_url is not None else self.base_url) or ''
        model = model or self.model
        if not api_key.strip() or not base_url.strip():
            return False, 'Both an endpoint URL and an API key are required.'
        try:
            client = OpenAI(
                api_key=api_key.strip(),
                base_url=base_url.strip(),
                timeout=12.0,
                max_retries=0,
            )
            client.chat.completions.create(
                model=model,
                messages=[{'role': 'user', 'content': 'ping'}],
                max_tokens=1,
                temperature=0,
            )
            return True, f'Connection OK ({model}).'
        except Exception as exc:
            text = str(exc) or exc.__class__.__name__
            if len(text) > 180:
                text = text[:180] + '...'
            return False, f'Connection failed: {text}'

    def _create_chat_completion(self, messages):
        """Call the LLM, retrying once with trimmed history if the request fails."""
        try:
            res = self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                tools=TOOLS,
                tool_choice='auto',
                max_tokens=500,
                temperature=0.35,
            )
            return res
        except Exception as exc:
            # If stale conversation history caused a 400 error, retry with fresh context
            if len(messages) > 2:
                try:
                    return self.client.chat.completions.create(
                        model=self.model,
                        messages=[messages[0], messages[-1]],
                        tools=TOOLS,
                        tool_choice='auto',
                        max_tokens=500,
                        temperature=0.35,
                    )
                except Exception as retry_exc:
                    raise retry_exc
            raise exc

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

    def process(self, user_input, on_tool_callback=None, is_voice_command=False):
        """
        Orchestrates Master's request through OpenAI-compatible function calling.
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

            response = self._create_chat_completion(messages)

            message = response.choices[0].message
            iteration = 0
            # Tool chaining is useful for read-then-answer tasks, but it must never
            # repeatedly perform the same real-world action.  This set is scoped to
            # one user request, so a later explicit request can still run normally.
            executed_calls = set()
            max_iterations = 4

            # Deterministic safety net: If Master issued an action command and model answered without tool calls
            user_lower = model_input.lower().strip()
            if not message.tool_calls:
                safety_reply = self._try_safety_net(user_lower, on_tool_callback)
                if safety_reply:
                    self.conversation_history.append({'role': 'assistant', 'content': safety_reply})
                    self._save_message('assistant', safety_reply)
                    self._trim_history()
                    return safety_reply

            while message.tool_calls and iteration < max_iterations:
                iteration += 1
                tool_msg = {
                    'role': 'assistant',
                    'content': message.content or '',
                    'tool_calls': [
                        {
                            'id': tc.id,
                            'type': 'function',
                            'function': {
                                'name': tc.function.name,
                                'arguments': tc.function.arguments
                            }
                        } for tc in message.tool_calls
                    ]
                }
                self.conversation_history.append(tool_msg)

                for tc in message.tool_calls:
                    fn_name = tc.function.name
                    try:
                        fn_args = json.loads(tc.function.arguments)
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
                response = self._create_chat_completion(messages)
                message = response.choices[0].message

            english_reply = message.content or "All taken care of, Master."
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
