"""Unit tests for the canonical LLM contract (jarvis/llm/base.py).

Covers the Unified LLM Contract from the approved M2.1 architecture:
- LLMResponse / ToolCall / Usage validation and normalization
- ProviderError classification and API-key redaction
"""
import json
import unittest

from jarvis.llm.base import (
    LLMResponse,
    ProviderError,
    ToolCall,
    Usage,
)


class ToolCallValidationTest(unittest.TestCase):
    def test_accepts_valid_json_object_arguments(self):
        call = ToolCall(id='call_1', name='open_application', arguments='{"app_name": "notepad"}')
        self.assertEqual(call.name, 'open_application')

    def test_rejects_non_json_arguments(self):
        with self.assertRaises(ProviderError) as ctx:
            ToolCall(id='call_1', name='x', arguments='not json')
        self.assertEqual(ctx.exception.kind, 'malformed_response')

    def test_rejects_non_object_json_arguments(self):
        # arguments must be a JSON *object*; arrays/strings are malformed
        with self.assertRaises(ProviderError):
            ToolCall(id='call_1', name='x', arguments='[1, 2]')

    def test_rejects_empty_id(self):
        with self.assertRaises(ProviderError):
            ToolCall(id='', name='x', arguments='{}')


class LLMResponseValidationTest(unittest.TestCase):
    def _resp(self, **overrides):
        fields = dict(
            text='',
            tool_calls=(),
            finish_reason='stop',
            raw_finish_reason='STOP',
            status='ok',
            usage=None,
            provider='openai',
            model='gpt-4o-mini',
        )
        fields.update(overrides)
        return LLMResponse(**fields)

    def test_minimal_text_response(self):
        resp = self._resp(text='Hello, Master.')
        self.assertEqual(resp.text, 'Hello, Master.')
        self.assertEqual(resp.tool_calls, ())
        self.assertIsNone(resp.usage)
        self.assertIsNone(resp.continuation)

    def test_rejects_unknown_finish_reason(self):
        with self.assertRaises(ProviderError):
            self._resp(finish_reason='banana')

    def test_accepts_all_normalized_finish_reasons(self):
        for reason in ('stop', 'length', 'tool_calls', 'other'):
            self._resp(finish_reason=reason)  # must not raise

    def test_rejects_unknown_status(self):
        with self.assertRaises(ProviderError):
            self._resp(status='weird')

    def test_accepts_documented_statuses(self):
        for status in ('ok', 'empty', 'malformed'):
            self._resp(status=status)  # must not raise

    def test_rejects_empty_provider_or_model(self):
        with self.assertRaises(ProviderError):
            self._resp(provider='')
        with self.assertRaises(ProviderError):
            self._resp(model='')

    def test_tool_calls_normalized_to_tuple(self):
        call = ToolCall(id='c1', name='system_info', arguments='{}')
        resp = self._resp(finish_reason='tool_calls', tool_calls=[call])
        self.assertEqual(resp.tool_calls, (call,))


class UsageTest(unittest.TestCase):
    def test_unknown_values_stay_none(self):
        usage = Usage()
        self.assertIsNone(usage.input_tokens)
        self.assertIsNone(usage.output_tokens)
        self.assertIsNone(usage.total_tokens)

    def test_partial_usage_preserved(self):
        usage = Usage(input_tokens=210, output_tokens=18)
        self.assertEqual(usage.input_tokens, 210)
        self.assertIsNone(usage.total_tokens)


class ProviderErrorTest(unittest.TestCase):
    def test_kind_is_preserved(self):
        err = ProviderError('boom', provider='openai', kind='rate_limit')
        self.assertEqual(err.kind, 'rate_limit')
        self.assertEqual(err.provider, 'openai')

    def test_rejects_unknown_kind(self):
        with self.assertRaises(ValueError):
            ProviderError('boom', provider='openai', kind='nonsense')

    def test_api_key_redacted_from_user_message(self):
        secret = 'sk-super-secret-123'
        err = ProviderError(
            f'401 rejected key {secret}', provider='openai', kind='auth', api_key=secret
        )
        self.assertNotIn(secret, err.user_message)
        self.assertIn('[redacted]', err.user_message)

    def test_message_redacted_too(self):
        secret = 'sk-abc123xyz'
        err = ProviderError(f'bad key {secret}', provider='gemini', kind='auth', api_key=secret)
        self.assertNotIn(secret, str(err))


if __name__ == '__main__':
    unittest.main()
