"""Reasoning/thinking support in the OpenAI-compatible adapter.

Covers the parts the UI depends on:

- the configured output cap replaces the 500 fallback and still uses the
  provider's own cap parameter name;
- ``extra_body`` (the vendor thinking switch) is merged into both the
  non-streaming and streaming request bodies;
- reasoning deltas reach ``on_reasoning`` and end up in ``LLMResponse.reasoning``;
- reasoning on a full message is parsed the same way;
- ``completion_tokens_details.reasoning_tokens`` populates ``Usage``;
- a provider that sends no reasoning fields yields ``None``, never an error.

All clients are fakes; nothing touches the network.
"""
import unittest
from types import SimpleNamespace

from jarvis.llm.base import Usage
from jarvis.llm.providers.openai import OpenAIProvider
from jarvis.llm.providers.openai_compat import OpenAICompatProvider


class FakeCompatProvider(OpenAICompatProvider):
    """Concrete adapter id so LLMResponse validation is satisfied."""

    PROVIDER_ID = 'fake'


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------

class FakeCompletions:
    """Records request kwargs and replays canned stream/response objects."""

    def __init__(self, chunks=(), response=None):
        self.chunks = list(chunks)
        self.response = response
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if kwargs.get('stream'):
            return iter(self.chunks)
        return self.response


def make_client(chunks=(), response=None):
    completions = FakeCompletions(chunks, response)
    client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    return client, completions


def stream_chunk(content=None, reasoning=None, finish_reason=None):
    delta = SimpleNamespace(
        content=content, tool_calls=None, reasoning_content=reasoning,
    )
    choice = SimpleNamespace(delta=delta, finish_reason=finish_reason)
    return SimpleNamespace(choices=[choice], model='fake-model')


def full_response(text='answer', reasoning=None, usage=None):
    message = SimpleNamespace(
        content=text, tool_calls=(), reasoning_content=reasoning,
    )
    choice = SimpleNamespace(message=message, finish_reason='stop')
    return SimpleNamespace(choices=[choice], model='fake-model', usage=usage)


# ---------------------------------------------------------------------------
# Output cap
# ---------------------------------------------------------------------------

class OutputCapTest(unittest.TestCase):
    def test_configured_cap_replaces_fallback(self):
        client, completions = make_client(response=full_response())
        provider = FakeCompatProvider(
            api_key='k', model='m', client=client, output_cap=8192,
        )
        provider.complete([{'role': 'user', 'content': 'hi'}], None)
        self.assertEqual(completions.calls[0]['max_tokens'], 8192)

    def test_subclass_cap_parameter_is_used(self):
        client, completions = make_client(response=full_response())
        provider = OpenAIProvider(
            api_key='k', model='m', client=client, output_cap=4096,
        )
        provider.complete([{'role': 'user', 'content': 'hi'}], None)
        call = completions.calls[0]
        self.assertEqual(call['max_completion_tokens'], 4096)
        self.assertNotIn('max_tokens', call)

    def test_missing_cap_falls_back(self):
        client, completions = make_client(response=full_response())
        provider = FakeCompatProvider(api_key='k', model='m', client=client)
        provider.complete([{'role': 'user', 'content': 'hi'}], None)
        self.assertEqual(completions.calls[0]['max_tokens'], 500)


# ---------------------------------------------------------------------------
# extra_body
# ---------------------------------------------------------------------------

class ExtraBodyTest(unittest.TestCase):
    EXTRA = {'chat_template_kwargs': {'enable_thinking': True}}

    def test_merged_into_complete_request(self):
        client, completions = make_client(response=full_response())
        provider = FakeCompatProvider(
            api_key='k', model='m', client=client, extra_body=self.EXTRA,
        )
        provider.complete([{'role': 'user', 'content': 'hi'}], None)
        self.assertEqual(
            completions.calls[0]['extra_body'],
            self.EXTRA,
        )

    def test_merged_into_stream_request(self):
        client, completions = make_client()
        provider = FakeCompatProvider(
            api_key='k', model='m', client=client, extra_body=self.EXTRA,
        )
        provider.stream_complete([{'role': 'user', 'content': 'hi'}], tools=None)
        self.assertEqual(
            completions.calls[0]['extra_body'],
            self.EXTRA,
        )

    def test_empty_body_adds_nothing(self):
        client, completions = make_client(response=full_response())
        provider = FakeCompatProvider(api_key='k', model='m', client=client)
        provider.complete([{'role': 'user', 'content': 'hi'}], None)
        self.assertEqual(
            sorted(completions.calls[0]),
            sorted(['messages', 'model', 'max_tokens', 'temperature']),
        )


