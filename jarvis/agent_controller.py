"""Agent Controller: the single bounded conversation flow for J.A.R.V.I.S.

Owns the whole request lifecycle (Plan -> Execute -> Observe -> Evaluate ->
Continue) on top of the existing pieces: JarvisAgent's LLM client and
conversation snapshot, and the centralized tool registry's execute_tool().

There is no separate chat mode: plain questions are answered in one LLM call,
action requests run as bounded multi-step tasks with an iteration limit,
cancellation, repeated-call detection, and honest completion reporting. The
GUI drives it from a worker thread and must never block the tkinter main
thread.

Each request builds its own message list seeded from a snapshot of the shared
conversation history. Tool traffic therefore never lands in the chat history,
and a stopped request's straggler cannot interleave tool messages with a newer
request that is already running. Only the input and the final report are
merged back into the shared history, and only when the request reaches a
natural end (completed, iteration limit, loop stop, or failure) — not when
cancelled.
"""
import json
import logging
import threading
from datetime import datetime

from jarvis import search_answer
from jarvis.agent import build_system_prompt
from jarvis.tools import execute_tool
from jarvis.translation import resolve_language

logger = logging.getLogger('jarvis.agent_controller')

DEFAULT_MAX_ITERATIONS = 20
# Stop after this many consecutive rounds in which the model only repeated
# already-completed calls; otherwise a looping model would spin until the
# iteration limit while nothing new happens.
MAX_CONSECUTIVE_DUPLICATES = 3


