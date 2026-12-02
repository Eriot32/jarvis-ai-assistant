"""Language policy tests (M2.3).

Covers the reply-language policy ('auto' follows the user's message, 'id'/'en'
force it) for typed and spoken input, code-switched requests that still need a
tool, and the Indonesian TTS voice fallback.

No model, network, or speech hardware is touched: the agent is scripted and
the SAPI speaker is a recording stub.
"""
import threading
import unittest
from datetime import datetime
from unittest import mock

import s1lf1.agent as agent_module
import s1lf1.agent_controller as agent_controller_module
from s1lf1.agent import build_system_prompt, math_directive
from s1lf1.agent_controller import AgentController
from s1lf1.translation import (
    VOICE_FALLBACK_NOTICE,
    detect_language,
    pick_voice,
    reply_directive,
    resolve_language,
)
from s1lf1.voice import ButlerSpeaker
from tests.test_agent_controller import (
    FakeAgent,
    RecordingTools,
    msg_with_calls,
    plain_msg,
    tool_call,
)


class DetectLanguageTests(unittest.TestCase):
    def test_indonesian_message(self):
        self.assertEqual(detect_language('Buka Chrome dulu ya'), 'id')

    def test_english_message(self):
        self.assertEqual(detect_language('Open Chrome and search for that file'), 'en')

    def test_code_switch_is_decided_by_the_dominant_language(self):
        self.assertEqual(
            detect_language('buka chrome terus search tutorial flask'), 'id')
        self.assertEqual(
            detect_language('open chrome and please jalan jalan later'), 'en')

    def test_no_signal_returns_none(self):
        self.assertIsNone(detect_language(''))
        self.assertIsNone(detect_language('Chrome 4 + 4'))
        self.assertIsNone(detect_language('Python 3.14'))


class ResolveLanguageTests(unittest.TestCase):
    def test_auto_follows_the_message(self):
        self.assertEqual(resolve_language('auto', 'tolong buka spotify'), 'id')
        self.assertEqual(resolve_language('auto', 'please open spotify'), 'en')

    def test_forced_language_wins_over_the_message(self):
        self.assertEqual(resolve_language('id', 'please open spotify'), 'id')
        self.assertEqual(resolve_language('en', 'tolong buka spotify'), 'en')

    def test_unknown_preference_behaves_like_auto(self):
        self.assertEqual(resolve_language('klingon', 'tolong buka spotify'), 'id')
        self.assertEqual(resolve_language(None, 'please open spotify'), 'en')

    def test_undecided_message_keeps_the_previous_language(self):
        self.assertEqual(resolve_language('auto', 'ok', previous='id'), 'id')
        self.assertEqual(resolve_language('auto', 'ok'), 'en')

    def test_directive_names_the_language(self):
        self.assertIn('Indonesian', reply_directive('id'))
        self.assertIn('English', reply_directive('en'))
        self.assertIn('Master', build_system_prompt('id'))
        self.assertIn('Indonesian', build_system_prompt('id'))


class CurrentDatePromptTests(unittest.TestCase):
    def test_prompt_contains_the_current_date_and_timezone(self):
        with mock.patch.object(agent_module, 'datetime') as fake:
            fake.now.return_value = datetime(2026, 11, 18, 9, 30)
            prompt = build_system_prompt('id')
        self.assertIn(
            'Current date and time: Wednesday, 18 November 2026, 09:30', prompt
        )
        self.assertIn('UTC', prompt)

    def test_date_is_rebuilt_for_every_request(self):
        with mock.patch.object(agent_module, 'datetime') as fake:
            fake.now.return_value = datetime(2026, 11, 18, 9, 30)
            first = build_system_prompt('en')
            fake.now.return_value = datetime(2027, 1, 2, 10, 15)
            second = build_system_prompt('en')
        self.assertIn('18 November 2026', first)
        self.assertIn('02 January 2027', second)

    def test_prompt_requires_search_and_natural_answers(self):
        prompt = build_system_prompt('en')
        self.assertIn('Persona and voice', prompt)
        self.assertIn('Staying current', prompt)
        self.assertIn('Searching:', prompt)
        self.assertIn('at most 2 searches and 2 page reads', prompt)
        self.assertIn('Answering from search results', prompt)
        self.assertIn('Multi-step execution', prompt)
        self.assertIn('Current date and time:', prompt)
        self.assertIn('English', prompt)

    def test_prompt_drops_the_old_terse_and_tool_list_wording(self):
        prompt = build_system_prompt('en')
        self.assertNotIn('no padding', prompt)
        self.assertNotIn('no filler openers', prompt)
        self.assertNotIn('apps via `open_application`', prompt)
        self.assertNotIn('According to <site> (<date>)', prompt)


