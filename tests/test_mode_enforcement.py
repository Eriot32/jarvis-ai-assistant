"""Regression tests for Phase 3 / Task 1: Actual Chat vs Agent tool enforcement."""

from types import SimpleNamespace
import unittest
from unittest.mock import patch

from jarvis.agent import JarvisAgent


def _make_fake_response(content='', tool_calls=None):
    return SimpleNamespace(text=content, content=content, tool_calls=tool_calls or [], status='ok')


class ModeEnforcementTests(unittest.TestCase):
    """Verify Chat and Agent mode validation and backend tool enforcement."""

    def _make_agent(self):
        with patch('jarvis.agent.Memory'), patch('jarvis.agent.set_memory'):
            ag = JarvisAgent(api_key='test-key', base_url='https://example.com/v1', model='test-model')
            ag._provider = object()
            ag.configured = True
            return ag

    def test_invalid_mode_rejected_before_provider_or_tool(self):
        ag = self._make_agent()
        with patch.object(ag, '_create_chat_completion') as mock_llm:
            with self.assertRaises(ValueError):
                ag.process('hello', mode='invalid_mode')
            mock_llm.assert_not_called()

    def test_chat_mode_hides_tools_and_blocks_unexpected_tool_calls(self):
        ag = self._make_agent()
        seen_tools = []
        spy_calls = []

        tc = SimpleNamespace(
            id='call_1',
            name='get_datetime',
            arguments='{}',
        )
        responses = iter([
            _make_fake_response(content='', tool_calls=[tc]),
            _make_fake_response(content='Here is a safe conversational reply.'),
        ])

        def fake_llm(messages, **kwargs):
            seen_tools.append(kwargs.get('tools'))
            return next(responses)

        def spy_exec(name, args):
            spy_calls.append((name, args))
            return 'SHOULD_NOT_RUN'

        with patch.object(ag, '_create_chat_completion', side_effect=fake_llm), \
             patch('jarvis.agent_controller.execute_tool', side_effect=spy_exec):
            reply = ag.process('What time is it?', mode='chat')

        self.assertEqual(seen_tools, [None, None])
        self.assertEqual(spy_calls, [])
        self.assertIn('safe conversational reply', reply)

    def test_agent_mode_exposes_tools_and_executes_and_does_not_leak_to_chat(self):
        ag = self._make_agent()
        seen_tools = []
        spy_calls = []

        tc = SimpleNamespace(
            id='call_2',
            name='get_datetime',
            arguments='{}',
        )
        responses = iter([
            _make_fake_response(content='', tool_calls=[tc]),
            _make_fake_response(content='Agent ran get_datetime.'),
            _make_fake_response(content='Chat turn after Agent.'),
        ])

        def fake_llm(messages, **kwargs):
            seen_tools.append(kwargs.get('tools'))
            return next(responses)

        def spy_exec(name, args):
            spy_calls.append((name, args))
            return '2026-11-25 19:15'

        with patch.object(ag, '_create_chat_completion', side_effect=fake_llm), \
             patch('jarvis.agent_controller.execute_tool', side_effect=spy_exec):
            r_agent = ag.process('Check time', mode='agent')
            r_chat = ag.process('Just chat now', mode='chat')

        self.assertIsNotNone(seen_tools[0])
        self.assertIsNone(seen_tools[2])
        self.assertEqual(len(spy_calls), 1)
        self.assertIn('Agent ran get_datetime', r_agent)
        self.assertIn('Chat turn after Agent', r_chat)
