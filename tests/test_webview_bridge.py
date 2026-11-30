"""Unit tests for the PyWebView bridge and JarvisWebviewApp (Phase 2).

Uses stubbed voice hardware, a fake credential store, and a gated agent/controller
so tests never touch real audio devices, Windows Credential Manager, or network.
"""

import os
import tempfile
import threading
import unittest
from unittest.mock import patch

from jarvis.history.store import ChatHistoryStore
from jarvis.ui.webview_app import JarvisBridgeAPI, JarvisWebviewApp


class FakeSpeaker:
    def __init__(self, *args, **kwargs):
        self.spoken = []
        self.output_device_index = None
        self.output_device_name = kwargs.get('output_device_name') or 'Windows Default'
        self._on_speech_state = kwargs.get('on_speech_state')
        self.is_speaking = False

    def speak_async(self, text, *args, **kwargs):
        self.spoken.append(text)

    def speak(self, text, *args, **kwargs):
        self.spoken.append(text)

    @staticmethod
    def get_output_devices():
        return [
            {'index': 0, 'name': 'Speakers (Realtek Audio)', 'short_name': 'Speakers'},
            {'index': 1, 'name': 'Headphones (USB Audio)', 'short_name': 'Headphones'},
        ]

    def set_output_device(self, name):
        self.output_device_name = name or 'Windows Default'
        self.output_device_index = 1 if 'Headphones' in self.output_device_name else None


class FakeMic:
    def __init__(self, *args, **kwargs):
        self.device_index = 2
        self._running = True
        self.next_transcript = ''
        self.last_error = ''

    @staticmethod
    def get_input_devices():
        return [{'index': 2, 'name': 'Desk Mic', 'raw_name': 'Desk Mic'}]

    def ensure_valid_device(self):
        return self.device_index

    def test_microphone_level(self, duration=0.8):
        return 220.0, 16384, 32767

    def capture_utterance(self, **kwargs):
        return b'pcm'

    def transcribe(self, _audio):
        return self.next_transcript


class FakeDaemon:
    def __init__(self, *args, **kwargs):
        self.is_muted = bool(kwargs.get('muted', False))
        self.on_status = kwargs.get('on_status')
        self.on_wake = kwargs.get('on_wake')
        self.on_command = kwargs.get('on_command')
        self.started = False

    def set_muted(self, muted):
        self.is_muted = bool(muted)
        if self.on_status:
            self.on_status('MIC_MUTED' if self.is_muted else 'IDLE_LISTENING')

    def start(self):
        self.started = True

    def stop(self):
        self.started = False


class FakeStore:
    def __init__(self, initial=None):
        self.keys = dict(initial or {})

    def get_key(self, provider):
        return self.keys.get(provider, '')

    def set_key(self, provider, key):
        self.keys[provider] = key


class FakeAgent:
    def __init__(self, *args, **kwargs):
        self.provider_id = (kwargs.get('provider') or '').strip().lower()
        self.model = kwargs.get('model') or ''
        self.base_url = kwargs.get('base_url') or ''
        self._store = kwargs.get('credential_store')
        self.configured = bool(self.provider_id and self.model)
        self.last_spoken_response = ''
        self.conversation_history = []
        self.closed = False
        self.reply = 'Certainly, Master.'

    def process(self, text, on_tool_callback=None, is_voice_command=False, on_status=None,
                cancel_event=None, max_iterations=None, on_delta=None, on_reasoning=None):
        if on_status:
            on_status('AGENT_WAITING_MODEL')
        if on_tool_callback:
            on_tool_callback('system_info', {})
        self.last_spoken_response = self.reply
        return f'{self.reply} [{text}]'

    def reconfigure(self, api_key=None, base_url=None, model=None, provider=None,
                    output_cap=None, extra_body=None):
        if provider is not None:
            self.provider_id = provider
        if model is not None:
            self.model = model
        if base_url is not None:
            self.base_url = base_url
        if output_cap is not None:
            self.output_cap = output_cap
        if extra_body is not None:
            self.extra_body = extra_body
        self.configured = bool(self.provider_id and self.model)

    def test_connection(self, api_key=None, base_url=None, model=None, provider=None):
        if api_key == 'bad-key':
            return False, 'Connection failed: invalid key'
        return True, f'Connection OK ({model}).'

    def close(self):
        self.closed = True


