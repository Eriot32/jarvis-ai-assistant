"""Agent Controller tests (M1).

Covers the unified conversation flow (direct answers in one LLM call,
bounded multi-step tool loops), iteration limits, repeated-call and loop
detection, cancellation, stale-result rejection, and error handling.

The LLM and every tool are faked; no real system operation runs.
"""
import json
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

import s1lf1.agent_controller as agent_controller_module
from s1lf1.llm.base import LLMResponse, ProviderError, ToolCall
from s1lf1.agent_controller import (
    FINAL_ANSWER_INSTRUCTION, WRAP_UP_INSTRUCTION, AgentController, TaskSequence)
from s1lf1.tools import TOOL_BUDGET_REFUSAL, TOOL_TURN_LIMITS, begin_turn
from s1lf1.tools import registry as tool_registry


class FakeMessage:
    def __init__(self, content=None, tool_calls=None):
        self.content = content
        self.tool_calls = tool_calls


class FakeToolCall:
    def __init__(self, call_id, name, arguments):
        self.id = call_id
        self.function = SimpleNamespace(name=name, arguments=arguments)


class FakeResponse:
    def __init__(self, message):
        self.choices = [SimpleNamespace(message=message)]


def fake_llm_response(item):
    """Translate a scripted FakeMessage into the canonical LLMResponse."""
    calls = [
        ToolCall(id=tc.id, name=tc.function.name, arguments=tc.function.arguments)
        for tc in (item.tool_calls or [])
    ]
    finish = 'tool_calls' if calls else 'stop'
    return LLMResponse(
        text=item.content or '',
        tool_calls=calls,
        finish_reason=finish,
        raw_finish_reason=finish,
        status='ok',
        usage=None,
        provider='fake',
        model='fake-model',
    )


class FakeAgent:
    """Duck-typed stand-in for S1LF1Agent with a scripted LLM."""

    def __init__(self, script=None, default_response=None):
        self.configured = True
        self.conversation_history = []
        self.max_history = 50
        self.last_spoken_response = ''
        self.language = 'auto'
        self.last_reply_language = ''
        self.script = list(script or [])
        self.default_response = default_response
        self.llm_calls = []
        self.llm_kwargs = []
        self.saved = []

    def _create_chat_completion(self, messages, on_delta=None, cancel_event=None,
                                tools=None, tool_choice='auto', on_reasoning=None):
        self.llm_calls.append([dict(m) for m in messages])
        self.llm_kwargs.append({
            'on_delta': on_delta,
            'cancel_event': cancel_event,
            'tools': tools,
            'tool_choice': tool_choice,
        })
        try:
            item = self.script.pop(0)
        except IndexError:
            item = self.default_response
        if callable(item):
            item = item(messages)
        return fake_llm_response(item)

    def _save_message(self, role, content):
        self.saved.append((role, content))

    def _compact_tool_history(self):
        pass

    def _trim_history(self):
        if len(self.conversation_history) > self.max_history:
            self.conversation_history = self.conversation_history[-self.max_history:]

    def _merge_history(self, model_input, reply):
        self.conversation_history.append({'role': 'user', 'content': model_input})
        self.conversation_history.append({'role': 'assistant', 'content': reply})


def tool_call(call_id, name, arguments):
    return FakeToolCall(call_id, name, arguments)


def msg_with_calls(*calls, content=''):
    return FakeMessage(content=content, tool_calls=list(calls))


def plain_msg(content):
    return FakeMessage(content=content)


class RecordingTools:
    """Stand-in for the tool registry's execute_tool."""

    def __init__(self, results=None):
        self.calls = []
        self.results = results or {}

    def __call__(self, name, args):
        self.calls.append((name, dict(args) if isinstance(args, dict) else args))
        if name in self.results:
            action = self.results[name]
            if callable(action):
                return action(name, args)
            return action
        return f'{name} ok'

    def names(self):
        return [name for name, _ in self.calls]


def distinct_call_factory(name='get_datetime'):
    """LLM script item producing a different tool call every round."""
    state = {'n': 0}

    def _make(_messages):
        state['n'] += 1
        n = state['n']
        return msg_with_calls(tool_call(f'c{n}', name, '{"round": %d}' % n))

    return _make