class LanguagePolicyDispatchTests(unittest.TestCase):
    """The controller drives typed and voice input through one policy."""

    def setUp(self):
        self.tools = RecordingTools()
        patcher = mock.patch.object(agent_controller_module, 'execute_tool', self.tools)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.controller = AgentController(FakeAgent())

    def run_agent(self, agent, task, is_voice_command=False):
        self.controller.agent = agent
        return self.controller.run(
            task,
            on_tool_callback=lambda *a: None,
            is_voice_command=is_voice_command,
        )

    def system_prompt(self, agent):
        return agent.llm_calls[0][0]['content']

    def user_message(self, agent):
        return [m for m in agent.llm_calls[0] if m['role'] == 'user'][-1]['content']

    def test_typed_indonesian_gets_indonesian_reply(self):
        agent = FakeAgent(script=[plain_msg('Siap, Master. Chrome sudah terbuka.')])
        reply = self.run_agent(agent, 'tolong buka chrome')
        self.assertEqual(reply, 'Siap, Master. Chrome sudah terbuka.')
        self.assertIn('Reply language: Indonesian', self.system_prompt(agent))
        self.assertEqual(agent.last_reply_language, 'id')
        self.assertEqual(self.user_message(agent), 'tolong buka chrome')

    def test_spoken_indonesian_gets_indonesian_reply_untranslated(self):
        agent = FakeAgent(script=[plain_msg('Siap, Master.')])
        reply = self.run_agent(agent, 'tolong buka chrome', is_voice_command=True)
        self.assertEqual(reply, 'Siap, Master.')
        self.assertIn('Reply language: Indonesian', self.system_prompt(agent))
        self.assertEqual(self.user_message(agent), 'tolong buka chrome')
        self.assertEqual(agent.last_reply_language, 'id')

    def test_typed_english_gets_english_reply(self):
        agent = FakeAgent(script=[plain_msg('Opening Chrome, Master.')])
        self.run_agent(agent, 'please open chrome')
        self.assertIn('Reply language: English', self.system_prompt(agent))
        self.assertEqual(agent.last_reply_language, 'en')

    def test_spoken_english_gets_english_reply(self):
        agent = FakeAgent(script=[plain_msg('Opening Chrome, Master.')])
        self.run_agent(agent, 'please open chrome', is_voice_command=True)
        self.assertIn('Reply language: English', self.system_prompt(agent))

    def test_forced_indonesian_for_typed_and_voice(self):
        for is_voice in (False, True):
            agent = FakeAgent(script=[plain_msg('Baik, Master.')])
            agent.language = 'id'
            self.run_agent(agent, 'open chrome', is_voice_command=is_voice)
            self.assertIn('Reply language: Indonesian', self.system_prompt(agent))

    def test_forced_english_for_typed_and_voice(self):
        for is_voice in (False, True):
            agent = FakeAgent(script=[plain_msg('Balik ke English, Master.')])
            agent.language = 'en'
            self.run_agent(agent, 'tolong buka chrome', is_voice_command=is_voice)
            self.assertIn('Reply language: English', self.system_prompt(agent))

    def test_code_switched_request_still_runs_the_tool(self):
        agent = FakeAgent(script=[
            msg_with_calls(tool_call('c1', 'open_application', '{"app_name": "chrome"}')),
            plain_msg('Chrome terbuka, Master.'),
        ])
        reply = self.run_agent(agent, 'buka chrome terus search tutorial flask')
        self.assertEqual(reply, 'Chrome terbuka, Master.')
        self.assertEqual(self.tools.names(), ['open_application'])
        self.assertIn('Reply language: Indonesian', self.system_prompt(agent))

    def test_undecided_followup_keeps_the_conversation_language(self):
        agent = FakeAgent(script=[plain_msg('Siap, Master.'), plain_msg('Baik, Master.')])
        self.run_agent(agent, 'tolong buka chrome')
        self.run_agent(agent, 'lanjut')
        self.assertIn('Reply language: Indonesian', self.system_prompt(agent))


