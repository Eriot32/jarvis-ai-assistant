"""Tests for JarvisAgent wiring onto the provider abstraction.

Covers the approved M2.1 contract at the agent gateway:
- _create_chat_completion returns canonical LLMResponse via provider.complete
- ONLY classified context-length errors are retried (once, trimmed history);
  auth/rate-limit/connection/server errors propagate immediately, original
  error preserved when a retry itself fails
- malformed provider responses raise before reaching the conversation loop
- provider + key resolution (explicit key, then per-provider secure store)
- no default provider: missing pieces leave the agent unconfigured
"""

import threading
import unittest
from unittest import mock

from jarvis.agent import TOOL_RESULT_HISTORY_LIMIT, JarvisAgent
from jarvis.llm.base import LLMResponse, ProviderError, ToolCall, Usage
from jarvis.llm.credentials import CredentialStoreError
from jarvis.llm.manager import PROVIDER_REGISTRY, ProviderNotConfigured
from jarvis.agent_controller import AgentController


def llm_response(text=None, tool_calls=(), status='ok', finish='stop', provider='openai'):
    return LLMResponse(
        text=text,
        tool_calls=list(tool_calls),
        finish_reason=finish,
        raw_finish_reason=finish,
        status=status,
        usage=Usage(input_tokens=1, output_tokens=1, total_tokens=2),
        provider=provider,
        model='test-model',
    )


class FakeProvider:
    """Scripted provider adapter recording complete() calls.

    errors (optional): per-call exceptions, popped before each script item;
    once exhausted, calls fall through to the script / error fallback.
    """

    def __init__(self, script=None, error=None, errors=None):
        self.script = list(script or [])
        self.error = error
        self.errors = list(errors or [])
        self.calls = []

    def complete(self, messages, tools=None, tool_choice='auto'):
        self.calls.append([dict(m) for m in messages])
        if self.errors:
            raise self.errors.pop(0)
        if self.error is not None:
            raise self.error
        return self.script.pop(0)

    def capabilities(self):
        return mock.Mock(tool_calling_for_model=lambda model: True)


class ProviderBuildTest(unittest.TestCase):
    """Provider + key resolution at construction time."""

    def test_generation_settings_reach_the_adapter(self):
        """The agent must build adapters with the configured budget.

        Constructing ``provider_cls(...)`` directly would silently fall back
        to the adapter's small default cap and cut long answers short.
        """
        agent = JarvisAgent(
            api_key='sk-test', base_url='https://api.openai.com/v1',
            model='test-model', provider='openai',
            output_cap=12345,
            extra_body={'chat_template_kwargs': {'enable_thinking': True}},
        )
        self.assertEqual(agent._provider.output_cap, 12345)
        self.assertEqual(
            agent._provider.extra_body,
            {'chat_template_kwargs': {'enable_thinking': True}},
        )

    def test_reconfigure_updates_generation_settings(self):
        agent = JarvisAgent(
            api_key='sk-test', base_url='https://api.openai.com/v1',
            model='test-model', provider='openai',
        )
        agent.reconfigure(
            model='other-model', output_cap=999, extra_body={'x': 1},
        )
        self.assertEqual(agent._provider.output_cap, 999)
        self.assertEqual(agent._provider.extra_body, {'x': 1})

    def test_explicit_key_builds_provider_without_store(self):
        agent = JarvisAgent(
            api_key='sk-test', base_url='https://api.openai.com/v1',
            model='test-model', provider='openai',
        )
        self.assertTrue(agent.configured)
        self.assertIsInstance(agent._provider, PROVIDER_REGISTRY['openai'])
        self.assertEqual(agent._provider.api_key, 'sk-test')

    def test_key_from_secure_store_when_no_explicit_key(self):
        store = mock.Mock()
        store.get_key.return_value = 'stored-key'
        agent = JarvisAgent(
            api_key='', base_url='', model='test-model',
            provider='groq', credential_store=store,
        )
        self.assertTrue(agent.configured)
        self.assertEqual(agent._provider.api_key, 'stored-key')
        store.get_key.assert_called_with('groq')

    def test_no_provider_id_means_unconfigured(self):
        """No default provider: legacy construction without one is a setup state."""
        agent = JarvisAgent(
            api_key='sk-test', base_url='https://api.openai.com/v1',
            model='test-model',
        )
        self.assertFalse(agent.configured)
        self.assertIsNone(agent._provider)

    def test_unknown_provider_id_means_unconfigured(self):
        agent = JarvisAgent(
            api_key='sk-test', base_url='', model='m', provider='hal-9000',
        )
        self.assertFalse(agent.configured)

    def test_missing_model_means_unconfigured(self):
        agent = JarvisAgent(
            api_key='sk-test', base_url='', model='', provider='openai',
        )
        self.assertFalse(agent.configured)

    def test_missing_key_everywhere_means_unconfigured(self):
        store = mock.Mock()
        store.get_key.return_value = None
        agent = JarvisAgent(
            api_key='', base_url='', model='m', provider='openai',
            credential_store=store,
        )
        self.assertFalse(agent.configured)

    def test_broken_secure_storage_is_not_a_crash(self):
        store = mock.Mock()
        store.get_key.side_effect = CredentialStoreError('secure storage unavailable')
        agent = JarvisAgent(
            api_key='', base_url='', model='m', provider='openai',
            credential_store=store,
        )
        self.assertFalse(agent.configured)

    def test_reconfigure_rebuilds_provider(self):
        agent = JarvisAgent(
            api_key='', base_url='', model='m', provider='openai',
            credential_store=mock.Mock(get_key=mock.Mock(return_value=None)),
        )
        self.assertFalse(agent.configured)
        agent.reconfigure(
            'sk-new-key', 'https://api.openai.com/v1', 'test-model', provider='openai'
        )
        self.assertTrue(agent.configured)
        self.assertEqual(agent._provider.api_key, 'sk-new-key')


