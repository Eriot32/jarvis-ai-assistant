"""Unit tests for the PyWebView bridge and JarvisWebviewApp (Phase 2).

Uses stubbed voice hardware, a fake credential store, and a gated agent/controller
so tests never touch real audio devices, Windows Credential Manager, or network.
"""

import threading
import unittest
from unittest.mock import patch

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
                cancel_event=None, max_iterations=None):
        if on_status:
            on_status('AGENT_WAITING_MODEL')
        if on_tool_callback:
            on_tool_callback('system_info', {})
        self.last_spoken_response = self.reply
        return f'{self.reply} [{text}]'

    def reconfigure(self, api_key=None, base_url=None, model=None, provider=None):
        if provider is not None:
            self.provider_id = provider
        if model is not None:
            self.model = model
        if base_url is not None:
            self.base_url = base_url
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

        self.store = FakeStore({'openrouter': 'sk-secret-never-expose'})
        self.app = JarvisWebviewApp(
            start_voice=False,
            speaker_cls=FakeSpeaker,
            mic_cls=FakeMic,
            daemon_cls=FakeDaemon,
            agent_cls=FakeAgent,
            credential_store=self.store,
        )
        self.events = []
        self.app.subscribe(self.events.append)
        self.api: JarvisBridgeAPI = self.app.bridge

    def tearDown(self):
        self.app.shutdown()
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
        self.assertIn('Certainly, Master.', self.app.speaker.spoken[-1])

    def test_stop_generation_cancels_running_agent_and_drops_late_result(self):
        entered = threading.Event()
        release = threading.Event()
        seen_cancel = {}

        def slow_run(task, on_status=None, on_tool_callback=None,
                     cancel_event=None, max_iterations=20, is_voice_command=False):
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


if __name__ == '__main__':
    unittest.main()