class WebviewBridgeTest(unittest.TestCase):
    def setUp(self):
        self.saved_configs = []
        self.cfg_patch = patch(
            'jarvis.ui.webview_app.load_config',
            return_value={
                'provider': 'openrouter',
                'model': 'nvidia/nemotron-3-ultra',
                'base_url': '',
                'mic_muted': False,
                'speaker_device_name': 'Windows Default',
                'agent_max_iterations': 10,
            },
        )
        self.save_patch = patch(
            'jarvis.ui.webview_app.save_config',
            side_effect=lambda cfg: self.saved_configs.append(dict(cfg)),
        )
        self.apply_save_patch = patch(
            'jarvis.llm.manager.save_config',
            side_effect=lambda cfg: self.saved_configs.append(dict(cfg)),
        )
        self.cfg_patch.start()
        self.save_patch.start()
        self.apply_save_patch.start()

        self._hist_tmp = tempfile.TemporaryDirectory()
        self.history_store = ChatHistoryStore(
            db_path=os.path.join(self._hist_tmp.name, 'chat_history.sqlite3')
        )
        self.store = FakeStore({'openrouter': 'sk-secret-never-expose'})
        self.app = JarvisWebviewApp(
            start_voice=False,
            speaker_cls=FakeSpeaker,
            mic_cls=FakeMic,
            daemon_cls=FakeDaemon,
            agent_cls=FakeAgent,
            credential_store=self.store,
            history_store=self.history_store,
        )
        self.app.agent.conversation_history = []
        self.events = []
        self.app.subscribe(self.events.append)
        self.api: JarvisBridgeAPI = self.app.bridge

    def tearDown(self):
        self.app.shutdown()
        self._hist_tmp.cleanup()
        self.cfg_patch.stop()
        self.save_patch.stop()
        self.apply_save_patch.stop()

    def test_initial_state_reflects_backend_and_greeting(self):
        state = self.api.get_initial_state()
        self.assertEqual(state['status'], 'IDLE_LISTENING')
        self.assertFalse(state['micMuted'])
        self.assertIn('Windows Default', state['speakers'])
        self.assertIn('Headphones (USB Audio)', state['speakers'])
        self.assertEqual(state['placement'], 'center')
        self.assertTrue(state['configured'])
        self.assertEqual(len(state['messages']), 1)
        self.assertEqual(state['messages'][0]['role'], 'jarvis')

    def test_chat_submission_streams_events_and_speaks_reply(self):
        done = threading.Event()
        self.app.subscribe(lambda e: done.set() if e.get('type') == 'generating' and not e.get('active') else None)

        res = self.api.send_message('hello jarvis')
        self.assertTrue(res['ok'])
        self.assertTrue(done.wait(timeout=2.0))

        types = [e['type'] for e in self.events]
        self.assertIn('message', types)
        self.assertIn('message_delta', types)
        self.assertIn('message_done', types)
        statuses = [e['status'] for e in self.events if e['type'] == 'status']
        self.assertIn('AGENT_THINKING', statuses)
        self.assertIn('AGENT_WAITING_MODEL', statuses)
        self.assertIn('EXECUTING: system_info', statuses)
        self.assertEqual(statuses[-1], 'IDLE_LISTENING')

        state = self.api.get_initial_state()
        self.assertEqual(len(state['messages']), 3)
        self.assertEqual(state['messages'][1]['role'], 'master')
        self.assertEqual(state['messages'][1]['text'], 'hello jarvis')
        self.assertIn('Certainly, Master. [hello jarvis]', state['messages'][2]['text'])
        self.assertEqual(self.app.speaker.spoken, [])

    def test_voice_submission_autospeaks_reply(self):
        done = threading.Event()
        self.app.subscribe(lambda e: done.set() if e.get('type') == 'generating' and not e.get('active') else None)

        res = self.api.send_message('hello jarvis', via_voice=True)
        self.assertTrue(res['ok'])
        self.assertTrue(done.wait(timeout=2.0))

        self.assertIn('Certainly, Master.', self.app.speaker.spoken[-1])

    def test_thinking_streams_before_the_answer(self):
        done = threading.Event()
        self.app.subscribe(
            lambda e: done.set()
            if e.get('type') == 'generating' and not e.get('active')
            else None
        )

        def process(text, on_tool_callback=None, is_voice_command=False, on_status=None,
                    cancel_event=None, max_iterations=None, on_delta=None,
                    on_reasoning=None):
            on_reasoning('weighing options')
            on_delta('Final answer.')
            return 'Final answer.'

        self.app.agent.process = process
        self.assertTrue(self.api.send_message('think hard')['ok'])
        self.assertTrue(done.wait(timeout=2.0))

        thinking = [e for e in self.events if e.get('type') == 'message_thinking']
        self.assertTrue(thinking)
        self.assertEqual(thinking[0]['text'], 'weighing options')
        self.assertFalse(thinking[0]['done'])
        closed = [e for e in thinking if e['done']]
        self.assertTrue(closed)
        self.assertTrue(closed[0]['tokens'])
        self.assertTrue(any(e.get('type') == 'message_delta' for e in self.events))

    def test_regenerate_replaces_the_last_turn(self):
        done = threading.Event()
        self.app.subscribe(
            lambda e: done.set()
            if e.get('type') == 'generating' and not e.get('active')
            else None
        )
        self.assertTrue(self.api.send_message('first question')['ok'])
        self.assertTrue(done.wait(timeout=2.0))

        done.clear()
        res = self.app.regenerate_message()
        self.assertTrue(res['ok'], res)
        self.assertTrue(done.wait(timeout=2.0))

        state = self.api.get_initial_state()
        texts = [m['text'] for m in state['messages']]
        self.assertEqual(texts.count('first question'), 1)
        self.assertEqual(len(state['messages']), 3)

    def test_regenerate_mid_conversation_drops_everything_below(self):
        done = threading.Event()
        self.app.subscribe(
            lambda e: done.set()
            if e.get('type') == 'generating' and not e.get('active')
            else None
        )
        self.assertTrue(self.api.send_message('first question')['ok'])
        self.assertTrue(done.wait(timeout=2.0))

        done.clear()
        self.assertTrue(self.api.send_message('second question')['ok'])
        self.assertTrue(done.wait(timeout=2.0))

        state = self.api.get_initial_state()
        self.assertEqual(len(state['messages']), 5)
        first_reply_id = state['messages'][2]['id']

        done.clear()
        res = self.app.regenerate_message(first_reply_id)
        self.assertTrue(res['ok'], res)
        self.assertTrue(done.wait(timeout=2.0))

        state = self.api.get_initial_state()
        texts = [m['text'] for m in state['messages']]
        self.assertEqual(len(state['messages']), 3)
        self.assertIn('first question', texts)
        self.assertNotIn('second question', texts)

    def test_regenerate_rejects_a_user_message_id(self):
        done = threading.Event()
        self.app.subscribe(
            lambda e: done.set()
            if e.get('type') == 'generating' and not e.get('active')
            else None
        )
        self.assertTrue(self.api.send_message('only question')['ok'])
        self.assertTrue(done.wait(timeout=2.0))

        state = self.api.get_initial_state()
        question_id = next(
            m['id'] for m in state['messages'] if m['role'] == 'master'
        )
        before = len(state['messages'])
        res = self.app.regenerate_message(question_id)
        self.assertFalse(res['ok'])
        self.assertEqual(len(self.api.get_initial_state()['messages']), before)

    def test_stop_generation_cancels_running_agent_and_drops_late_result(self):
        entered = threading.Event()
        release = threading.Event()
        seen_cancel = {}

        def slow_run(task, on_status=None, on_tool_callback=None,
                     cancel_event=None, max_iterations=20, is_voice_command=False,
                     on_delta=None, on_reasoning=None):
            seen_cancel['ev'] = cancel_event
            entered.set()
            release.wait(timeout=3.0)
            return 'stale agent output'

        self.app.agent.process = slow_run
        self.api.send_message('long task')
        self.assertTrue(entered.wait(timeout=2.0))

        # Double-submit while busy is rejected cleanly.
        busy_res = self.api.send_message('second task')
        self.assertFalse(busy_res['ok'])

        stop_res = self.api.stop_generation()
        self.assertTrue(stop_res['ok'])
        self.assertTrue(seen_cancel['ev'].is_set())

        release.set()
        threading.Event().wait(0.05)

        texts = [m['text'] for m in self.api.get_initial_state()['messages']]
        self.assertTrue(any('Task stopped, Master.' in t for t in texts))
        self.assertFalse(any('stale agent output' in t for t in texts))

    def test_mic_mute_and_speaker_selection_persist_to_config(self):
        res = self.api.set_mic_muted(True)
        self.assertTrue(res['ok'])
        self.assertTrue(res['muted'])
        self.assertTrue(self.app.voice_daemon.is_muted)
        self.assertEqual(self.api.get_initial_state()['status'], 'MIC_MUTED')

        spk_res = self.api.set_speaker('Headphones (USB Audio)')
        self.assertTrue(spk_res['ok'])
        self.assertEqual(self.app.speaker.output_device_name, 'Headphones (USB Audio)')
        self.assertEqual(self.app.speaker.output_device_index, 1)
        self.assertTrue(any(c.get('speaker_device_name') == 'Headphones (USB Audio)' for c in self.saved_configs))

    def test_test_microphone_and_push_to_talk(self):
        mic_res = self.api.test_microphone()
        self.assertTrue(mic_res['ok'])
        self.assertIn('Loud & Clear', mic_res['message'])

        self.app.mic_manager.next_transcript = 'what time is it'
        done = threading.Event()
        self.app.subscribe(lambda e: done.set() if e.get('type') == 'generating' and not e.get('active') else None)

        ptt_res = self.api.push_to_talk()
        self.assertTrue(ptt_res['ok'])
        self.assertTrue(done.wait(timeout=2.0))
        texts = [m['text'] for m in self.api.get_initial_state()['messages']]
        self.assertIn('what time is it', texts)

    def test_settings_never_expose_secret_key_and_save_updates_credential_store(self):
        settings = self.api.get_service_settings()
        serialized = str(settings)
        self.assertNotIn('sk-secret-never-expose', serialized)
        self.assertTrue(settings['hasApiKey'])
        self.assertEqual(settings['language'], 'auto')
        self.assertIn('id', {item['id'] for item in settings['languages']})

        # Test connection using stored key when apiKey is omitted.
        ok_test = self.api.test_connection({
            'provider': 'openrouter',
            'model': 'nvidia/nemotron-3-ultra',
            'endpoint': '',
        })
        self.assertTrue(ok_test['ok'])

        # Save new provider + key into CredentialStore, never into config.json.
        save_res = self.api.save_service_settings({
            'provider': 'openai',
            'model': 'gpt-4.1-mini',
            'endpoint': 'https://api.openai.com/v1',
            'apiKey': 'sk-new-openai-key',
            'language': 'id',
        })
        self.assertTrue(save_res['ok'])
        self.assertEqual(self.store.get_key('openai'), 'sk-new-openai-key')
        self.assertEqual(self.app.config['provider'], 'openai')
        self.assertEqual(self.app.config['api_key'], '')
        self.assertEqual(self.app.config['language'], 'id')
        self.assertEqual(self.app.agent.language, 'id')

    def test_placement_switches_between_center_and_floating(self):
        res = self.api.set_placement('floating')
        self.assertTrue(res['ok'])
        self.assertEqual(self.api.get_initial_state()['placement'], 'floating')

        # Activating dashboard from floating companion emits navigate(home) without destroying floating placement.
        dash_res = self.api.activate_dashboard()
        self.assertTrue(dash_res['ok'])
        self.assertTrue(any(e.get('type') == 'navigate' and e.get('view') == 'home' for e in self.events))
        self.assertEqual(self.api.get_initial_state()['placement'], 'floating')

        res2 = self.api.set_placement('center')
        self.assertTrue(res2['ok'])
        self.assertEqual(self.api.get_initial_state()['placement'], 'center')

    def test_appearance_preview_save_clamp_and_reset(self):
        init = self.api.get_initial_state()
        self.assertEqual(init['appearance']['mode'], 'solid')
        self.assertEqual(init['appearance']['opacity'], 100)
        self.assertEqual(init['appearance']['blur'], 0)

        saved_before = len(self.saved_configs)
        prev = self.api.preview_appearance({
            'mode': 'frosted',
            'opacity': 12,
            'blur': 99,
            'ambientGlow': False,
            'glassBorder': True,
            'gradientIntensity': 150,
            'motion': 'reduced',
        })
        self.assertTrue(prev['ok'])
        self.assertEqual(prev['appearance']['mode'], 'frosted')
        self.assertEqual(prev['appearance']['opacity'], 50)
        self.assertEqual(prev['appearance']['blur'], 30)
        self.assertEqual(prev['appearance']['gradientIntensity'], 100)
        self.assertEqual(prev['appearance']['motion'], 'reduced')
        self.assertEqual(len(self.saved_configs), saved_before)

        save = self.api.save_appearance({
            'mode': 'transparent',
            'opacity': 68,
            'blur': 26,
            'ambientGlow': True,
            'glassBorder': False,
            'gradientIntensity': 55,
            'motion': 'minimal',
        })
        self.assertTrue(save['ok'])
        self.assertGreater(len(self.saved_configs), saved_before)
        self.assertEqual(self.api.get_appearance()['mode'], 'transparent')
        self.assertEqual(self.api.get_appearance()['opacity'], 68)
        self.assertEqual(self.api.get_appearance()['blur'], 26)
        self.assertFalse(self.api.get_appearance()['glassBorder'])

        reset = self.api.reset_appearance()
        self.assertTrue(reset['ok'])
        self.assertEqual(reset['appearance']['mode'], 'solid')
        self.assertEqual(reset['appearance']['opacity'], 100)
        self.assertEqual(reset['appearance']['blur'], 0)
        self.assertEqual(reset['appearance']['motion'], 'full')

    def test_chat_history_crud_and_conversation_isolation(self):
        # 1. Send message in first conversation
        done1 = threading.Event()
        unsub1 = self.app.subscribe(lambda e: done1.set() if e.get('type') == 'generating' and not e.get('active') else None)
        res1 = self.api.send_message('First conversation about Python')
        self.assertTrue(res1['ok'])
        conv1_id = res1['conversationId']
        self.assertTrue(done1.wait(timeout=2.0))
        unsub1()

        # 2. Start New Chat -> clean context, separate conversation ID
        new_res = self.api.create_conversation()
        self.assertTrue(new_res['ok'])
        self.assertEqual(self.app.agent.conversation_history, [])

        done2 = threading.Event()
        unsub2 = self.app.subscribe(lambda e: done2.set() if e.get('type') == 'generating' and not e.get('active') else None)
        res2 = self.api.send_message('Second conversation about Rust')
        self.assertTrue(res2['ok'])
        conv2_id = res2['conversationId']
        self.assertNotEqual(conv1_id, conv2_id)
        self.assertTrue(done2.wait(timeout=2.0))
        unsub2()

        # 3. Switch back to conv1 -> exact messages and agent context restored (no mixing!)
        loaded1 = self.api.get_conversation(conv1_id)
        self.assertTrue(loaded1['ok'])
        self.assertEqual(loaded1['conversation']['title'], 'First conversation about Python')
        ctx_texts = [m['content'] for m in self.app.agent.conversation_history]
        self.assertTrue(any('Python' in t for t in ctx_texts))
        self.assertFalse(any('Rust' in t for t in ctx_texts))

        # 4. Rename, Pin, Search, Delete
        self.assertTrue(self.api.rename_conversation(conv1_id, 'Python Study')['ok'])
        self.assertTrue(self.api.pin_conversation(conv1_id, True)['ok'])
        listed = self.api.list_conversations()
        self.assertEqual(listed[0]['id'], conv1_id)
        self.assertEqual(listed[0]['title'], 'Python Study')
        self.assertTrue(listed[0]['isPinned'])

        found = self.api.search_conversations('Rust')
        self.assertEqual([c['id'] for c in found], [conv2_id])

        # 5. Switching conversations mid-generation must NOT contaminate the target conversation
        entered = threading.Event()
        release = threading.Event()

        def slow_process(text, on_tool_callback=None, is_voice_command=False,
                         on_status=None, cancel_event=None, max_iterations=10,
                         on_delta=None, on_reasoning=None):
            entered.set()
            release.wait(timeout=2.0)
            return 'late answer for conv1'

        self.app.agent.process = slow_process
        self.api.send_message('slow turn in conv1')
        self.assertTrue(entered.wait(timeout=2.0))

        # Switch to conv2 while conv1 is still generating
        self.assertTrue(self.api.get_conversation(conv2_id)['ok'])
        release.set()
        threading.Event().wait(0.05)

        conv2_msgs = [m['text'] for m in self.api.get_initial_state()['messages']]
        self.assertFalse(any('late answer for conv1' in t for t in conv2_msgs))

        # Delete active conversation -> returns to empty Home cleanly
        self.assertTrue(self.api.delete_conversation(conv2_id)['ok'])
        self.assertEqual([c['id'] for c in self.api.list_conversations()], [conv1_id])

    def test_save_language_and_open_external_url_security(self):
        # Language auto-saves independently without requiring full provider save
        lang_res = self.api.save_language('id')
        self.assertTrue(lang_res['ok'])
        self.assertEqual(lang_res['language'], 'id')
        self.assertEqual(self.app.config['language'], 'id')
        self.assertEqual(self.app.agent.language, 'id')

        bad_lang = self.api.save_language('klingon')
        self.assertFalse(bad_lang['ok'])

        # External link opener blocks unsafe schemes and allows https://
        self.assertFalse(self.api.open_external_url('javascript:alert(1)')['ok'])
        self.assertFalse(self.api.open_external_url('file:///C:/Windows/System32')['ok'])
        with patch('jarvis.ui.webview_app.webbrowser.open', return_value=True) as mock_open:
            ok_url = self.api.open_external_url('https://developer.mozilla.org/en-US/')
            self.assertTrue(ok_url['ok'])
            mock_open.assert_called_once_with('https://developer.mozilla.org/en-US/', new=2)


if __name__ == '__main__':
    unittest.main()