class RetryClassificationTest(unittest.TestCase):
    """Only context-length errors retry; everything else propagates."""

    def setUp(self):
        self.agent = JarvisAgent(
            api_key='sk-test', base_url='', model='test-model', provider='openai'
        )
        self.messages = [
            {'role': 'system', 'content': 'sys'},
            {'role': 'user', 'content': 'old question'},
            {'role': 'assistant', 'content': 'old answer'},
            {'role': 'user', 'content': 'new question'},
        ]

    def _wire(self, provider):
        self.agent._provider = provider

    def test_context_length_is_retried_once_with_trimmed_history(self):
        provider = FakeProvider(
            script=[llm_response('recovered')],
            errors=[ProviderError('prompt is too long', provider='openai', kind='context_length')],
        )
        self._wire(provider)

        response = self.agent._create_chat_completion(self.messages)

        self.assertEqual(response.text, 'recovered')
        self.assertEqual(len(provider.calls), 2)
        retry_messages = provider.calls[1]
        self.assertEqual(
            [m['role'] for m in retry_messages], ['system', 'user']
        )
        self.assertEqual(retry_messages[1]['content'], 'new question')

    def test_context_retry_keeps_the_tool_result_for_the_current_turn(self):
        messages = [
            {'role': 'system', 'content': 'sys'},
            {'role': 'user', 'content': 'old question'},
            {'role': 'assistant', 'content': 'old answer'},
            {'role': 'user', 'content': 'search this'},
            {'role': 'assistant', 'content': None, 'tool_calls': [{
                'id': 'c1', 'type': 'function',
                'function': {'name': 'search_web', 'arguments': '{}'},
            }]},
            {'role': 'tool', 'tool_call_id': 'c1',
             'content': 'Web search result text'},
        ]
        provider = FakeProvider(
            script=[llm_response('answer from results')],
            errors=[ProviderError(
                'prompt is too long', provider='openai', kind='context_length')],
        )
        self._wire(provider)

        response = self.agent._create_chat_completion(messages)

        self.assertEqual(response.text, 'answer from results')
        self.assertEqual(len(provider.calls), 2)
        retry_messages = provider.calls[1]
        self.assertEqual(
            [m['role'] for m in retry_messages],
            ['system', 'user', 'assistant', 'tool'],
        )
        self.assertEqual(retry_messages[-1]['content'], 'Web search result text')

    def test_retry_failure_preserves_original_error(self):
        original = ProviderError('too long', provider='openai', kind='context_length')
        provider = FakeProvider(
            errors=[
                original,
                ProviderError('still too long', provider='openai', kind='context_length'),
            ]
        )
        self._wire(provider)

        with self.assertRaises(ProviderError) as ctx:
            self.agent._create_chat_completion(self.messages)
        self.assertIs(ctx.exception, original)
        self.assertEqual(len(provider.calls), 2)

    def test_auth_error_is_never_retried(self):
        provider = FakeProvider(
            error=ProviderError('bad key', provider='openai', kind='auth')
        )
        self._wire(provider)
        with self.assertRaises(ProviderError):
            self.agent._create_chat_completion(self.messages)
        self.assertEqual(len(provider.calls), 1)

    def test_rate_limit_error_is_never_retried(self):
        provider = FakeProvider(
            error=ProviderError('slow down', provider='openai', kind='rate_limit')
        )
        self._wire(provider)
        with self.assertRaises(ProviderError):
            self.agent._create_chat_completion(self.messages)
        self.assertEqual(len(provider.calls), 1)

    def test_connection_error_is_never_retried(self):
        provider = FakeProvider(
            error=ProviderError('down', provider='openai', kind='connection')
        )
        self._wire(provider)
        with self.assertRaises(ProviderError):
            self.agent._create_chat_completion(self.messages)
        self.assertEqual(len(provider.calls), 1)

    def test_server_error_is_never_retried(self):
        provider = FakeProvider(
            error=ProviderError('boom', provider='openai', kind='server')
        )
        self._wire(provider)
        with self.assertRaises(ProviderError):
            self.agent._create_chat_completion(self.messages)
        self.assertEqual(len(provider.calls), 1)

    def test_context_length_with_nothing_to_trim_is_not_retried(self):
        provider = FakeProvider(
            error=ProviderError('too long', provider='openai', kind='context_length')
        )
        self._wire(provider)
        with self.assertRaises(ProviderError):
            self.agent._create_chat_completion(
                [{'role': 'system', 'content': 'sys'}, {'role': 'user', 'content': 'q'}]
            )
        self.assertEqual(len(provider.calls), 1)


