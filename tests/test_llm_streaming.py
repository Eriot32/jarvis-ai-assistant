"""Streaming LLM tests.

Covers the optional streaming path end to end:

- Provider level (OpenAI-compatible family): content deltas arrive in
  order, tool-call deltas accumulate by index into canonical ToolCalls,
  cancel mid-stream keeps partial text but carries no tool calls, stream
  errors classify into ProviderError, and an empty stream reports 'empty'.
- Agent gateway: providers without a streaming method (Gemini)
  keep the non-streaming fallback; streaming providers get the deltas and
  the cancel event forwarded; a stream failure falls back to complete()
  (the reply then arrives whole, never re-chunked).
- Controller: on_delta/cancel_event forwarding and the mid-stream cancel
  discard path are covered in test_agent_controller.py.

All LLM clients are fakes; no network access happens.
"""
import threading
import unittest
from types import SimpleNamespace

from jarvis.agent import JarvisAgent
from jarvis.llm.base import LLMResponse, ProviderError, ToolCall
from jarvis.llm.providers.openai_compat import OpenAICompatProvider


# ---------------------------------------------------------------------------
# Fake streaming client
# ---------------------------------------------------------------------------

def chunk(content=None, tool_calls=None, finish_reason=None, model='stream-model'):
    """One streaming chunk in the shape the openai SDK yields."""
    delta = SimpleNamespace(content=content, tool_calls=tool_calls)
    choice = SimpleNamespace(delta=delta, finish_reason=finish_reason)
    return SimpleNamespace(choices=[choice], model=model)


def tc_delta(index, call_id=None, name=None, arguments=None):
    """One tool-call delta fragment."""
    return SimpleNamespace(
        index=index, id=call_id,
        function=SimpleNamespace(name=name, arguments=arguments),
    )


class FakeStreamingProvider:
    """Duck-typed provider with an optional/raising streaming method."""

    def __init__(self, stream=True):
        self.complete_calls = []
        self.stream_calls = []
        self._stream = stream

    def complete(self, messages, tools=None, tool_choice='auto'):
        self.complete_calls.append(messages)
        return LLMResponse(
            text='recovered full reply', tool_calls=(),
            finish_reason='stop', raw_finish_reason='stop', status='ok',
            usage=None, provider='fake', model='fake-model',
        )

    def stream_complete(self, messages, tools=None, on_delta=None, cancel_event=None,
                        tool_choice='auto', on_reasoning=None):
        if not self._stream:
            raise ProviderError('streaming unsupported', provider='fake',
                                kind='connection')
        self.stream_calls.append({'on_delta': on_delta, 'cancel_event': cancel_event})
        for piece in ('Hel', 'lo'):
            on_delta(piece)
        return LLMResponse(
            text='Hello', tool_calls=(),
            finish_reason='stop', raw_finish_reason='stop', status='ok',
            usage=None, provider='fake', model='fake-model',
        )


class LegacyProvider:
    """Duck-typed provider without any streaming method."""

    def complete(self, messages, tools=None, tool_choice='auto'):
        return LLMResponse(
            text='full reply', tool_calls=(),
            finish_reason='stop', raw_finish_reason='stop', status='ok',
            usage=None, provider='legacy', model='legacy-model',
        )


def make_agent(provider):
    """JarvisAgent with the real provider object swapped for a fake."""
    agent = JarvisAgent(
        api_key='test-key', base_url='http://localhost:9',
        model='test-model', provider='openai',
    )
    agent._save_message = lambda *args, **kwargs: None
    agent._provider = provider
    return agent


# ---------------------------------------------------------------------------
# Provider-level streaming tests
# ---------------------------------------------------------------------------

class _StreamingTestProvider(OpenAICompatProvider):
    """Concrete subclass: the base's PROVIDER_ID is None by design."""

    PROVIDER_ID = 'test-openai'


