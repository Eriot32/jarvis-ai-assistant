"""Unit tests for the OpenAI-family provider adapters.

Covers openai, groq, and openrouter: shared pass-through serialization,
response canonicalization, finish-reason mapping, per-adapter output-cap
parameter, and error classification. All HTTP/SDK clients are faked.
"""
import types
import unittest

import openai
import httpx2

from jarvis.llm.providers import openai_compat as oc
from jarvis.llm.providers.groq import GroqProvider
from jarvis.llm.providers.openai import OpenAIProvider
from jarvis.llm.providers.openrouter import OpenRouterProvider
from jarvis.llm.base import LLMResponse, ProviderError

TOOLS_SCHEMA = [
    {'type': 'function', 'function': {
        'name': 'open_application',
        'description': 'Open an app',
        'parameters': {'type': 'object', 'properties': {'app_name': {'type': 'string'}}},
    }},
]


def fake_completion(finish_reason='stop', content='Hi, Master.', tool_calls=None,
                    usage=None, model='gpt-test'):
    message = types.SimpleNamespace(content=content, tool_calls=tool_calls)
    choice = types.SimpleNamespace(message=message, finish_reason=finish_reason)
    return types.SimpleNamespace(choices=[choice], usage=usage, model=model)


def fake_tool_call(id='call_1', name='open_application', arguments='{"app_name": "notepad"}'):
    return types.SimpleNamespace(id=id, function=types.SimpleNamespace(name=name, arguments=arguments))


class FamilyTestBase:
    """Plain mixin (NOT a TestCase): unittest must only collect concrete adapters."""
    def make_provider(self, **kwargs):
        raise NotImplementedError


class SerializationTest(FamilyTestBase):
    def test_serialize_tools_passthrough(self):
        provider = self.make_provider()
        self.assertEqual(provider.serialize_tools(TOOLS_SCHEMA), TOOLS_SCHEMA)

    def test_serialize_messages_passthrough(self):
        provider = self.make_provider()
        messages = [
            {'role': 'system', 'content': 'sys'},
            {'role': 'user', 'content': 'hi'},
            {'role': 'assistant', 'content': '', 'tool_calls': [
                {'id': 'c1', 'type': 'function',
                 'function': {'name': 'x', 'arguments': '{}'}}]},
            {'role': 'tool', 'tool_call_id': 'c1', 'content': 'done'},
        ]
        self.assertEqual(provider.serialize_messages(messages), messages)

    def test_parse_text_only_response(self):
        provider = self.make_provider()
        resp = provider.parse_response(fake_completion(usage=None))
        self.assertIsInstance(resp, LLMResponse)
        self.assertEqual(resp.text, 'Hi, Master.')
        self.assertEqual(resp.tool_calls, ())
        self.assertEqual(resp.finish_reason, 'stop')
        self.assertEqual(resp.raw_finish_reason, 'stop')
        self.assertEqual(resp.status, 'ok')
        self.assertIsNone(resp.usage)
        self.assertEqual(resp.model, 'gpt-test')

    def test_parse_tool_call_response(self):
        provider = self.make_provider()
        resp = provider.parse_response(
            fake_completion(finish_reason='tool_calls', content='',
                            tool_calls=[fake_tool_call()]))
        self.assertEqual(resp.finish_reason, 'tool_calls')
        self.assertEqual(len(resp.tool_calls), 1)
        call = resp.tool_calls[0]
        self.assertEqual(call.id, 'call_1')
        self.assertEqual(call.name, 'open_application')
        self.assertEqual(call.arguments, '{"app_name": "notepad"}')

    def test_finish_reason_mapping(self):
        provider = self.make_provider()
        for raw, expected in [
            ('stop', 'stop'), ('length', 'length'), ('tool_calls', 'tool_calls'),
            ('content_filter', 'other'), ('function_call', 'other'),
        ]:
            resp = provider.parse_response(fake_completion(finish_reason=raw))
            self.assertEqual(resp.finish_reason, expected, raw)
            self.assertEqual(resp.raw_finish_reason, raw)

    def test_parse_usage_mapping(self):
        provider = self.make_provider()
        usage = types.SimpleNamespace(prompt_tokens=210, completion_tokens=18, total_tokens=228)
        resp = provider.parse_response(fake_completion(usage=usage))
        self.assertEqual(resp.usage.input_tokens, 210)
        self.assertEqual(resp.usage.output_tokens, 18)
        self.assertEqual(resp.usage.total_tokens, 228)

    def test_parse_empty_response(self):
        provider = self.make_provider()
        resp = provider.parse_response(fake_completion(content=''))
        self.assertEqual(resp.status, 'empty')
        self.assertEqual(resp.text, '')