class UnconfiguredGatewayTest(unittest.TestCase):
    def test_request_without_provider_raises_setup_error(self):
        agent = JarvisAgent(
            api_key='sk-test', base_url='', model='test-model',
        )
        with self.assertRaises(ProviderNotConfigured):
            agent._create_chat_completion([{'role': 'user', 'content': 'hi'}])


class MalformedGatewayTest(unittest.TestCase):
    def test_malformed_response_raises_provider_error(self):
        agent = JarvisAgent(
            api_key='sk-test', base_url='', model='test-model', provider='openai'
        )
        agent._provider = FakeProvider(script=[llm_response(status='malformed')])
        with self.assertRaises(ProviderError) as ctx:
            agent._create_chat_completion([{'role': 'user', 'content': 'hi'}])
        self.assertEqual(ctx.exception.kind, 'malformed_response')


class CanonicalFlowTest(unittest.TestCase):
    """The unified run() consumes only canonical LLMResponse fields."""

    def setUp(self):
        self.agent = JarvisAgent(
            api_key='sk-test', base_url='', model='test-model', provider='openai'
        )
        self.agent._save_message = lambda *a, **k: None
        self.controller = AgentController(self.agent)

    def test_text_reply_flows_to_chat(self):
        self.agent._provider = FakeProvider(script=[llm_response('All done, Master.')])
        reply = self.controller.run('hello')
        self.assertEqual(reply, 'All done, Master.')
        self.assertEqual(self.agent.last_spoken_response, 'All done, Master.')

    def test_empty_text_gets_polite_fallback(self):
        self.agent._provider = FakeProvider(script=[llm_response(None)])
        reply = self.controller.run('hello')
        self.assertEqual(reply, 'Task complete, Master.')

    def test_empty_text_after_tool_failure_never_reports_task_complete(self):
        from unittest.mock import patch
        self.agent._provider = FakeProvider(script=[
            llm_response(None, tool_calls=[ToolCall(id='call-1', name='write_file', arguments='{"path": "missing.txt", "content": "x"}')]),
            llm_response(None),
        ])
        with patch('jarvis.agent_controller.execute_tool', return_value='FAILED: could not write file'):
            reply = self.controller.run('save file')
        self.assertNotIn('Task complete', reply)
        self.assertIn('could not complete', reply.lower())
        self.assertIn('FAILED:', reply)

    def test_provider_rate_limit_error_never_reports_task_complete(self):
        from jarvis.llm.base import ProviderError
        statuses = []

        class RateLimitProvider(FakeProvider):
            def complete(self, messages, tools=None, tool_choice='auto'):
                raise ProviderError(
                    'Error code: 429 - Rate limit exceeded: free-models-per-day',
                    provider='openrouter',
                    kind='rate_limit',
                )

        self.agent._provider = RateLimitProvider(script=[])
        reply = self.controller.run('write_file report.txt', on_status=statuses.append)
        self.assertNotIn('Task complete', reply)
        self.assertIn('429', reply)
        self.assertIn('AGENT_FAILED', statuses)

    def test_empty_response_on_explicit_write_request_never_reports_task_complete(self):
        statuses = []
        self.agent._provider = FakeProvider(script=[llm_response(None)])
        reply = self.controller.run(
            'Save it as Phase5_Regression_Report.txt in C:\\Users\\surya\\OneDrive\\Documents\\JarvisWorkspace',
            on_status=statuses.append,
        )
        self.assertNotIn('Task complete', reply)
        self.assertIn('no file write tool succeeded', reply.lower())
        self.assertIn('AGENT_FAILED', statuses)

    def test_no_tool_call_on_explicit_write_request_fails_even_with_text(self):
        statuses = []
        self.agent._provider = FakeProvider(script=[llm_response('I saved the file for you, Master.')])
        reply = self.controller.run(
            'Execute write_file and read_file to save Phase5_Regression_Report.txt',
            on_status=statuses.append,
        )
        self.assertNotIn('Task complete', reply)
        self.assertIn('no file write tool succeeded', reply.lower())
        self.assertIn('AGENT_FAILED', statuses)

    def test_tool_calls_round_trip(self):
        seen = []

        def on_tool(name, args):
            seen.append((name, args))

        self.agent._provider = FakeProvider(script=[
            llm_response(
                None,
                tool_calls=[ToolCall(id='call-1', name='system_info', arguments='{}')],
                finish='tool_calls',
            ),
            llm_response('Here is the status, Master.'),
        ])
        with mock.patch('jarvis.agent_controller.execute_tool', return_value='cpu 4%'):
            reply = self.controller.run('system status', on_tool_callback=on_tool)

        self.assertEqual(reply, 'Here is the status, Master.')
        self.assertEqual(seen, [('system_info', {})])

    def test_malformed_becomes_visible_error_feedback(self):
        self.agent._provider = FakeProvider(
            script=[llm_response(status='malformed', finish='other')]
        )
        reply = self.controller.run('hello')
        self.assertIn('Master', reply)
        self.assertTrue(reply)