class ProviderStreamingTest(unittest.TestCase):
    def make_provider(self, script):
        client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(
            create=lambda **kwargs: script(kwargs)
        )))
        return _StreamingTestProvider(api_key='k', model='m', client=client)

    def test_content_deltas_stream_in_order(self):
        deltas = []
        provider = self.make_provider(lambda kwargs: iter([
            chunk('Hello'), chunk(' world'),
            chunk(finish_reason='stop'),
        ]))
        resp = provider.stream_complete(
            [{'role': 'user', 'content': 'hi'}], tools=None,
            on_delta=deltas.append, cancel_event=None)
        self.assertEqual(deltas, ['Hello', ' world'])
        self.assertEqual(resp.text, 'Hello world')
        self.assertEqual(resp.finish_reason, 'stop')
        self.assertEqual(resp.status, 'ok')
        self.assertIsNone(resp.usage)

    def test_stream_request_carries_stream_flag(self):
        seen = {}
        provider = self.make_provider(lambda kwargs: (
            seen.update(kwargs) or iter([chunk('ok', finish_reason='stop')])
        ))
        provider.stream_complete([{'role': 'user', 'content': 'hi'}], tools=None)
        self.assertTrue(seen['stream'])
        self.assertEqual(seen['model'], 'm')
        self.assertNotIn('tools', seen)

    def test_tool_call_fragments_accumulate_by_index(self):
        provider = self.make_provider(lambda kwargs: iter([
            chunk(None, [tc_delta(0, call_id='call1', name='set_')]),
            chunk(None, [tc_delta(0, name='volume', arguments='{"level')]),
            chunk(None, [tc_delta(1, call_id='call2', name='open_',
                                  arguments='{"app')]),
            chunk(None, [tc_delta(0, arguments='": 30}')]),
            chunk(None, [tc_delta(1, name='application',
                                  arguments='": "steam"}')],
                  finish_reason='tool_calls'),
        ]))
        resp = provider.stream_complete([{'role': 'user', 'content': 'hi'}], tools=None)
        self.assertEqual(resp.finish_reason, 'tool_calls')
        self.assertEqual(resp.tool_calls, (
            ToolCall(id='call1', name='set_volume', arguments='{"level": 30}'),
            ToolCall(id='call2', name='open_application', arguments='{"app": "steam"}'),
        ))

    def test_cancel_mid_stream_keeps_partial_text_no_tool_calls(self):
        cancel = threading.Event()
        deltas = []

        def script(kwargs):
            def gen():
                yield chunk('Partial')
                cancel.set()
                yield chunk(None, [tc_delta(0, call_id='c1', name='set_volume',
                                            arguments='{"level": 30}')])
                yield chunk(' NEVER SENT', finish_reason='stop')
            return gen()

        provider = self.make_provider(script)
        resp = provider.stream_complete(
            [{'role': 'user', 'content': 'hi'}], tools=None,
            on_delta=deltas.append, cancel_event=cancel)
        # The fragment that arrived before the cancel is kept; the pending
        # tool call (whose JSON may be partial) is dropped entirely.
        self.assertEqual(deltas, ['Partial'])
        self.assertEqual(resp.text, 'Partial')
        self.assertEqual(resp.tool_calls, ())
        self.assertEqual(resp.finish_reason, 'other')

    def test_stream_exception_classifies_as_provider_error(self):
        def script(kwargs):
            raise RuntimeError('socket exploded')

        provider = self.make_provider(script)
        with self.assertRaises(ProviderError) as ctx:
            provider.stream_complete([{'role': 'user', 'content': 'hi'}], tools=None)
        self.assertEqual(ctx.exception.kind, 'unknown')

    def test_empty_stream_reports_empty_status(self):
        provider = self.make_provider(lambda kwargs: iter([]))
        resp = provider.stream_complete(
            [{'role': 'user', 'content': 'hi'}], tools=None)
        self.assertEqual(resp.status, 'empty')
        self.assertEqual(resp.text, '')

    def test_partial_tool_call_arguments_fail_validation(self):
        provider = self.make_provider(lambda kwargs: iter([
            chunk(None, [tc_delta(0, call_id='c1', name='set_volume',
                                  arguments='{"level"')]),
        ]))
        with self.assertRaises(ProviderError) as ctx:
            provider.stream_complete([{'role': 'user', 'content': 'hi'}], tools=None)
        self.assertEqual(ctx.exception.kind, 'malformed_response')


# ---------------------------------------------------------------------------
# Agent gateway: streaming vs non-streaming fallback
# ---------------------------------------------------------------------------

class AgentStreamingGatewayTest(unittest.TestCase):
    def test_provider_without_stream_method_uses_complete(self):
        agent = make_agent(LegacyProvider())
        deltas = []
        resp = agent._create_chat_completion(
            [{'role': 'user', 'content': 'hi'}], on_delta=deltas.append)
        self.assertEqual(deltas, [])
        self.assertEqual(resp.text, 'full reply')

    def test_streaming_provider_gets_deltas_and_cancel_event(self):
        provider = FakeStreamingProvider()
        agent = make_agent(provider)
        deltas = []
        sink = deltas.append
        cancel = threading.Event()
        resp = agent._create_chat_completion(
            [{'role': 'user', 'content': 'hi'}],
            on_delta=sink, cancel_event=cancel)
        self.assertEqual(deltas, ['Hel', 'lo'])
        self.assertEqual(resp.text, 'Hello')
        self.assertEqual(provider.complete_calls, [])
        self.assertIs(provider.stream_calls[0]['on_delta'], sink)
        self.assertIs(provider.stream_calls[0]['cancel_event'], cancel)

    def test_stream_failure_falls_back_to_complete(self):
        provider = FakeStreamingProvider(stream=False)
        agent = make_agent(provider)
        deltas = []
        resp = agent._create_chat_completion(
            [{'role': 'user', 'content': 'hi'}], on_delta=deltas.append)
        # No fake chunking: after the failed stream the whole reply arrives
        # once through complete(); earlier fragments are replaced wholesale.
        self.assertEqual(provider.complete_calls, [[{'role': 'user', 'content': 'hi'}]])
        self.assertEqual(resp.text, 'recovered full reply')
        self.assertEqual(deltas, [])

    def test_stream_exception_falls_back_to_complete(self):
        class BrokenStream(FakeStreamingProvider):
            def stream_complete(self, messages, tools=None, on_delta=None,
                                cancel_event=None, tool_choice='auto',
                                on_reasoning=None):
                if on_delta:
                    on_delta('partial')
                raise RuntimeError('socket exploded')

        provider = BrokenStream()
        agent = make_agent(provider)
        deltas = []
        resp = agent._create_chat_completion(
            [{'role': 'user', 'content': 'hi'}], on_delta=deltas.append)
        self.assertEqual(resp.text, 'recovered full reply')
        self.assertEqual(len(provider.complete_calls), 1)
        # Only the fragment delivered before the failure; the recovered
        # reply arrives whole through complete(), never re-chunked.
        self.assertEqual(deltas, ['partial'])

    def test_streaming_ignored_without_on_delta(self):
        provider = FakeStreamingProvider()
        agent = make_agent(provider)
        resp = agent._create_chat_completion([{'role': 'user', 'content': 'hi'}])
        self.assertEqual(provider.stream_calls, [])
        self.assertEqual(len(provider.complete_calls), 1)
        self.assertEqual(resp.text, 'recovered full reply')


if __name__ == '__main__':
    unittest.main()