class AgentControllerTestBase(unittest.TestCase):
    def setUp(self):
        self.tools = RecordingTools()
        patcher = mock.patch.object(agent_controller_module, 'execute_tool', self.tools)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.statuses = []
        self.tool_status = []
        self.controller = AgentController(FakeAgent())

    def run_agent(self, fake_agent, task='multi step task', cancel=None,
                  max_iterations=20):
        self.controller.agent = fake_agent
        return self.controller.run(
            task,
            on_status=self.statuses.append,
            on_tool_callback=lambda name, args: self.tool_status.append(name),
            cancel_event=cancel,
            max_iterations=max_iterations,
        )


class UnifiedFlowTests(AgentControllerTestBase):
    """One conversation flow: plain questions answer directly, actions go multi-step."""

    def test_plain_question_answers_in_one_llm_call(self):
        agent = FakeAgent(script=[plain_msg('It is 22 degrees, Master.')])
        reply = self.run_agent(agent, 'what is the weather like today')
        self.assertEqual(reply, 'It is 22 degrees, Master.')
        self.assertEqual(len(agent.llm_calls), 1)
        self.assertEqual(self.tools.calls, [])
        self.assertEqual(agent.last_spoken_response, reply)
        # The turn is persisted in the shared history.
        self.assertEqual(
            [(m['role'], m['content']) for m in agent.conversation_history],
            [('user', 'what is the weather like today'),
             ('assistant', 'It is 22 degrees, Master.')],
        )

    def test_model_reply_without_tools_is_final(self):
        agent = FakeAgent(script=[plain_msg('Consider it done, Master.')])
        reply = self.run_agent(agent, 'open steam')
        self.assertEqual(reply, 'Consider it done, Master.')
        self.assertEqual(agent.last_spoken_response, reply)
        self.assertEqual(self.tools.calls, [])
        self.assertIn('AGENT_COMPLETE', self.statuses)
        self.assertNotIn('AGENT_FAILED', self.statuses)

    def test_model_failure_reports_cannot_reach_server(self):
        agent = FakeAgent()
        agent.base_url = 'http://127.0.0.1:9999'

        def _boom(messages, **kwargs):
            raise RuntimeError('Connection error: actively refused')

        agent._create_chat_completion = _boom
        reply = self.run_agent(agent, "what's the date")
        self.assertIn('cannot reach the AI model server', reply)
        self.assertIn('AGENT_FAILED', self.statuses)
        self.assertEqual(self.tools.calls, [])

    def test_connection_failure_maps_to_friendly_message(self):
        agent = FakeAgent()

        def _down(messages, **kwargs):
            raise RuntimeError('Connection error: actively refused')

        agent._create_chat_completion = _down
        agent.base_url = 'http://localhost:9999'
        reply = self.run_agent(agent, 'hello')
        self.assertIn(
            'I cannot reach the AI model server at http://localhost:9999, '
            'Master. Please check the endpoint URL and key in Settings.',
            reply,
        )