class ConnectionProbeTest(unittest.TestCase):
    """The settings-modal probe must not spend tokens on Gemini."""

    class FakeProvider:
        instances = []

        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.probed = False
            self.completed = False
            self.instances.append(self)

        def test_connection(self):
            self.probed = True
            return True, 'Connection OK (2 text models available).'

        def complete(self, *args, **kwargs):
            self.completed = True
            return None

    def setUp(self):
        self.FakeProvider.instances = []

    def test_gemini_probe_uses_milliseconds_and_discovery(self):
        agent = JarvisAgent(
            api_key='g-key', base_url='', model='gemini-3-pro', provider='gemini')
        with mock.patch.dict(
                'jarvis.agent.PROVIDER_REGISTRY',
                {'gemini': self.FakeProvider}):
            ok, message = agent.test_connection(
                api_key='g-key', model='gemini-3-pro', provider='gemini')
        self.assertTrue(ok)
        self.assertIn('2 text models', message)
        probe = self.FakeProvider.instances[-1]
        self.assertTrue(probe.probed)
        self.assertFalse(probe.completed)
        self.assertEqual(probe.kwargs['timeout_ms'], 12_000)
        self.assertEqual(probe.kwargs['max_retries'], 0)
        self.assertNotIn('timeout', probe.kwargs)

    def test_openai_family_probe_still_uses_a_short_ping(self):
        agent = JarvisAgent(
            api_key='sk-test', base_url='', model='gpt-test', provider='openai')
        with mock.patch.dict(
                'jarvis.agent.PROVIDER_REGISTRY',
                {'openai': self.FakeProvider}):
            ok, message = agent.test_connection(
                api_key='sk-test', model='gpt-test', provider='openai')
        self.assertTrue(ok)
        self.assertEqual(message, 'Connection OK (gpt-test).')
        probe = self.FakeProvider.instances[-1]
        self.assertTrue(probe.completed)
        self.assertFalse(probe.probed)
        self.assertEqual(probe.kwargs['timeout'], 12.0)
        self.assertEqual(probe.kwargs['max_retries'], 0)


