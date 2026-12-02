"""Agent Controller: the single bounded conversation flow for S1LF1

Owns the whole request lifecycle (Plan -> Execute -> Observe -> Evaluate ->
Continue) on top of the existing pieces: S1LF1Agent's LLM client and
conversation snapshot, and the centralized tool registry's execute_tool().

There is no separate chat mode: plain questions are answered in one LLM call,
action requests run as bounded multi-step tasks with an iteration limit,
cancellation, repeated-call detection, and honest completion reporting. The
GUI drives it from a worker thread and must never block the tkinter main
thread.

Each request builds its own message list seeded from a snapshot of the shared
conversation history. Tool calls and their results are recorded in that shared
history after a turn ends, so a follow-up such as "save that as reverse.py" can
see what the assistant just did. A stopped request's straggler cannot
interleave tool messages with a newer request that is already running. Only
messages from a request that reaches a natural end (completed, iteration limit,
loop stop, or failure) are merged back, not from a cancelled request.
"""
import json
import logging
import re
import threading
from datetime import datetime

from s1lf1 import search_answer
from s1lf1.agent import build_system_prompt, math_directive
from s1lf1.tools import TOOLS, begin_turn, execute_tool
from s1lf1.translation import resolve_language

logger = logging.getLogger('s1lf1.agent_controller')

# One loop serves both research and multi-step actions. The per-turn tool
# budgets do most of the limiting now, so this cap only guards runaway loops.
DEFAULT_MAX_ITERATIONS = 10
# Sent in a transient final turn when the iteration cap is reached: the model
# must answer from what it already has instead of digging further.
FINAL_ANSWER_INSTRUCTION = (
    'Tool steps are used up. Answer now from the information already gathered. '
    'Say plainly what you found and what is still unconfirmed.'
)
# Transient nudge appended once when the loop is about to run out of steps.
WRAP_UP_INSTRUCTION = (
    'You are almost out of steps. Wrap up and answer now from what you '
    'already have.'
)
WRAP_UP_THRESHOLD = 2
# Stop after this many consecutive rounds in which the model only repeated
# already-completed calls; otherwise a looping model would spin until the
# iteration limit while nothing new happens.
MAX_CONSECUTIVE_DUPLICATES = 3
TOOL_NAMES = {tool['function']['name'] for tool in TOOLS}

# One line per approval mode, phrased so the model cannot read it as permission
# to skip the gate: only the policy engine decides, and it decides per call.
_GATE_STATES = {
    'ask': (
        'privileged calls pause for the user to approve or deny, so never '
        'promise one will run until they answer'
    ),
    'allow': (
        'privileged calls run without asking, though it can still block one '
        'outright'
    ),
    'deny': (
        'privileged calls are refused; say so plainly instead of looking for '
        'another way to do it'
    ),
}


def gate_status_message():
    """Live approval mode for the request about to run.

    Read from config on every call, exactly like PolicyEngine._approval_mode(),
    so a settings change applies on the next turn without a restart. The
    controller appends this right before the user turn: earlier turns may hold
    refusals from a mode that is no longer in force, and a header at the top of
    a long history does not reliably outweigh them.
    """
    try:
        from s1lf1.config import load_config, normalize_approval_mode

        mode = normalize_approval_mode(load_config().get('approval_mode'))
    except Exception:
        mode = 'ask'
    return (
        f"Live policy gate, for this request only: approval mode is {mode.upper()}. "
        f"The gate classifies every tool call as it executes, and {_GATE_STATES[mode]}. "
        'This is current; anything earlier in this conversation about approval '
        'being denied or blocked is stale. Never pre-refuse a requested action '
        'because of it: attempt it and report what the gate answers.'
    )


def _requires_filesystem_write(task: str) -> bool:
    """Return True when the user explicitly requests writing/saving a file."""
    low = str(task or '').lower()
    if any(tok in low for tok in ('write_file', 'append_file', 'edit_file')):
        return True
    return bool(re.search(
        r'\b(save\s+(it|this|the\s+\w+)?\s*(as|to|in)|write\s+to|create\s+(a\s+)?file)\b',
        low,
    ))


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


