"""Regression tests for Phase 3 / Task 2: End-to-End Real-Time Token Streaming."""

from types import SimpleNamespace
import threading
import unittest
from unittest.mock import MagicMock, patch

from jarvis.agent import JarvisAgent
from jarvis.llm.base import LLMResponse, ToolCall
from jarvis.llm.providers.gemini import GeminiProvider


class StreamingTests(unittest.TestCase):
    """Verify end-to-end token streaming across provider, agent, controller, and bridge."""

    def _make_agent(self):
        with patch('jarvis.agent.Memory'), patch('jarvis.agent.set_memory'):
            ag = JarvisAgent(api_key='test-key', base_url='https://example.com/v1', model='test-model')
            ag._provider = MagicMock()
            ag.configured = True
            return ag

    def test_agent_process_forwards_on_delta_and_streams_in_order(self):
        ag = self._make_agent()
        chunks = ['Hello', ' ', 'Master', '!']

        def fake_stream(messages, tools, on_delta=None, cancel_event=None, tool_choice='auto'):
            for c in chunks:
                if on_delta:
                    on_delta(c)
            return LLMResponse(
                text='Hello Master!',
                tool_calls=(),
                finish_reason='stop',
                raw_finish_reason='stop',
                status='ok',
                usage=None,
                provider='openai',
                model='test-model',
            )

        ag._provider.stream_complete = fake_stream
        received = []
        reply = ag.process('Hi', on_delta=received.append, mode='chat')
        self.assertEqual(received, chunks)
        self.assertEqual(reply, 'Hello Master!')

    def test_streaming_failure_falls_back_to_non_streaming_complete(self):
        ag = self._make_agent()

        def failing_stream(*args, **kwargs):
            raise RuntimeError('stream broken')

        ag._provider.stream_complete = failing_stream
        ag._provider.complete.return_value = LLMResponse(
            text='Fallback reply.',
            tool_calls=(),
            finish_reason='stop',
            raw_finish_reason='stop',
            status='ok',
            usage=None,
            provider='openai',
            model='test-model',
        )

        received = []
        reply = ag.process('Hi', on_delta=received.append, mode='chat')
        self.assertEqual(received, [])
        self.assertEqual(reply, 'Fallback reply.')

    def test_gemini_stream_complete_yields_deltas_and_final_text(self):
        provider = GeminiProvider(api_key='test-key', model='gemini-2.5-flash')
        chunk1 = SimpleNamespace(
            candidates=[SimpleNamespace(
                finish_reason=None,
                content=SimpleNamespace(parts=[SimpleNamespace(text='Hello ', function_call=None)]),
            )]
        )
        chunk2 = SimpleNamespace(
            candidates=[SimpleNamespace(
                finish_reason='STOP',
                content=SimpleNamespace(parts=[SimpleNamespace(text='world!', function_call=None)]),
            )]
        )
        fake_client = MagicMock()
        fake_client.models.generate_content_stream.return_value = iter([chunk1, chunk2])
        provider._client = fake_client

        deltas = []
        resp = provider.stream_complete(
            [{'role': 'user', 'content': 'hi'}],
            tools=None,
            on_delta=deltas.append,
            tool_choice='none',
        )
        self.assertEqual(deltas, ['Hello ', 'world!'])
        self.assertEqual(resp.text, 'Hello world!')
        self.assertEqual(resp.status, 'ok')
        self.assertEqual(resp.tool_calls, ())

    def test_webview_dispatch_emits_progressive_message_deltas_without_duplication(self):
        from jarvis.ui.webview_app import JarvisWebviewApp

        with patch('jarvis.ui.webview_app.JarvisAgent'), \
             patch('jarvis.ui.webview_app.ChatHistoryStore') as mock_hist_cls, \
             patch('jarvis.ui.webview_app.load_config', return_value={'provider': 'openai', 'model': 'gpt-4o'}):
            mock_hist = mock_hist_cls.return_value
            mock_hist.list_conversations.return_value = []
            mock_hist.create_conversation.return_value = {'id': 1, 'title': 'New chat'}
            mock_hist.append_message.side_effect = [
                {'id': 10, 'role': 'master', 'text': 'hi'},
                {'id': 11, 'role': 'jarvis', 'text': ''},
            ]

            app = JarvisWebviewApp()
            emitted = []
            app._emit = emitted.append

            def fake_process(text, mode='agent', on_delta=None, **kwargs):
                self.assertIsNotNone(on_delta)
                on_delta('Hello ')
                on_delta('Master!')
                return 'Hello Master!'

            app.agent.process = fake_process
            app.agent.last_spoken_response = ''

            res = app.send_message('hi', mode='chat')
            self.assertTrue(res['ok'])

            # Wait for background worker thread to finish
            deadline = threading.Event()
            for _ in range(50):
                if any(e.get('type') == 'message_done' for e in emitted):
                    break
                deadline.wait(0.02)

            deltas = [e for e in emitted if e.get('type') == 'message_delta']
            self.assertGreaterEqual(len(deltas), 3)
            self.assertEqual(deltas[0]['text'], 'Hello ')
            self.assertEqual(deltas[1]['text'], 'Hello Master!')
            self.assertTrue(deltas[-1]['text'].startswith('Hello Master!'))
            self.assertNotIn('Hello Master!Hello Master!', deltas[-1]['text'])
            self.assertTrue(any(e.get('type') == 'message_done' for e in emitted))

    def test_openai_compat_stream_complete_raises_on_in_body_error_chunk(self):
        from jarvis.llm.base import ProviderError
        from jarvis.llm.providers.openrouter import OpenRouterProvider

        fake_client = MagicMock()
        err_chunk = SimpleNamespace(
            choices=[],
            error={'code': 429, 'message': 'Rate limit exceeded on upstream provider'},
        )
        fake_client.chat.completions.create.return_value = iter([err_chunk])
        provider = OpenRouterProvider(api_key='test-key', model='test/model', client=fake_client)

        with self.assertRaises(ProviderError) as ctx:
            provider.stream_complete([{'role': 'user', 'content': 'hi'}], tools=None)
        self.assertIn('Rate limit exceeded', str(ctx.exception))