class AgentLoopTests(AgentControllerTestBase):
    def test_agent_mode_executes_multiple_tool_calls(self):
        agent = FakeAgent(script=[
            msg_with_calls(
                tool_call('c1', 'get_datetime', '{}'),
                tool_call('c2', 'system_info', '{}'),
            ),
            plain_msg('Both checks are complete, Master.'),
        ])
        reply = self.run_agent(agent)
        self.assertEqual(reply, 'Both checks are complete, Master.')
        self.assertEqual(self.tools.names(), ['get_datetime', 'system_info'])
        self.assertIn('AGENT_COMPLETE', self.statuses)

    def test_tool_results_passed_back_to_model(self):
        agent = FakeAgent(script=[
            msg_with_calls(tool_call('c1', 'get_datetime', '{}')),
            plain_msg('Reported, Master.'),
        ])
        self.run_agent(agent)
        second_call = agent.llm_calls[1]
        tool_messages = [m for m in second_call if m['role'] == 'tool']
        self.assertEqual(len(tool_messages), 1)
        self.assertEqual(tool_messages[0]['tool_call_id'], 'c1')
        self.assertEqual(tool_messages[0]['content'], 'get_datetime ok')
        assistant_turns = [m for m in second_call if m['role'] == 'assistant']
        self.assertTrue(assistant_turns and assistant_turns[0]['tool_calls'])

    def test_tool_exchange_is_persisted_for_next_turn(self):
        agent = FakeAgent(script=[
            msg_with_calls(tool_call('c1', 'get_datetime', '{}')),
            plain_msg('It is noon, Master.'),
        ])
        self.run_agent(agent, 'what time is it')
        self.assertEqual(
            [m['role'] for m in agent.conversation_history],
            ['user', 'assistant', 'tool', 'assistant'],
        )
        self.assertTrue(agent.conversation_history[1]['tool_calls'])
        self.assertEqual(agent.conversation_history[2]['tool_call_id'], 'c1')

        follow = FakeAgent(script=[plain_msg('Yes, Master.')])
        follow.conversation_history = [dict(m) for m in agent.conversation_history]
        self.run_agent(follow, 'was that correct?')
        sent = follow.llm_calls[0]
        self.assertTrue(any(m.get('role') == 'tool' for m in sent))
        self.assertTrue(any(m.get('tool_calls') for m in sent))

    def test_fallback_router_forces_one_tool_call(self):
        agent = FakeAgent(script=[
            plain_msg('I can help with that.'),
            plain_msg('{"tool_needed": true, "tool": "open_application"}'),
            msg_with_calls(tool_call('c1', 'open_application',
                                     '{"app_name": "notepad"}')),
            plain_msg('Notepad is open, Master.'),
        ])
        agent.tool_router_fallback = True
        reply = self.run_agent(agent, 'open notepad')
        self.assertEqual(reply, 'Notepad is open, Master.')
        self.assertEqual(self.tools.names(), ['open_application'])
        self.assertIsNone(agent.llm_kwargs[1]['tools'])
        router_system = agent.llm_calls[1][0]['content']
        self.assertIn('You are S1LF1', router_system)
        self.assertIn('Return JSON only', router_system)
        self.assertEqual(agent.llm_kwargs[2]['tool_choice'],
                         {'name': 'open_application'})

    def test_fallback_router_invalid_json_does_nothing(self):
        agent = FakeAgent(script=[
            plain_msg('No action needed.'),
            plain_msg('not json'),
        ])
        agent.tool_router_fallback = True
        reply = self.run_agent(agent, 'open notepad')
        self.assertEqual(reply, 'No action needed.')
        self.assertEqual(self.tools.calls, [])
        self.assertEqual(len(agent.llm_calls), 2)

    def test_agent_result_merged_into_shared_history(self):
        agent = FakeAgent(script=[plain_msg('All finished, Master.')])
        self.run_agent(agent, task='clean up the desktop')
        roles = [m['role'] for m in agent.conversation_history]
        self.assertEqual(roles, ['user', 'assistant'])
        self.assertEqual(agent.conversation_history[0]['content'], 'clean up the desktop')
        self.assertEqual(agent.conversation_history[1]['content'], 'All finished, Master.')
        self.assertEqual(agent.saved, [
            ('user', 'clean up the desktop'),
            ('assistant', 'All finished, Master.'),
        ])

    def test_malformed_tool_arguments_fail_the_task(self):
        """Validated ToolCalls mean garbage arguments never reach the loop;
        the scripted ProviderError surfaces as an honest failure report."""
        agent = FakeAgent()
        agent._create_chat_completion = mock.Mock(
            side_effect=ProviderError(
                "Malformed tool-call arguments from core: 'not json at all'",
                provider='fake', kind='malformed_response',
            )
        )
        reply = self.run_agent(agent)
        self.assertTrue(reply.startswith('Task failed, Master:'))
        self.assertIn('Malformed tool-call arguments', reply)
        self.assertIn('AGENT_FAILED', self.statuses)
        self.assertEqual(self.tools.calls, [])

    def test_voice_command_reaches_model_untranslated(self):
        """Spoken input is sent verbatim; there is no translation round-trip."""
        agent = FakeAgent(script=[plain_msg('Done, Master.')])
        self.controller.agent = agent
        reply = self.controller.run(
            'open steam',
            on_tool_callback=lambda *a: None,
            is_voice_command=True,
        )
        self.assertEqual(reply, 'Done, Master.')
        first_user = [m for m in agent.llm_calls[0] if m['role'] == 'user'][0]
        self.assertEqual(first_user['content'], 'open steam')