class FakeComVoice:
    """Duck-typed SAPI voice object (GetDescription / GetAttribute)."""

    def __init__(self, description, language=''):
        self.description = description
        self.language = language

    def GetDescription(self):
        return self.description

    def GetAttribute(self, name):
        if name == 'Language':
            return self.language
        raise AttributeError(name)


class FakeSapiSpeaker:
    def __init__(self):
        self.voices = []
        self._voice = None

    @property
    def Voice(self):
        return self._voice

    @Voice.setter
    def Voice(self, value):
        self.voices.append(value)
        self._voice = value


class StubSpeaker(ButlerSpeaker):
    """ButlerSpeaker without its worker thread or audio hardware."""

    def __init__(self, on_voice_fallback=None):
        self._voice_fallback_notified = False
        self._voice_lock = threading.Lock()
        self._on_voice_fallback = on_voice_fallback
        self.notices = []
        if on_voice_fallback:
            self._on_voice_fallback = lambda text: (self.notices.append(text),
                                                    on_voice_fallback(text))[1]


class VoiceSelectionTests(unittest.TestCase):
    def test_indonesian_voice_is_picked_by_description(self):
        voice = FakeComVoice('Microsoft Andika - Indonesian (Indonesia)')
        self.assertIs(pick_voice([voice], 'id'), voice)

    def test_indonesian_voice_is_picked_by_lcid(self):
        voice = FakeComVoice('Some Localized Voice', '421')
        self.assertIs(pick_voice([voice], 'id'), voice)

    def test_missing_indonesian_voice_returns_none(self):
        voices = [FakeComVoice('Microsoft Zira Desktop - English (United States)', '409')]
        self.assertIsNone(pick_voice(voices, 'id'))

    def test_english_speech_is_unchanged(self):
        voices = [
            FakeComVoice('Microsoft Gadis - Indonesian', '421'),
            FakeComVoice('Microsoft Zira Desktop - English (United States)', '409'),
        ]
        self.assertIsNone(pick_voice(voices, 'en'))
        self.assertIsNone(pick_voice(voices, None))

    def test_voice_errors_never_raise(self):
        class Broken:
            def GetDescription(self):
                raise RuntimeError('no description')

            def GetAttribute(self, name):
                raise RuntimeError('no attribute')

        self.assertIsNone(pick_voice([Broken()], 'id'))


class VoiceFallbackNoticeTests(unittest.TestCase):
    def setUp(self):
        self.notices = []
        self.speaker = StubSpeaker(on_voice_fallback=self.notices.append)

    def test_indonesian_voice_is_used_when_installed(self):
        sapi = FakeSapiSpeaker()
        default = FakeComVoice('Microsoft Zira Desktop - English (US)', '409')
        indonesian = FakeComVoice('Microsoft Gadis - Indonesian', '421')
        self.speaker._apply_voice(sapi, 'id', default, indonesian)
        self.assertIs(sapi.Voice, indonesian)
        self.assertEqual(self.notices, [])

    def test_fallback_keeps_default_voice_and_notifies_once(self):
        sapi = FakeSapiSpeaker()
        default = FakeComVoice('Microsoft Zira Desktop - English (US)', '409')
        for _ in range(3):
            self.speaker._apply_voice(sapi, 'id', default, None)
        self.assertIs(sapi.Voice, default)
        self.assertEqual(self.notices, [VOICE_FALLBACK_NOTICE])

    def test_voice_switch_failure_does_not_raise(self):
        class ExplodingSpeaker:
            @property
            def Voice(self):
                return None

            @Voice.setter
            def Voice(self, value):
                raise RuntimeError('SAPI refused the voice')

        self.speaker._apply_voice(
            ExplodingSpeaker(), 'id',
            FakeComVoice('default'), FakeComVoice('Microsoft Gadis - Indonesian'))

    def test_callback_failure_does_not_raise(self):
        speaker = StubSpeaker(on_voice_fallback=lambda text: 1 / 0)
        speaker._apply_voice(FakeSapiSpeaker(), 'id', None, None)
        self.assertTrue(speaker._voice_fallback_notified)