class TaskSequence:
    """Thread-safe monotonic task counter for stale-result rejection.

    The GUI hands out one sequence number per dispatched task. Results and
    status callbacks capture their sequence; a callback whose sequence no
    longer matches the current one (task stopped, or a newer task started)
    must be dropped instead of overwriting newer conversation state.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._value = 0

    def next(self):
        with self._lock:
            self._value += 1
            return self._value

    def current(self):
        with self._lock:
            return self._value

    def is_current(self, seq):
        with self._lock:
            return seq == self._value


class AgentController:
    """Runs one autonomous agent task against the shared JarvisAgent."""

    def __init__(self, agent):
        self.agent = agent

    def run(self, task, on_status=None, on_tool_callback=None, on_delta=None,
            cancel_event=None, max_iterations=DEFAULT_MAX_ITERATIONS,
            is_voice_command=False):
        """Execute a multi-step task. Returns the final report string.

        cancel_event: threading.Event checked before every LLM request and
        before every tool execution. Cooperative: a tool call already
        dispatched runs to completion (bounded by the tool's own timeouts);
        nothing new is started after cancellation.

        on_delta: optional callback invoked with each streamed text fragment;
        the controller only forwards it to the agent's LLM gateway.

        is_voice_command marks the request as spoken and is otherwise inert:
        both paths send the user's words to the model unchanged, and the reply
        language comes from the config policy (see jarvis.translation).
        """
        agent = self.agent
        if not task or not task.strip():
            return "Of course, Master. What task should I take on?"
        if not agent.configured:
            return ("I'm not connected to an AI service yet, Master. "
                    "Open Settings and add your API endpoint and key first.")
        if not isinstance(max_iterations, int) or max_iterations < 1:
            max_iterations = DEFAULT_MAX_ITERATIONS

        cancelled = cancel_event or threading.Event()
        self._emit(on_status, 'AGENT_THINKING')

        model_input = task
        # Typed and spoken input take the same path: the reply language is
        # resolved here (config policy + the user's own words) instead of
        # translating the request to English and the answer back.
        reply_language = resolve_language(
            getattr(agent, 'language', 'auto'),
            task,
            getattr(agent, 'last_reply_language', '') or None,
        )
        agent.last_reply_language = reply_language
        try:
            task_messages = [
                {'role': 'system', 'content': build_system_prompt(reply_language)}
            ]
            task_messages += list(agent.conversation_history)
            task_messages.append({'role': 'user', 'content': model_input})
            logger.info('agent system prompt:\n%s', task_messages[0]['content'])

            executed_calls = set()
            consecutive_duplicates = 0
            iteration = 0
            search_sources = []
            seen_urls = set()
            stream_delta = on_delta

            def report(status_key, text):
                self._emit(on_status, status_key)
                return self._finish(agent, model_input, text)

            while True:
                if cancelled.is_set():
                    self._emit(on_status, 'AGENT_STOPPED')
                    return "Task stopped before completion, Master."

                if iteration >= max_iterations:
                    return report(
                        'AGENT_ITERATION_LIMIT',
                        f"I stopped, Master: the task reached the agent iteration "
                        f"limit of {max_iterations} steps without being completed. "
                        "Ask me to continue whenever you like."
                    )

                iteration += 1
                self._emit(on_status, 'AGENT_WAITING_MODEL')
                response = agent._create_chat_completion(
                    task_messages, on_delta=stream_delta, cancel_event=cancelled)

                # A cancel that landed mid-stream discards the partial reply
                # here, before any tool call it carried could execute.
                if cancelled.is_set():
                    self._emit(on_status, 'AGENT_STOPPED')
                    return "Task stopped before completion, Master."

                tool_calls = response.tool_calls
                if not tool_calls:
                    # Search results always get the dedicated grounded
                    # composer, whatever the model wanted to say about them.
                    if search_sources:
                        self._emit(on_status, 'AGENT_WAITING_MODEL')
                        composed = search_answer.compose(
                            agent, model_input, reply_language, search_sources,
                            datetime.now().astimezone(),
                            voice=is_voice_command,
                        )
                        return report('AGENT_COMPLETE', composed)
                    # Deterministic safety net: if Master issued an action
                    # command and the model answered without tool calls, the
                    # offline handler still runs it.
                    safety_reply = self._safety_net(agent, model_input, on_tool_callback)
                    if safety_reply:
                        found = search_answer.sources_from_tool_output(
                            'search_web', safety_reply,
                            datetime.now().astimezone())
                        if found:
                            self._emit(on_status, 'AGENT_WAITING_MODEL')
                            composed = search_answer.compose(
                                agent, model_input, reply_language, found,
                                datetime.now().astimezone(),
                                voice=is_voice_command,
                            )
                            return report('AGENT_COMPLETE', composed)
                        return report('AGENT_COMPLETE', safety_reply)
                    # No further actions wanted: the reply itself is the report.
                    return report(
                        'AGENT_COMPLETE',
                        (response.text or '').strip() or "Task complete, Master."
                    )

                # Mirror the model turn into the task history so tool results
                # stay attached to the calls that requested them.
                task_messages.append({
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
                        } for tc in tool_calls
                    ]
                })

                for tc in tool_calls:
                    if cancelled.is_set():
                        self._emit(on_status, 'AGENT_STOPPED')
                        return "Task stopped before completion, Master."

                    fn_name = tc.name
                    try:
                        fn_args = json.loads(tc.arguments)
                    except (json.JSONDecodeError, TypeError):
                        fn_args = {}

                    try:
                        call_key = (fn_name, json.dumps(fn_args, sort_keys=True, separators=(',', ':')))
                    except (TypeError, ValueError):
                        call_key = (fn_name, str(fn_args))

                    if call_key in executed_calls:
                        # Same action requested again: observe, don't redo it.
                        consecutive_duplicates += 1
                        task_messages.append({
                            'role': 'tool',
                            'tool_call_id': tc.id,
                            'content': 'Observation: this exact action was already completed earlier in this task. Do not repeat it; use the earlier result or finish the task.'
                        })
                        if consecutive_duplicates >= MAX_CONSECUTIVE_DUPLICATES:
                            return report(
                                'AGENT_LOOP_DETECTED',
                                "I stopped, Master: the task kept repeating the same "
                                "action instead of progressing, so I ended it before "
                                "wasting more steps. Everything completed up to that "
                                "point stands."
                            )
                        continue

                    consecutive_duplicates = 0
                    executed_calls.add(call_key)

                    if on_tool_callback:
                        try:
                            on_tool_callback(fn_name, fn_args)
                        except Exception:
                            logger.exception('on_tool_callback failed for %s', fn_name)

                    result = execute_tool(fn_name, fn_args)
                    task_messages.append({
                        'role': 'tool',
                        'tool_call_id': tc.id,
                        'content': str(result)
                    })
                    if fn_name in ('search_web', 'read_url'):
                        found = search_answer.sources_from_tool_output(
                            fn_name, result, datetime.now().astimezone())
                        for source in found:
                            url = source.get('url')
                            if url and url not in seen_urls:
                                seen_urls.add(url)
                                search_sources.append(source)
                        if search_sources:
                            # The final answer is composed and validated in
                            # code, so stop streaming partial model text.
                            stream_delta = None
                    self._emit(on_status, 'AGENT_PROCESSING_RESULTS')

        except Exception as exc:
            # Offline fallback first: the deterministic safety net may still
            # be able to handle the request even though the model call failed.
            safety_reply = self._safety_net(agent, model_input, on_tool_callback)
            if safety_reply:
                return report('AGENT_COMPLETE', safety_reply)
            logger.exception('Agent request failed')
            self._emit(on_status, 'AGENT_FAILED')
            return self._finish(agent, model_input, self._friendly_error(agent, exc))

    @staticmethod
    def _emit(callback, status):
        if callback:
            try:
                callback(status)
            except Exception:
                logger.exception('on_status callback failed')

    @staticmethod
    def _safety_net(agent, model_input, on_tool_callback):
        """Run JarvisAgent's deterministic offline fallback, if one matches."""
        try:
            return agent._try_safety_net((model_input or '').lower().strip(), on_tool_callback)
        except Exception:
            logger.exception('Safety net failed')
            return None

    @staticmethod
    def _friendly_error(agent, exc):
        """Map a failed model call to the user-facing report text."""
        err_msg = str(exc)
        if any(term in err_msg for term in ["Connection error", "actively refused",
                                            "ConnectError", "WinError 10061"]):
            return (f"I cannot reach the AI model server at {agent.base_url}, "
                    "Master. Please check the endpoint URL and key in Settings.")
        return f"Task failed, Master: {err_msg}"

    @staticmethod
    def _finish(agent, model_input, report):
        """Record the task input and its final report in the shared history."""
        try:
            agent.conversation_history.append({'role': 'user', 'content': model_input})
            agent._save_message('user', model_input)
            agent.conversation_history.append({'role': 'assistant', 'content': report})
            agent._save_message('assistant', report)
            agent._trim_history()
        except Exception:
            logger.exception('Failed to record agent task in history')
        agent.last_spoken_response = report
        return report