class LimitAndLoopTests(AgentControllerTestBase):
    def test_agent_stops_after_iteration_limit(self):
        agent = FakeAgent(default_response=distinct_call_factory())
        reply = self.run_agent(agent, max_iterations=20)
        # Cap rounds plus the one tool-less final-answer attempt.
        self.assertEqual(len(agent.llm_calls), 21)
        self.assertIn('iteration limit of 20', reply)
        self.assertEqual(self.statuses[-1], 'AGENT_ITERATION_LIMIT')
        # Not reported as complete.
        self.assertNotIn('AGENT_COMPLETE', self.statuses)

    def test_iteration_limit_is_configurable(self):
        agent = FakeAgent(default_response=distinct_call_factory())
        reply = self.run_agent(agent, max_iterations=3)
        self.assertEqual(len(agent.llm_calls), 4)
        self.assertIn('limit of 3', reply)

    def test_duplicate_identical_call_is_skipped_not_redone(self):
        same = msg_with_calls(tool_call('c1', 'get_datetime', '{}'))
        agent = FakeAgent(script=[same, same, plain_msg('Done, Master.')])
        reply = self.run_agent(agent)
        self.assertEqual(reply, 'Done, Master.')
        self.assertEqual(self.tools.calls, [('get_datetime', {})])

    def test_a_varied_query_is_allowed_after_a_repeated_call(self):
        first = msg_with_calls(
            tool_call('c1', 'search_web', '{"query": "example topic"}'))
        same = msg_with_calls(
            tool_call('c2', 'search_web', '{"query": "example topic"}'))
        varied = msg_with_calls(
            tool_call('c3', 'search_web', '{"query": "example topic detail"}'))
        agent = FakeAgent(script=[first, same, varied, plain_msg('Done, Master.')])

        reply = self.run_agent(agent, 'research example topic')

        self.assertEqual(reply, 'Done, Master.')
        self.assertEqual(
            [args for _name, args in self.tools.calls],
            [{'query': 'example topic'}, {'query': 'example topic detail'}],
        )

    def test_default_iteration_limit_allows_deep_research(self):
        agent = FakeAgent(default_response=distinct_call_factory())
        self.controller.agent = agent

        reply = self.controller.run('multi step task', on_status=self.statuses.append)

        self.assertGreaterEqual(agent_controller_module.DEFAULT_MAX_ITERATIONS, 8)
        self.assertEqual(
            len(agent.llm_calls),
            agent_controller_module.DEFAULT_MAX_ITERATIONS + 1)
        self.assertIn(
            f'iteration limit of {agent_controller_module.DEFAULT_MAX_ITERATIONS}',
            reply,
        )

    def test_history_is_compacted_before_the_new_turn_is_appended(self):
        agent = FakeAgent(script=[plain_msg('Done, Master.')])
        seen = []
        agent._compact_tool_history = lambda: seen.append(
            [m['role'] for m in agent.conversation_history])
        agent.conversation_history = [
            {'role': 'user', 'content': 'old question'},
            {'role': 'assistant', 'content': None, 'tool_calls': [{'id': 'c1'}]},
            {'role': 'tool', 'tool_call_id': 'c1', 'content': 'old result'},
            {'role': 'assistant', 'content': 'old answer'},
        ]

        self.run_agent(agent, 'new question')

        self.assertEqual(seen, [['user', 'assistant', 'tool', 'assistant']])
        self.assertEqual(
            agent.conversation_history[4],
            {'role': 'user', 'content': 'new question'},
        )

    def test_no_progress_loop_stops_the_task(self):
        same = msg_with_calls(tool_call('c1', 'get_datetime', '{}'))
        agent = FakeAgent(script=[same, same, same, same])
        reply = self.run_agent(agent)
        self.assertIn('repeating the same action', reply)
        self.assertEqual(len(agent.llm_calls), 4)
        self.assertEqual(self.tools.calls, [('get_datetime', {})])
        self.assertEqual(self.statuses[-1], 'AGENT_LOOP_DETECTED')


