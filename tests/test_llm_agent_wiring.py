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

from jarvis.agent import JarvisAgent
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

    def complete(self, messages, tools=None):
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
        self.agent._try_safety_net = lambda *a, **k: None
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


if __name__ == '__main__':
    unittest.main()