class ModelPickerProbeTest(unittest.TestCase):
    """The settings model picker has two independent probe stages."""

    class FakeProvider:
        instances = []

        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.discovered = False
            self.model_tested = False
            self.completed = False
            self.instances.append(self)

        def discover_models(self):
            self.discovered = True
            return True, 'Connection OK (2 text models available).', [
                {'id': 'gemini-3-pro', 'name': 'Gemini 3 Pro'},
                {'id': 'gemini-3-flash', 'name': 'Gemini 3 Flash'},
            ]

        def test_model(self):
            self.model_tested = True
            return True, f'{self.kwargs.get("model")} can generate content.'

        def test_connection(self):
            return True, 'Connection OK (2 text models available).'

        def complete(self, *args, **kwargs):
            self.completed = True

    def setUp(self):
        self.FakeProvider.instances = []

    def _agent(self, model=''):
        return JarvisAgent(
            api_key='g-key', base_url='', model=model, provider='gemini')

    def test_gemini_fetch_models_only_discovers(self):
        with mock.patch.dict(
                'jarvis.agent.PROVIDER_REGISTRY',
                {'gemini': self.FakeProvider}):
            ok, message, models = self._agent().fetch_models(
                api_key='g-key', provider='gemini')
        self.assertTrue(ok)
        self.assertIn('2 text models', message)
        self.assertEqual([model['id'] for model in models],
                         ['gemini-3-pro', 'gemini-3-flash'])
        probe = self.FakeProvider.instances[-1]
        self.assertTrue(probe.discovered)
        self.assertFalse(probe.model_tested)
        self.assertFalse(probe.completed)
        self.assertEqual(probe.kwargs['timeout_ms'], 12_000)
        self.assertEqual(probe.kwargs['max_retries'], 0)
        self.assertNotIn('timeout', probe.kwargs)

    def test_fetch_models_requires_a_key(self):
        ok, message, models = self._agent().fetch_models(
            api_key='', provider='gemini')
        self.assertFalse(ok)
        self.assertIn('API key', message)
        self.assertEqual(models, [])

    def test_fetch_models_is_gemini_only(self):
        ok, message, models = self._agent().fetch_models(
            api_key='sk-test', provider='openai')
        self.assertFalse(ok)
        self.assertIn('Google Gemini', message)
        self.assertEqual(models, [])
        self.assertEqual(self.FakeProvider.instances, [])

    def test_test_model_uses_the_selected_model(self):
        with mock.patch.dict(
                'jarvis.agent.PROVIDER_REGISTRY',
                {'gemini': self.FakeProvider}):
            ok, message = self._agent().test_model(
                'gemini-3-flash', api_key='g-key', provider='gemini')
        self.assertTrue(ok)
        self.assertIn('gemini-3-flash', message)
        probe = self.FakeProvider.instances[-1]
        self.assertTrue(probe.model_tested)
        self.assertFalse(probe.discovered)
        self.assertFalse(probe.completed)
        self.assertEqual(probe.kwargs['model'], 'gemini-3-flash')
        # Validation must match how chat runs it: provider default timeout
        # and retries, not the fail-fast discovery probe budget.
        self.assertNotIn('timeout_ms', probe.kwargs)
        self.assertNotIn('max_retries', probe.kwargs)

    def test_test_model_requires_a_model_id(self):
        ok, message = self._agent().test_model(
            '', api_key='g-key', provider='gemini')
        self.assertFalse(ok)
        self.assertIn('model', message.lower())

    def test_test_model_is_gemini_only(self):
        ok, message = self._agent().test_model(
            'gpt-test', api_key='sk-test', provider='openai')
        self.assertFalse(ok)
        self.assertIn('Google Gemini', message)