class CancellationTests(AgentControllerTestBase):
    def test_cancellation_before_run_prevents_everything(self):
        agent = FakeAgent(script=[plain_msg('should never be reached')])
        cancel = threading.Event()
        cancel.set()
        reply = self.run_agent(agent, cancel=cancel)
        self.assertEqual(reply, 'Task stopped before completion, Master.')
        self.assertEqual(agent.llm_calls, [])
        self.assertEqual(self.tools.calls, [])

    def test_cancellation_prevents_subsequent_tool_execution(self):
        cancel = threading.Event()
        agent = FakeAgent(script=[
            msg_with_calls(tool_call('c1', 'slow_tool', '{}')),
            msg_with_calls(tool_call('c2', 'next_tool', '{}')),
        ])
        self.tools.results['slow_tool'] = lambda name, args: (
            cancel.set() or 'slow tool done'
        )
        reply = self.run_agent(agent, cancel=cancel)
        self.assertEqual(reply, 'Task stopped before completion, Master.')
        # The in-flight call completed; nothing new ran, no further LLM call.
        self.assertEqual(self.tools.names(), ['slow_tool'])
        self.assertEqual(len(agent.llm_calls), 1)
        self.assertEqual(self.statuses[-1], 'AGENT_STOPPED')

    def test_cancelled_task_not_reported_successful(self):
        cancel = threading.Event()
        cancel.set()
        agent = FakeAgent(script=[plain_msg('never reached')])
        reply = self.run_agent(agent, cancel=cancel, task='some task')
        self.assertNotIn('complete', reply.lower())
        self.assertEqual(self.statuses[-1], 'AGENT_STOPPED')
        # A cancelled task is not recorded as finished conversation history.
        self.assertEqual(agent.saved, [])
        self.assertEqual(agent.conversation_history, [])
        self.assertNotEqual(agent.last_spoken_response, 'never reached')


class ErrorHandlingTests(AgentControllerTestBase):
    def test_tool_error_fed_back_to_model(self):
        agent = FakeAgent(script=[
            msg_with_calls(tool_call('c1', 'broken_tool', '{}')),
            plain_msg('The tool failed, Master.'),
        ])
        self.tools.results['broken_tool'] = 'Error executing broken_tool: kaboom'
        reply = self.run_agent(agent)
        self.assertEqual(reply, 'The tool failed, Master.')
        tool_message = [m for m in agent.llm_calls[1] if m['role'] == 'tool'][0]
        self.assertEqual(tool_message['content'], 'Error executing broken_tool: kaboom')

    def test_llm_failure_reported_not_crashing(self):
        def boom(messages, **kwargs):
            raise RuntimeError('connection lost')

        agent = FakeAgent()
        agent._create_chat_completion = boom
        reply = self.run_agent(agent, task='do something')
        self.assertIn('Task failed, Master: connection lost', reply)
        self.assertEqual(self.statuses[-1], 'AGENT_FAILED')

    def test_raising_status_callback_does_not_break_the_run(self):
        def bad_status(status):
            raise RuntimeError('status listener broke')

        agent = FakeAgent(script=[plain_msg('Still fine, Master.')])
        self.controller.agent = agent
        reply = self.controller.run('do something', on_status=bad_status)
        self.assertEqual(reply, 'Still fine, Master.')


class StaleResultTests(unittest.TestCase):
    """Requirement: old task results must not overwrite a newer task."""

    def test_task_sequence_rejects_superseded_results(self):
        seq = TaskSequence()
        first = seq.next()
        self.assertTrue(seq.is_current(first))
        second = seq.next()  # newer task dispatched
        self.assertFalse(seq.is_current(first))
        self.assertTrue(seq.is_current(second))

    def test_task_sequence_accepts_only_latest_after_stop(self):
        seq = TaskSequence()
        running = seq.next()
        seq.next()  # stop handler invalidates the running task
        self.assertFalse(seq.is_current(running))
        replacement = seq.next()
        self.assertTrue(seq.is_current(replacement))

    def test_task_sequence_is_thread_safe(self):
        seq = TaskSequence()
        seen = []
        lock = threading.Lock()

        def worker():
            for _ in range(200):
                value = seq.next()
                with lock:
                    seen.append(value)

        threads = [threading.Thread(target=worker) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(seen), 800)
        self.assertEqual(sorted(seen), list(range(1, 801)))