class RequestBuildingTest(FamilyTestBase):
    def test_request_uses_adapter_specific_cap_and_settings(self):
        provider = self.make_provider()
        seen = {}

        def fake_create(**kwargs):
            seen.update(kwargs)
            return fake_completion()

        provider._client = types.SimpleNamespace(
            chat=types.SimpleNamespace(completions=types.SimpleNamespace(create=fake_create)))
        provider.complete([{'role': 'user', 'content': 'hi'}], TOOLS_SCHEMA)

        self.assertEqual(seen['model'], provider.model)
        self.assertEqual(seen['temperature'], 0.35)
        self.assertEqual(seen['tool_choice'], 'auto')
        self.assertEqual(seen['tools'], TOOLS_SCHEMA)
        self.assertIsNone(seen.get('messages')[0].get('name'))
        cap_param = self.CAP_PARAM
        self.assertEqual(seen[cap_param], 500)
        other = 'max_tokens' if cap_param == 'max_completion_tokens' else 'max_completion_tokens'
        self.assertNotIn(other, seen)

    def test_the_exact_request_payload_is_logged(self):
        provider = self.make_provider()
        sent = {}

        def fake_create(**kwargs):
            sent.update(kwargs)
            return fake_completion()

        provider._client = types.SimpleNamespace(
            chat=types.SimpleNamespace(completions=types.SimpleNamespace(create=fake_create)))
        with self.assertLogs('jarvis.llm.request', level='INFO') as captured:
            provider.complete([{'role': 'user', 'content': 'hi'}], TOOLS_SCHEMA)

        record = captured.records[0]
        self.assertEqual(record.jarvis_event, 'llm.request')
        self.assertEqual(record.jarvis_fields['payload'], sent)
        self.assertEqual(record.jarvis_fields['provider'], provider.PROVIDER_ID)
        self.assertFalse(record.jarvis_fields['stream'])


class ErrorClassificationTest(FamilyTestBase):
    def _assert_kind(self, exc, expected_kind):
        provider = self.make_provider()
        with self.assertRaises(ProviderError) as ctx:
            provider.classify_exception(exc)
        self.assertEqual(ctx.exception.kind, expected_kind)
        self.assertEqual(ctx.exception.provider, self.PROVIDER_ID)

    def test_auth_error(self):
        self._assert_kind(
            openai.AuthenticationError('bad key',
                response=httpx2.Response(401, request=httpx2.Request('POST', 'https://x')),
                body=None),
            'auth')

    def test_rate_limit_error(self):
        self._assert_kind(
            openai.RateLimitError('slow down',
                response=httpx2.Response(429, request=httpx2.Request('POST', 'https://x')),
                body=None),
            'rate_limit')

    def test_connection_error(self):
        self._assert_kind(
            openai.APIConnectionError(request=httpx2.Request('POST', 'https://x')),
            'connection')

    def test_context_length_error_is_retryable(self):
        provider = self.make_provider()
        with self.assertRaises(ProviderError) as ctx:
            provider.classify_exception(openai.BadRequestError(
                'maximum context length exceeded',
                response=httpx2.Response(400, request=httpx2.Request('POST', 'https://x')),
                body=None))
        self.assertEqual(ctx.exception.kind, 'context_length')
        self.assertTrue(ctx.exception.retryable)

    def test_bad_request_non_context(self):
        self._assert_kind(
            openai.BadRequestError('bad param',
                response=httpx2.Response(400, request=httpx2.Request('POST', 'https://x')),
                body=None),
            'invalid_request')

    def test_server_error(self):
        self._assert_kind(
            openai.InternalServerError('boom',
                response=httpx2.Response(500, request=httpx2.Request('POST', 'https://x')),
                body=None),
            'server')

    def test_unknown_exception(self):
        self._assert_kind(ValueError('mystery'), 'unknown')

    def test_api_key_redacted_in_error(self):
        provider = self.make_provider()
        with self.assertRaises(ProviderError) as ctx:
            provider.classify_exception(openai.AuthenticationError(
                'invalid key sk-secret-99',
                response=httpx2.Response(401, request=httpx2.Request('POST', 'https://x')),
                body=None))
        self.assertNotIn('sk-secret-99', ctx.exception.user_message)


class OpenAIAdapterTest(SerializationTest, RequestBuildingTest, ErrorClassificationTest,
                        unittest.TestCase):
    PROVIDER_ID = 'openai'
    CAP_PARAM = 'max_completion_tokens'

    def make_provider(self, **kwargs):
        return OpenAIProvider(api_key='sk-secret-99', model='gpt-test', **kwargs)


class GroqAdapterTest(SerializationTest, RequestBuildingTest, ErrorClassificationTest,
                      unittest.TestCase):
    PROVIDER_ID = 'groq'
    CAP_PARAM = 'max_tokens'

    def make_provider(self, **kwargs):
        return GroqProvider(api_key='sk-secret-99', model='llama-test', **kwargs)


class OpenRouterAdapterTest(SerializationTest, RequestBuildingTest, ErrorClassificationTest,
                            unittest.TestCase):
    PROVIDER_ID = 'openrouter'
    CAP_PARAM = 'max_tokens'

    def make_provider(self, **kwargs):
        return OpenRouterProvider(api_key='sk-secret-99', model='vendor/model', **kwargs)

    def test_in_body_error_with_http_200_raises(self):
        provider = self.make_provider()
        raw = types.SimpleNamespace(
            error={'message': 'insufficient credits', 'code': 402},
            choices=None, usage=None, model='vendor/model',
        )
        with self.assertRaises(ProviderError) as ctx:
            provider.parse_response(raw)
        self.assertEqual(ctx.exception.kind, 'invalid_request')

    def test_capability_unknown_on_discovery_failure(self):
        provider = self.make_provider()
        # no network in tests: discovery failure must yield UNKNOWN (None)
        provider._http_get_json = lambda url: (_ for _ in ()).throw(ConnectionError('offline'))
        self.assertIsNone(provider.tool_calling_for_model('vendor/model'))


if __name__ == '__main__':
    unittest.main()