class HistoryCompactionTests(unittest.TestCase):
    """Tool results from completed turns stop being resent in full."""

    def setUp(self):
        self.agent = JarvisAgent(
            api_key='sk-test', base_url='', model='test-model', provider='openai'
        )
        self.agent.memory = mock.Mock()
        self.long_result = 'x' * (TOOL_RESULT_HISTORY_LIMIT * 3)

    def _completed_turn(self):
        return [
            {'role': 'user', 'content': 'old question'},
            {'role': 'assistant', 'content': None, 'tool_calls': [{
                'id': 'c1', 'type': 'function',
                'function': {'name': 'search_web', 'arguments': '{}'},
            }]},
            {'role': 'tool', 'tool_call_id': 'c1', 'content': self.long_result},
            {'role': 'assistant', 'content': 'old answer'},
        ]

    def test_earlier_tool_results_are_clipped_with_a_marker(self):
        self.agent.conversation_history = self._completed_turn()

        self.agent._compact_tool_history()

        self.assertEqual(
            self.agent.conversation_history[2]['content'],
            self.long_result[:TOOL_RESULT_HISTORY_LIMIT] + ' [trimmed]',
        )
        self.assertEqual(
            [m['role'] for m in self.agent.conversation_history],
            ['user', 'assistant', 'tool', 'assistant'],
        )

    def test_short_tool_results_are_left_alone(self):
        history = self._completed_turn()
        history[2]['content'] = 'brief result'
        self.agent.conversation_history = history

        self.agent._compact_tool_history()

        self.assertEqual(
            self.agent.conversation_history[2]['content'], 'brief result')

    def test_tool_call_pairing_survives_compaction(self):
        self.agent.conversation_history = self._completed_turn()

        self.agent._compact_tool_history()

        self.assertEqual(
            self.agent.conversation_history[1]['tool_calls'][0]['id'],
            self.agent.conversation_history[2]['tool_call_id'],
        )

    def test_the_current_turn_result_is_never_clipped(self):
        # The controller compacts first, then records the fresh turn.
        self.agent.conversation_history = self._completed_turn()
        self.agent._compact_tool_history()

        current = {'role': 'tool', 'tool_call_id': 'c2', 'content': self.long_result}
        self.agent.conversation_history.append(current)

        self.assertEqual(current['content'], self.long_result)

    def test_persistent_memory_is_not_rewritten(self):
        self.agent.conversation_history = self._completed_turn()

        self.agent._compact_tool_history()

        self.assertEqual(self.agent.memory.mock_calls, [])

    def test_trim_history_still_drops_an_orphaned_tool_message(self):
        self.agent.conversation_history = [
            {'role': 'tool', 'tool_call_id': 'c1', 'content': self.long_result},
            {'role': 'user', 'content': 'new question'},
        ]

        self.agent._trim_history()

        self.assertEqual(
            [m['role'] for m in self.agent.conversation_history], ['user'])


if __name__ == '__main__':
    unittest.main()