class StatusFlowTests(AgentControllerTestBase):
    def test_status_lifecycle_for_successful_task(self):
        agent = FakeAgent(script=[
            msg_with_calls(tool_call('c1', 'get_datetime', '{}')),
            plain_msg('Done, Master.'),
        ])
        self.run_agent(agent)
        self.assertEqual(
            self.statuses,
            # Thinking once, waiting before each of the two LLM calls,
            # processing results after the executed tool, complete.
            ['AGENT_THINKING', 'AGENT_WAITING_MODEL', 'AGENT_PROCESSING_RESULTS',
             'AGENT_WAITING_MODEL', 'AGENT_COMPLETE'],
        )
        # Tool execution surfaced through the tool callback, as in direct replies.
        self.assertEqual(self.tool_status, ['get_datetime'])

    def test_no_status_after_cancel(self):
        cancel = threading.Event()
        agent = FakeAgent(script=[
            msg_with_calls(tool_call('c1', 'slow_tool', '{}')),
            plain_msg('never reached'),
        ])
        self.tools.results['slow_tool'] = lambda name, args: (
            cancel.set() or 'slow tool done'
        )
        reply = self.run_agent(agent, cancel=cancel)
        self.assertEqual(reply, 'Task stopped before completion, Master.')
        self.assertEqual(self.statuses[-1], 'AGENT_STOPPED')
        self.assertNotIn('AGENT_COMPLETE', self.statuses)


class StreamingControllerTests(AgentControllerTestBase):
    def test_on_delta_and_cancel_event_forwarded_to_llm(self):
        agent = FakeAgent(script=[plain_msg('Done, Master.')])
        deltas = []
        sink = deltas.append
        cancel = threading.Event()
        self.controller.agent = agent
        self.controller.run('hi', on_status=self.statuses.append,
                            on_delta=sink, cancel_event=cancel)
        self.assertIs(agent.llm_kwargs[0]['on_delta'], sink)
        self.assertIs(agent.llm_kwargs[0]['cancel_event'], cancel)

    def test_cancel_mid_stream_discards_partial_reply(self):
        cancel = threading.Event()
        agent = FakeAgent()

        def _stream_and_cancel(messages, on_delta=None, cancel_event=None,
                               **kwargs):
            if on_delta:
                on_delta('partial te')
            cancel_event.set()
            return fake_llm_response(plain_msg('partial reply'))

        agent._create_chat_completion = _stream_and_cancel
        self.controller.agent = agent
        reply = self.controller.run('hi', on_status=self.statuses.append,
                                    on_delta=lambda piece: None,
                                    cancel_event=cancel)
        # The cancel that landed mid-stream discards the partial reply: it
        # is neither reported as complete nor written into the history.
        self.assertEqual(reply, 'Task stopped before completion, Master.')
        self.assertEqual(self.statuses[-1], 'AGENT_STOPPED')
        self.assertNotIn('AGENT_COMPLETE', self.statuses)
        self.assertEqual(self.tools.calls, [])
        self.assertEqual(agent.saved, [])
        self.assertEqual(agent.conversation_history, [])