# ---------------------------------------------------------------------------
# Reasoning text
# ---------------------------------------------------------------------------

class ReasoningStreamTest(unittest.TestCase):
    def test_reasoning_deltas_reach_callback_and_response(self):
        chunks = [
            stream_chunk(reasoning='Let me '),
            stream_chunk(reasoning='think.'),
            stream_chunk(content='Answer'),
            stream_chunk(finish_reason='stop'),
        ]
        client, _ = make_client(chunks=chunks)
        provider = FakeCompatProvider(api_key='k', model='m', client=client)

        seen = []
        pieces = []
        response = provider.stream_complete(
            [{'role': 'user', 'content': 'hi'}], tools=None,
            on_delta=pieces.append, on_reasoning=seen.append,
        )

        self.assertEqual(seen, ['Let me ', 'think.'])
        self.assertEqual(pieces, ['Answer'])
        self.assertEqual(response.reasoning, 'Let me think.')
        self.assertEqual(response.text, 'Answer')

    def test_no_reasoning_leaves_none(self):
        client, _ = make_client(chunks=[stream_chunk(content='Hi')])
        provider = FakeCompatProvider(api_key='k', model='m', client=client)
        response = provider.stream_complete(
            [{'role': 'user', 'content': 'hi'}], tools=None,
        )
        self.assertIsNone(response.reasoning)

    def test_reasoning_without_callback_still_collected(self):
        client, _ = make_client(chunks=[stream_chunk(reasoning='hmm')])
        provider = FakeCompatProvider(api_key='k', model='m', client=client)
        response = provider.stream_complete(
            [{'role': 'user', 'content': 'hi'}], tools=None,
        )
        self.assertEqual(response.reasoning, 'hmm')


class ReasoningParseTest(unittest.TestCase):
    def test_full_message_reasoning_is_parsed(self):
        client, _ = make_client(
            response=full_response(text='done', reasoning='because'),
        )
        provider = FakeCompatProvider(api_key='k', model='m', client=client)
        response = provider.complete([{'role': 'user', 'content': 'hi'}], None)
        self.assertEqual(response.reasoning, 'because')
        self.assertEqual(response.text, 'done')

    def test_absent_reasoning_is_none(self):
        client, _ = make_client(response=full_response())
        provider = FakeCompatProvider(api_key='k', model='m', client=client)
        response = provider.complete([{'role': 'user', 'content': 'hi'}], None)
        self.assertIsNone(response.reasoning)


# ---------------------------------------------------------------------------
# Usage
# ---------------------------------------------------------------------------

class UsageReasoningTokensTest(unittest.TestCase):
    def test_reasoning_tokens_read_from_details(self):
        usage = SimpleNamespace(
            prompt_tokens=10, completion_tokens=2141, total_tokens=2151,
            completion_tokens_details=SimpleNamespace(reasoning_tokens=1038),
        )
        client, _ = make_client(response=full_response(usage=usage))
        provider = FakeCompatProvider(api_key='k', model='m', client=client)
        response = provider.complete([{'role': 'user', 'content': 'hi'}], None)
        self.assertEqual(
            response.usage,
            Usage(input_tokens=10, output_tokens=2141, total_tokens=2151,
                  reasoning_tokens=1038),
        )

    def test_usage_without_details_is_safe(self):
        usage = SimpleNamespace(
            prompt_tokens=1, completion_tokens=2, total_tokens=3,
        )
        client, _ = make_client(response=full_response(usage=usage))
        provider = FakeCompatProvider(api_key='k', model='m', client=client)
        response = provider.complete([{'role': 'user', 'content': 'hi'}], None)
        self.assertIsNone(response.usage.reasoning_tokens)


if __name__ == '__main__':
    unittest.main()