def _normalize_arg(value):
    """Fold trivial wording differences before duplicate-call comparison."""
    if isinstance(value, str):
        return ' '.join(value.split()).casefold().rstrip('.,!?;:')
    if isinstance(value, dict):
        return {key: _normalize_arg(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_normalize_arg(item) for item in value]
    return value


class AgentController:
    """Runs one autonomous agent task against the shared S1LF1Agent."""

    def __init__(self, agent):
        self.agent = agent

    def run(self, task, on_status=None, on_tool_callback=None, on_delta=None,
            cancel_event=None, max_iterations=DEFAULT_MAX_ITERATIONS,
            is_voice_command=False, on_reasoning=None):
        """Execute a multi-step task. Returns the final report string.

        cancel_event: threading.Event checked before every LLM request and
        before every tool execution. Cooperative: a tool call already
        dispatched runs to completion (bounded by the tool's own timeouts);
        nothing new is started after cancellation.

        on_delta: optional callback invoked with each streamed text fragment;
        the controller only forwards it to the agent's LLM gateway.

        is_voice_command marks the request as spoken and is otherwise inert:
        both paths send the user's words to the model unchanged, and the reply
        language comes from the config policy (see s1lf1.translation).
        """
        agent = self.agent
        if not task or not task.strip():
            return "Of course, Master. What task should I take on?"
        if not agent.configured:
            return ("I'm not connected to an AI service yet, Master. "
                    "Open Settings and add your API endpoint and key first.")
        if not isinstance(max_iterations, int) or max_iterations < 1:
            max_iterations = DEFAULT_MAX_ITERATIONS

        # One new user turn: reset the per-turn tool budgets exactly once.
        begin_turn()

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
            task_messages.append(
                {'role': 'system', 'content': math_directive()})
            gate_notice = gate_status_message()
            task_messages.append({'role': 'system', 'content': gate_notice})
            task_messages.append({'role': 'user', 'content': model_input})
            logger.debug('agent system prompt:\n%s', task_messages[0]['content'])
            logger.debug('live gate notice: %s', gate_notice)

            executed_calls = set()
            consecutive_duplicates = 0
            iteration = 0
            search_sources = []
            seen_urls = set()
            stream_delta = on_delta
            stream_reasoning = on_reasoning
            history_messages = []
            fallback_used = False
            forced_tool = None
            wrap_up_sent = False
            last_tool_failure = None
            successful_fs_writes = set()

            def report(status_key, text):
                self._emit(on_status, status_key)
                return self._finish(
                    agent, model_input, text, history_messages)

            while True:
                if cancelled.is_set():
                    self._emit(on_status, 'AGENT_STOPPED')
                    return "Task stopped before completion, Master."

                if iteration >= max_iterations:
                    final_text = self._final_answer(
                        agent, task_messages, stream_delta, cancelled,
                        on_reasoning=stream_reasoning)
                    if final_text:
                        return report('AGENT_ITERATION_LIMIT', final_text)
                    return report(
                        'AGENT_ITERATION_LIMIT',
                        f"I stopped, Master: the task reached the agent iteration "
                        f"limit of {max_iterations} steps without being completed. "
                        "Ask me to continue whenever you like."
                    )

                iteration += 1
                self._emit(on_status, 'AGENT_WAITING_MODEL')
                call_messages = task_messages
                if (not wrap_up_sent
                        and max_iterations - iteration <= WRAP_UP_THRESHOLD):
                    wrap_up_sent = True
                    call_messages = task_messages + [
                        {'role': 'user', 'content': WRAP_UP_INSTRUCTION}
                    ]
                response = agent._create_chat_completion(
                    call_messages, on_delta=stream_delta,
                    cancel_event=cancelled, tool_choice=forced_tool or 'auto',
                    on_reasoning=stream_reasoning)
                forced_tool = None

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
                    # Optional one-shot router: the model saw the tool list
                    # but answered without a call. Ask it once, in a small
                    # structured turn, whether exactly one tool is needed;
                    # if so, rerun this turn with that tool forced.
                    if (not fallback_used
                            and getattr(agent, 'tool_router_fallback', False)):
                        fallback_used = True
                        chosen = self._route_tool(agent, task_messages)
                        if chosen:
                            forced_tool = chosen
                            continue
                    # No further actions wanted: the reply itself is the report.
                    reply_text = (response.text or '').strip()
                    if not reply_text and last_tool_failure:
                        return report(
                            'AGENT_FAILED',
                            f"I could not complete the task, Master. {last_tool_failure}",
                        )
                    if _requires_filesystem_write(task) and not successful_fs_writes:
                        return report(
                            'AGENT_FAILED',
                            "I could not complete the requested file operation, Master: "
                            "no file write tool succeeded.",
                        )
                    if not reply_text:
                        reply_text = "Task complete, Master."
                    return report('AGENT_COMPLETE', reply_text)

                # Mirror the model turn into the task history so tool results
                # stay attached to the calls that requested them.
                assistant_message = {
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
                }
                task_messages.append(assistant_message)
                history_messages.append(assistant_message)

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
                        call_key = (fn_name, json.dumps(
                            _normalize_arg(fn_args), sort_keys=True,
                            separators=(',', ':')))
                    except (TypeError, ValueError):
                        call_key = (fn_name, str(_normalize_arg(fn_args)))

                    if call_key in executed_calls:
                        # Same action requested again: observe, don't redo it.
                        consecutive_duplicates += 1
                        duplicate_message = {
                            'role': 'tool',
                            'tool_call_id': tc.id,
                            'content': 'Observation: this exact action was already completed earlier in this task. Do not repeat it; use the earlier result or finish the task.'
                        }
                        task_messages.append(duplicate_message)
                        history_messages.append(duplicate_message)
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
                    res_str = str(result or '')
                    if res_str.startswith((
                        'FAILED:', 'Error', 'Permission denied',
                        'Security policy blocked', 'BLOCKED_BY_DIALOG:',
                        'AMBIGUOUS:', 'NOT VERIFIED:',
                    )):
                        last_tool_failure = f"{fn_name}: {res_str[:300]}"
                    elif fn_name in ('write_file', 'append_file', 'edit_file', 'run_cross_app_workflow'):
                        successful_fs_writes.add(fn_name)
                    tool_message = {
                        'role': 'tool',
                        'tool_call_id': tc.id,
                        'content': str(result)
                    }
                    task_messages.append(tool_message)
                    history_messages.append(tool_message)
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
            logger.exception('Agent request failed')
            self._emit(on_status, 'AGENT_FAILED')
            # A failure can strike between a tool call and its result; keep
            # that partial exchange out of history so the next turn is valid.
            return self._finish(
                agent, model_input, self._friendly_error(agent, exc))

    @staticmethod
    def _emit(callback, status):
        if callback:
            try:
                callback(status)
            except Exception:
                logger.exception('on_status callback failed')

    @staticmethod
    def _route_tool(agent, task_messages):
        """One structured routing attempt; None means no action.

        The router sees the current request and recent context, plus one-line
        tool summaries. It must return strict JSON. Invalid JSON, an unknown
        tool, or tool_needed=false all produce no action and never loop.
        """
        tool_lines = []
        for tool in TOOLS:
            fn = tool.get('function') or {}
            summary = ' '.join((fn.get('description') or '').split())
            if len(summary) > 110:
                summary = summary[:109] + '…'
            tool_lines.append(f"- {fn.get('name')}: {summary}")
        recent = []
        for message in task_messages[-7:]:
            role = message.get('role') or ''
            text = (message.get('content') or '').strip()
            if role == 'assistant' and message.get('tool_calls'):
                names = ', '.join(
                    (tc.get('function') or {}).get('name', '')
                    for tc in message['tool_calls'])
                text = f"[called {names}] {text}".strip()
            if role and text:
                recent.append(f"{role}: {text}")
        prompt = (
            "Decide whether the current request needs exactly one tool.\n"
            "Tools:\n" + '\n'.join(tool_lines) + "\n\n"
            "Recent conversation:\n" + ('\n'.join(recent) or '(none)') + "\n\n"
            'Reply with ONLY JSON: {"tool_needed": true|false, '
            '"tool": "<name>"|null}. Use false for questions, explanations, '
            "or when no tool is required."
        )
        main_prompt = ''
        if task_messages and task_messages[0].get('role') == 'system':
            main_prompt = task_messages[0].get('content') or ''
        if not main_prompt:
            main_prompt = build_system_prompt(
                getattr(agent, 'language', 'en') or 'en')
        messages = [
            {'role': 'system',
             'content': f'{main_prompt}\n\n'
                        'Tool routing rules:\n'
                        'You route requests to tools. Return JSON only.'},
            {'role': 'user', 'content': prompt},
        ]
        try:
            response = agent._create_chat_completion(
                messages, tools=None, on_delta=None)
            data = json.loads((response.text or '').strip())
        except Exception:
            return None
        if not isinstance(data, dict) or data.get('tool_needed') is not True:
            return None
        name = data.get('tool')
        if isinstance(name, str) and name in TOOL_NAMES:
            return {'name': name}
        return None

    @staticmethod
    def _final_answer(agent, task_messages, on_delta, cancel_event,
                      on_reasoning=None):
        """One tool-less answer call when the step cap is reached.

        Returns the model text, or an empty string when the call fails or
        comes back empty; the caller then falls back to the calm limit
        message. This must never raise to the caller.
        """
        messages = list(task_messages) + [
            {'role': 'user', 'content': FINAL_ANSWER_INSTRUCTION}
        ]
        try:
            response = agent._create_chat_completion(
                messages, on_delta=on_delta, cancel_event=cancel_event,
                tools=None, on_reasoning=on_reasoning)
            return (response.text or '').strip()
        except Exception:
            logger.exception('Final tool-less answer failed')
            return ''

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
    def _finish(agent, model_input, report, extra_messages=None):
        """Record the task input, tool traffic, and final report in history."""
        try:
            agent._compact_tool_history()
            agent.conversation_history.append({'role': 'user', 'content': model_input})
            agent._save_message('user', model_input)
            for message in extra_messages or ():
                agent.conversation_history.append(dict(message))
            agent.conversation_history.append({'role': 'assistant', 'content': report})
            agent._save_message('assistant', report)
            agent._trim_history()
        except Exception:
            logger.exception('Failed to record agent task in history')
        agent.last_spoken_response = report
        return report