class BudgetLoopTests(unittest.TestCase):
    """The real dispatcher budget must stop a model that is never satisfied."""

    def setUp(self):
        self.calls = []
        self.saved_tools = {}
        for name in ('search_web', 'read_url', 'get_datetime'):
            original = tool_registry._REGISTRY[name]
            self.saved_tools[name] = original
            tool_registry._REGISTRY[name] = tool_registry.Tool(
                name=name, schema=original.schema, fn=self._make(name))
        self.addCleanup(self._restore)
        begin_turn()
        self.statuses = []
        self.controller = AgentController(FakeAgent())

    def _make(self, name):
        def call(**kwargs):
            self.calls.append((name, kwargs))
            return f'{name} result {len(self.calls)}'
        return call

    def _restore(self):
        for name, tool in self.saved_tools.items():
            tool_registry._REGISTRY[name] = tool

    def _run(self, agent, task='vague question', max_iterations=4):
        self.controller.agent = agent
        return self.controller.run(
            task, on_status=self.statuses.append,
            max_iterations=max_iterations)

    def _stepper(self, name, key):
        state = {'n': 0}

        def respond(messages):
            if any(m.get('content') == FINAL_ANSWER_INSTRUCTION
                   for m in messages):
                return plain_msg('Answer from gathered information.')
            state['n'] += 1
            n = state['n']
            return msg_with_calls(tool_call(
                f'c{n}', name, json.dumps({key: f'variant {n}'})))
        return respond

    def test_search_loop_ends_with_a_real_answer_not_the_limit_message(self):
        agent = FakeAgent(default_response=self._stepper('search_web', 'query'))
        reply = self._run(agent)

        self.assertEqual(reply, 'Answer from gathered information.')
        self.assertEqual(len(self.calls), TOOL_TURN_LIMITS['search_web'])
        self.assertEqual(len(agent.llm_calls), 5)
        self.assertIsNone(agent.llm_kwargs[-1]['tools'])
        final_messages = agent.llm_calls[-1]
        self.assertEqual(final_messages[-1]['content'], FINAL_ANSWER_INSTRUCTION)
        tool_texts = [m['content'] for m in final_messages
                      if m['role'] == 'tool']
        self.assertEqual(tool_texts.count(TOOL_BUDGET_REFUSAL), 2)
        self.assertEqual(self.statuses[-1], 'AGENT_ITERATION_LIMIT')
        self.assertNotIn('iteration limit', reply)

    def test_read_loop_obeys_its_own_limit(self):
        agent = FakeAgent(default_response=self._stepper('read_url', 'url'))
        reply = self._run(agent)

        self.assertEqual(reply, 'Answer from gathered information.')
        self.assertEqual(len(self.calls), TOOL_TURN_LIMITS['read_url'])
        self.assertEqual(len(agent.llm_calls), 5)

    def test_unbudgeted_tool_runs_until_the_cap_then_final_call(self):
        agent = FakeAgent(default_response=self._stepper(
            'get_datetime', 'round'))
        reply = self._run(agent)

        self.assertEqual(reply, 'Answer from gathered information.')
        self.assertEqual(len(self.calls), 4)
        self.assertIsNone(agent.llm_kwargs[-1]['tools'])

    def test_final_call_failure_returns_the_calm_fallback(self):
        def respond(messages):
            if any(m.get('content') == FINAL_ANSWER_INSTRUCTION
                   for m in messages):
                raise ProviderError(
                    'model down', provider='fake', kind='server')
            return msg_with_calls(
                tool_call('c1', 'search_web', '{"query": "one"}'))

        reply = self._run(FakeAgent(default_response=respond), max_iterations=2)

        self.assertIn('iteration limit of 2', reply)
        self.assertEqual(self.statuses[-1], 'AGENT_ITERATION_LIMIT')

    def test_empty_final_answer_returns_the_calm_fallback(self):
        def respond(messages):
            if any(m.get('content') == FINAL_ANSWER_INSTRUCTION
                   for m in messages):
                return plain_msg('')
            return msg_with_calls(
                tool_call('c1', 'search_web', '{"query": "one"}'))

        reply = self._run(FakeAgent(default_response=respond), max_iterations=2)

        self.assertIn('iteration limit of 2', reply)

    def test_wrap_up_nudge_is_sent_once_and_never_saved(self):
        agent = FakeAgent(default_response=self._stepper(
            'get_datetime', 'round'))
        self._run(agent, max_iterations=4)

        nudged = [call for call in agent.llm_calls
                  if call[-1].get('content') == WRAP_UP_INSTRUCTION]
        self.assertEqual(len(nudged), 1)
        self.assertNotIn(WRAP_UP_INSTRUCTION,
                         [content for _role, content in agent.saved])
        self.assertNotIn(WRAP_UP_INSTRUCTION,
                         [m.get('content') for m in agent.conversation_history])

    def test_no_wrap_up_nudge_when_the_task_ends_early(self):
        agent = FakeAgent(script=[plain_msg('Done, Master.')])
        self._run(agent, max_iterations=4)

        self.assertNotIn(WRAP_UP_INSTRUCTION, agent.llm_calls[0][-1].get(
            'content', ''))

    def test_budgets_reset_at_the_start_of_each_user_turn(self):
        for _turn in range(2):
            agent = FakeAgent(default_response=self._stepper(
                'search_web', 'query'))
            self._run(agent, max_iterations=3)

        self.assertEqual(len(self.calls), 2 * TOOL_TURN_LIMITS['search_web'])

    def test_concurrent_calls_never_exceed_the_limit(self):
        begin_turn()
        results = []
        lock = threading.Lock()

        def worker(index):
            out = tool_registry.execute_tool(
                'search_web', {'query': f'different {index}'})
            with lock:
                results.append(out)

        threads = [threading.Thread(target=worker, args=(i,))
                   for i in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        limit = TOOL_TURN_LIMITS['search_web']
        self.assertEqual(len(self.calls), limit)
        self.assertEqual(results.count(TOOL_BUDGET_REFUSAL), 8 - limit)

    def test_budget_refusal_is_plain_and_leaks_nothing(self):
        self.assertEqual(
            TOOL_BUDGET_REFUSAL,
            'Tool budget used for this question. Stop calling tools and answer '
            'now from what you already have.')
        self.assertNotIn('http', TOOL_BUDGET_REFUSAL)
        self.assertNotIn('key', TOOL_BUDGET_REFUSAL.lower())


class ArgumentNormalizationTests(AgentControllerTestBase):
    def test_case_whitespace_and_trailing_punctuation_count_as_identical(self):
        first = msg_with_calls(
            tool_call('c1', 'search_web', '{"query": "Example  Topic"}'))
        variant = msg_with_calls(
            tool_call('c2', 'search_web', '{"query": " example topic. "}'))
        agent = FakeAgent(script=[first, variant, plain_msg('Done, Master.')])

        reply = self.run_agent(agent)

        self.assertEqual(reply, 'Done, Master.')
        self.assertEqual(len(self.tools.calls), 1)

    def test_reordered_arguments_are_still_identical(self):
        first = msg_with_calls(
            tool_call('c1', 'search_web',
                      '{"query": "example topic", "recent": true}'))
        variant = msg_with_calls(
            tool_call('c2', 'search_web',
                      '{"recent": true, "query": "EXAMPLE topic"}'))
        agent = FakeAgent(script=[first, variant, plain_msg('Done, Master.')])

        self.run_agent(agent)

        self.assertEqual(len(self.tools.calls), 1)


class LiveGateNoticeTests(AgentControllerTestBase):
    """The approval mode is stated at the end of every request, not in the header."""

    def test_notice_is_sent_immediately_before_the_user_turn(self):
        agent = FakeAgent(script=[plain_msg('On it, Master.')])
        with mock.patch('s1lf1.config.load_config',
                        return_value={'approval_mode': 'allow'}):
            self.run_agent(agent, 'run ipconfig')

        sent = agent.llm_calls[0]
        self.assertEqual(sent[-1], {'role': 'user', 'content': 'run ipconfig'})
        self.assertEqual(sent[-2]['role'], 'system')
        self.assertIn('approval mode is ALLOW.', sent[-2]['content'])
        self.assertIn('stale', sent[-2]['content'])

    def test_notice_is_rebuilt_for_each_turn(self):
        agent = FakeAgent(script=[plain_msg('First, Master.'),
                                  plain_msg('Second, Master.')])
        with mock.patch('s1lf1.config.load_config',
                        return_value={'approval_mode': 'deny'}):
            self.run_agent(agent, 'kill notepad')
        with mock.patch('s1lf1.config.load_config',
                        return_value={'approval_mode': 'ask'}):
            self.run_agent(agent, 'kill notepad')

        first, second = agent.llm_calls
        self.assertIn('approval mode is DENY.', first[-2]['content'])
        self.assertIn('approval mode is ASK.', second[-2]['content'])
        # The newer notice sits after the older turn, closest to the model.
        self.assertEqual(second[-2]['role'], 'system')
        self.assertEqual(second[-1], {'role': 'user', 'content': 'kill notepad'})

    def test_notice_is_not_persisted_in_conversation_history(self):
        agent = FakeAgent(script=[plain_msg('Done, Master.')])
        self.run_agent(agent, 'hello')

        roles = [m['role'] for m in agent.conversation_history]
        self.assertEqual(roles, ['user', 'assistant'])


if __name__ == '__main__':
    unittest.main()