class PromptRuleTests(unittest.TestCase):
    def test_deep_digging_rules_are_gone_and_the_budget_rule_is_present(self):
        prompt = agent_module.SYSTEM_PROMPT

        self.assertIn('Searching:', prompt)
        self.assertIn('at most 2 searches and 2 page reads', prompt)
        self.assertIn('If a tool says its budget is used', prompt)
        self.assertIn('Separate what is confirmed from rumor', prompt)
        for gone in ('Keep going until', 'second independent source',
                     "Don't stop at one search"):
            self.assertNotIn(gone, prompt)

    def test_kept_prompt_blocks_are_unchanged(self):
        prompt = build_system_prompt('en')
        self.assertIn('Persona and voice:', prompt)
        self.assertIn('How to answer:', prompt)
        self.assertIn('Staying current (search by default):', prompt)
        self.assertIn('Answering from search results:', prompt)
        self.assertIn('until the goal is achieved or a tool budget runs out',
                      prompt)

    def test_capability_answers_stay_within_the_tools(self):
        prompt = agent_module.SYSTEM_PROMPT

        self.assertIn('Describing what you can do:', prompt)
        self.assertIn('Say what you can attempt, never what is guaranteed',
                      prompt)
        self.assertIn('no absolutes, no boasting, no apologizing', prompt)
        self.assertIn('no tool provides', prompt)

    def test_math_is_requested_as_latex(self):
        prompt = agent_module.SYSTEM_PROMPT
        self.assertIn('LaTeX', prompt)
        self.assertIn('$$...$$', prompt)
        self.assertIn('even if the user never asked', prompt)
        self.assertIn('Close every brace and delimiter', prompt)
        self.assertIn('GF(2^8)', prompt)
        self.assertIn('$GF(2^8)$', prompt)

    def test_math_rule_is_repeated_before_the_user_turn(self):
        directive = math_directive()
        self.assertIn('$...$', directive)
        self.assertIn('$$...$$', directive)
        self.assertIn('Formatting rule', directive)
        self.assertIn('any math in the reply is LaTeX', directive)
        self.assertIn('GF(2^8)', directive)

    def test_prompt_leaves_format_to_the_user(self):
        prompt = agent_module.SYSTEM_PROMPT
        self.assertIn('Match the format to the request', prompt)
        self.assertIn('follow any format the user asks for', prompt)
        for gone in ('one- or two-sentence plain summary', 'grouped by area',
                     'avoid heavy markdown'):
            self.assertNotIn(gone, prompt)

    def test_controller_appends_math_notice_before_the_gate_notice(self):
        agent = FakeAgent(script=[plain_msg('Sure, Master.')])
        with mock.patch.object(agent_controller_module, 'execute_tool',
                               RecordingTools()):
            AgentController(agent).run(
                'explain AES', on_tool_callback=lambda *a: None)
        messages = agent.llm_calls[0]
        self.assertEqual(messages[-1]['role'], 'user')
        system_messages = [m for m in messages if m['role'] == 'system']
        self.assertEqual(system_messages[-2]['content'], math_directive())
        self.assertIn('Live policy gate', system_messages[-1]['content'])


if __name__ == '__main__':
    unittest.main()
