"""Unit tests for the PyWebView bridge and S1LF1WebviewApp (Phase 2).

Uses stubbed voice hardware, a fake credential store, and a gated agent/controller
so tests never touch real audio devices, Windows Credential Manager, or network.
"""

import os
import tempfile
import threading
import unittest
from unittest.mock import patch

from s1lf1.history.store import ChatHistoryStore
from s1lf1.ui.webview_app import S1LF1BridgeAPI, S1LF1WebviewApp, _auto_speech_text


class FakeSpeaker:
    def __init__(self, *args, **kwargs):
        self.spoken = []
        self.stop_calls = 0
        self.output_device_index = None
        self.output_device_name = kwargs.get('output_device_name') or 'Windows Default'
        self._on_speech_state = kwargs.get('on_speech_state')
        self.is_speaking = False

    def speak_async(self, text, *args, **kwargs):
        self.spoken.append(text)

    def speak(self, text, *args, **kwargs):
        self.spoken.append(text)

    def stop(self):
        self.stop_calls += 1
        self.is_speaking = False
        if self._on_speech_state:
            self._on_speech_state(False)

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
        self.start_calls = 0
        self.stop_calls = 0

    def set_muted(self, muted):
        self.is_muted = bool(muted)
        if self.on_status:
            self.on_status('MIC_MUTED' if self.is_muted else 'IDLE_LISTENING')

    def start(self):
        self.start_calls += 1
        self.started = True

    def stop(self):
        self.stop_calls += 1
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
        self.calls = []

    def process(self, text, on_tool_callback=None, is_voice_command=False, on_status=None,
                cancel_event=None, max_iterations=None, on_delta=None, on_reasoning=None):
        self.calls.append((text, bool(is_voice_command)))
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
            's1lf1.ui.webview_app.load_config',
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
            's1lf1.ui.webview_app.save_config',
            side_effect=lambda cfg: self.saved_configs.append(dict(cfg)),
        )
        self.apply_save_patch = patch(
            's1lf1.llm.manager.save_config',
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
        self.app = S1LF1WebviewApp(
            start_voice=True,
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
        self.api: S1LF1BridgeAPI = self.app.bridge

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
        self.assertEqual(state['messages'][0]['role'], 's1lf1')

    def test_emit_calls_frontend_dispatch_global_with_exact_case(self):
        # The frontend registers window.__S1LF1Dispatch; JS property names are
        # case-sensitive, so a lowercase call here silently never reaches the UI.
        calls = []

        class FakeWindow:
            def evaluate_js(self, script):
                calls.append(script)

        old_main, old_floating = self.app._main_window, self.app._floating_window
        try:
            self.app._main_window = FakeWindow()
            self.app._floating_window = FakeWindow()
            self.app._emit({'type': 'status', 'status': 'IDLE_LISTENING'})
        finally:
            self.app._main_window, self.app._floating_window = old_main, old_floating

        self.assertEqual(len(calls), 2)
        for script in calls:
            self.assertIn('window.__S1LF1Dispatch && window.__S1LF1Dispatch(', script)

    def test_emit_audio_frame_calls_frontend_audio_global_with_exact_case(self):
        calls = []

        class FakeWindow:
            def evaluate_js(self, script):
                calls.append(script)

        old_main, old_floating = self.app._main_window, self.app._floating_window
        try:
            self.app._main_window = FakeWindow()
            self.app._floating_window = FakeWindow()
            self.app._emit_audio_frame({'rms': 0.5, 'bands': [0.1, 0.2]})
        finally:
            self.app._main_window, self.app._floating_window = old_main, old_floating

        self.assertEqual(len(calls), 2)
        for script in calls:
            self.assertIn('window.__S1LF1Audio && window.__S1LF1Audio(', script)

    def test_chat_submission_streams_events_and_speaks_reply(self):
        done = threading.Event()
        self.app.subscribe(lambda e: done.set() if e.get('type') == 'generating' and not e.get('active') else None)

        res = self.api.send_message('hello s1lf1')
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
        self.assertEqual(state['messages'][1]['text'], 'hello s1lf1')
        self.assertIn('Certainly, Master. [hello s1lf1]', state['messages'][2]['text'])
        self.assertEqual(self.app.speaker.spoken, [])

    def test_voice_submission_autospeaks_reply(self):
        done = threading.Event()
        self.app.subscribe(lambda e: done.set() if e.get('type') == 'generating' and not e.get('active') else None)

        res = self.api.send_message('hello s1lf1', via_voice=True)
        self.assertTrue(res['ok'])
        self.assertTrue(done.wait(timeout=2.0))

        self.assertIn('Certainly, Master.', self.app.speaker.spoken[-1])

    def test_voice_submission_autospeaks_a_short_reply_in_full(self):
        done = threading.Event()
        self.app.subscribe(lambda e: done.set() if e.get('type') == 'generating' and not e.get('active') else None)
        self.app.agent.reply = 'Done, Master. Everything else stays on screen.'

        self.assertTrue(self.api.send_message('hello s1lf1', via_voice=True)['ok'])
        self.assertTrue(done.wait(timeout=2.0))

        self.assertEqual(self.app.speaker.spoken[-1], 'Done, Master. Everything else stays on screen.')

    def test_voice_submission_autospeaks_the_summary_of_a_long_reply(self):
        done = threading.Event()
        self.app.subscribe(lambda e: done.set() if e.get('type') == 'generating' and not e.get('active') else None)
        self.app.agent.reply = 'Short summary of the answer.\n\n' + ' '.join(['detail'] * 120)

        self.assertTrue(self.api.send_message('hello s1lf1', via_voice=True)['ok'])
        self.assertTrue(done.wait(timeout=2.0))

        self.assertEqual(self.app.speaker.spoken[-1], 'Short summary of the answer.')

    def test_auto_speech_text_reads_short_replies_and_summaries(self):
        self.assertEqual(_auto_speech_text('All good, Master.'), 'All good, Master.')
        self.assertEqual(
            _auto_speech_text('Summary line.\n\n' + ' '.join(['detail'] * 120)),
            'Summary line.',
        )
        long_paragraph = 'First bit here. ' + ' '.join(['detail'] * 120)
        self.assertEqual(_auto_speech_text(long_paragraph), 'First bit here.')

    def test_speak_text_marks_the_reply_so_it_can_be_stopped(self):
        def speak_async(text, *args, **kwargs):
            self.app.speaker.spoken.append(text)

        self.app.speaker.speak_async = speak_async

        res = self.api.speak_text('Hello there, Master.', 'msg-1')
        self.assertEqual(res, {'ok': True, 'message': 'Speaking.'})
        self.assertEqual(self.app.speaker.spoken[-1], 'Hello there, Master.')
        speech = [e for e in self.events if e.get('type') == 'speech']
        self.assertEqual(speech[-1], {'type': 'speech', 'id': 'msg-1', 'active': True})

        self.api.stop_speech()
        speech = [e for e in self.events if e.get('type') == 'speech']
        self.assertEqual(speech[-1], {'type': 'speech', 'id': 'msg-1', 'active': False})

    def test_shutdown_stops_speech_and_marks_unfinished_reply_failed(self):
        conv = self.history_store.create_conversation('Shutdown check')
        saved = self.history_store.append_message(
            conv['id'], 's1lf1', 'Half an answer', status='streaming'
        )
        self.app._append_message(
            's1lf1', 'Half an answer', pending=True, message_id=saved['id'], status='streaming'
        )
        self.app._is_busy = True

        self.app.shutdown()

        self.assertEqual(self.app.speaker.stop_calls, 1)
        self.assertFalse(self.app._is_busy)
        live = next(m for m in self.app._messages if m['id'] == saved['id'])
        self.assertEqual(live['status'], 'failed')
        self.assertNotIn('pending', live)
        stored = next(
            m for m in self.history_store.get_conversation(conv['id'])['messages']
            if m['id'] == saved['id']
        )
        self.assertEqual(stored['status'], 'failed')

    def test_stop_speech_restores_the_icon_when_the_engine_fails(self):
        def boom():
            raise RuntimeError('audio engine stuck')

        self.app._speech_message_id = 'msg-1'
        self.app.speaker.stop = boom

        self.assertEqual(self.api.stop_speech(), {'ok': True, 'message': 'Speech stopped.'})
        speech = [e for e in self.events if e.get('type') == 'speech']
        self.assertEqual(speech[-1], {'type': 'speech', 'id': 'msg-1', 'active': False})

    def test_speak_text_rejects_an_empty_reply(self):
        self.assertEqual(
            self.api.speak_text('  ', 'msg-1'),
            {'ok': False, 'message': 'Nothing to speak.'},
        )
        self.assertEqual(self.app.speaker.spoken, [])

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
        self.assertEqual(init['appearance']['mode'], 'transparent')
        self.assertEqual(init['appearance']['opacity'], 50)
        self.assertEqual(init['appearance']['blur'], 26)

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
        self.assertEqual(reset['appearance']['mode'], 'transparent')
        self.assertEqual(reset['appearance']['opacity'], 50)
        self.assertEqual(reset['appearance']['blur'], 26)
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
        with patch('s1lf1.ui.webview_app.webbrowser.open', return_value=True) as mock_open:
            ok_url = self.api.open_external_url('https://developer.mozilla.org/en-US/')
            self.assertTrue(ok_url['ok'])
            mock_open.assert_called_once_with('https://developer.mozilla.org/en-US/', new=2)

    def test_window_controls_bridge_and_state_sync(self):
        init = self.api.get_initial_state()
        self.assertIn('windowMaximized', init)
        self.assertFalse(init['windowMaximized'])

        rect_res = self.api.window_set_max_button_rect({
            'left': 1080, 'top': 4, 'right': 1126, 'bottom': 36, 'dpr': 1.25
        })
        self.assertTrue(rect_res['ok'])

        events = []
        unsub = self.app.subscribe(events.append)
        try:
            max_res = self.api.window_toggle_maximize()
            self.assertTrue(max_res['ok'])
            self.assertTrue(max_res['maximized'])
            self.assertTrue(self.api.get_initial_state()['windowMaximized'])
            self.app._native_win.flush_pending_state(timeout=1.0)
            self.assertTrue(any(e.get('type') == 'window_state' and e.get('maximized') is True for e in events))

            rest_res = self.api.window_toggle_maximize()
            self.assertTrue(rest_res['ok'])
            self.assertFalse(rest_res['maximized'])
            self.assertFalse(self.api.get_initial_state()['windowMaximized'])
            self.app._native_win.flush_pending_state(timeout=1.0)
            self.assertTrue(any(e.get('type') == 'window_state' and e.get('maximized') is False for e in events))

            min_res = self.api.window_minimize()
            self.assertTrue(min_res['ok'])

            close_res = self.api.window_close()
            self.assertTrue(close_res['ok'])
        finally:
            unsub()

    def test_native_window_controller_win32_messages(self):
        import ctypes
        from s1lf1.ui.native_window import (
            HTBOTTOM,
            HTBOTTOMLEFT,
            HTBOTTOMRIGHT,
            HTCAPTION,
            HTCLIENT,
            HTLEFT,
            HTMAXBUTTON,
            HTRIGHT,
            HTTOP,
            HTTOPLEFT,
            HTTOPRIGHT,
            HTTRANSPARENT,
            NCCALCSIZE_PARAMS,
            NativeWindowController,
            WM_DPICHANGED,
            WM_NCCALCSIZE,
            WM_NCHITTEST,
            WM_NCLBUTTONDOWN,
            WM_NCLBUTTONUP,
            WM_NCMOUSELEAVE,
            WM_NCMOUSEMOVE,
            WM_SIZE,
            WS_CAPTION,
            WS_MAXIMIZEBOX,
            WS_MINIMIZEBOX,
            WS_SYSMENU,
            WS_THICKFRAME,
            compute_frameless_style,
            pack_lparam_point,
        )

        # 0. Frameless style preserves WS_CAPTION | WS_THICKFRAME | WS_MINIMIZEBOX | WS_MAXIMIZEBOX
        #    and strips WS_SYSMENU so DWM does not composite duplicate native caption glyphs
        styled = compute_frameless_style(0x16CF0000)
        self.assertTrue(bool(styled & WS_CAPTION))
        self.assertTrue(bool(styled & WS_THICKFRAME))
        self.assertTrue(bool(styled & WS_MINIMIZEBOX))
        self.assertTrue(bool(styled & WS_MAXIMIZEBOX))
        self.assertFalse(bool(styled & WS_SYSMENU))

        state_events = []
        ctrl = NativeWindowController(on_state_changed=lambda s: state_events.append(dict(s)))
        ctrl._hwnd = 1001
        ctrl._dpi = 96
        ctrl._cx_frame = 8
        ctrl._cy_frame = 8
        ctrl._top_resize_px = 4
        ctrl._win_rect_provider = lambda _h: (100, 100, 900, 700)
        ctrl._client_rect_provider = lambda _h: (0, 0, 784, 592)
        ctrl._screen_to_client_provider = lambda _h, sx, sy: (sx - 108, sy - 104)
        ctrl._is_zoomed_provider = lambda _h: ctrl._is_maximized

        # 1. WM_NCCALCSIZE removes top title bar when unmaximized, adds cy_frame when maximized
        params = NCCALCSIZE_PARAMS()
        params.rgrc[0].left = 100
        params.rgrc[0].top = 100
        params.rgrc[0].right = 900
        params.rgrc[0].bottom = 700

        def fake_def_proc(_old, _h, msg, _wp, lp):
            if msg == WM_NCCALCSIZE:
                p = ctypes.cast(lp, ctypes.POINTER(NCCALCSIZE_PARAMS)).contents
                p.rgrc[0].left += 8
                p.rgrc[0].top += 31
                p.rgrc[0].right -= 8
                p.rgrc[0].bottom -= 8
                return 0
            return HTCLIENT

        ctrl._call_old_proc = fake_def_proc
        res_nc = ctrl._handle_top_message(1001, WM_NCCALCSIZE, 1, ctypes.addressof(params))
        self.assertEqual(res_nc, 0)
        self.assertEqual(params.rgrc[0].top, 100)
        self.assertEqual(params.rgrc[0].left, 108)

        ctrl._is_maximized = True
        params.rgrc[0].top = 100
        ctrl._handle_top_message(1001, WM_NCCALCSIZE, 1, ctypes.addressof(params))
        self.assertEqual(params.rgrc[0].top, 108)
        ctrl._is_maximized = False

        # 2. Top edge and top corners hit-test on top window
        self.assertEqual(
            ctrl._handle_top_message(1001, WM_NCHITTEST, 0, pack_lparam_point(300, 102)),
            HTTOP,
        )
        self.assertEqual(
            ctrl._handle_top_message(1001, WM_NCHITTEST, 0, pack_lparam_point(104, 102)),
            HTTOPLEFT,
        )
        self.assertEqual(
            ctrl._handle_top_message(1001, WM_NCHITTEST, 0, pack_lparam_point(896, 102)),
            HTTOPRIGHT,
        )

        # 3. Maximize button hit-test & child Chrome_WidgetWin_0 hit-test
        ctrl.set_max_button_rect({'left': 680, 'top': 4, 'right': 726, 'bottom': 36, 'dpr': 1.0})
        # Client point (700, 20) -> Screen point (808, 124)
        self.assertEqual(
            ctrl._handle_top_message(1001, WM_NCHITTEST, 0, pack_lparam_point(808, 124)),
            HTMAXBUTTON,
        )
        self.assertEqual(
            ctrl._handle_child_message(2002, WM_NCHITTEST, 0, pack_lparam_point(808, 124)),
            HTMAXBUTTON,
        )
        self.assertEqual(
            ctrl._handle_child_message(2002, WM_NCHITTEST, 0, pack_lparam_point(300, 102)),
            HTTRANSPARENT,
        )

        # 4. Hovering & clicking HTMAXBUTTON emits state and toggles maximize without blocking
        ctrl._handle_top_message(1001, WM_NCMOUSEMOVE, HTMAXBUTTON, pack_lparam_point(808, 124))
        if hasattr(ctrl, 'flush_pending_state'):
            ctrl.flush_pending_state(timeout=1.0)
        self.assertTrue(any(e.get('maxHover') is True for e in state_events))

        self.assertEqual(
            ctrl._handle_top_message(1001, WM_NCLBUTTONDOWN, HTMAXBUTTON, pack_lparam_point(808, 124)),
            0,
        )
        toggled = []
        ctrl.toggle_maximize = lambda: toggled.append(True) or True
        self.assertEqual(
            ctrl._handle_top_message(1001, WM_NCLBUTTONUP, HTMAXBUTTON, pack_lparam_point(808, 124)),
            0,
        )
        self.assertEqual(len(toggled), 1)

        ctrl._handle_top_message(1001, WM_NCMOUSELEAVE, 0, 0)
        if hasattr(ctrl, 'flush_pending_state'):
            ctrl.flush_pending_state(timeout=1.0)
        self.assertTrue(any(e.get('maxHover') is False for e in state_events))

        # 5. Child Chrome_WidgetWin_0 non-client mouse messages also emit hover and toggle maximize
        state_events.clear()
        ctrl._handle_child_message(2002, WM_NCMOUSEMOVE, HTMAXBUTTON, pack_lparam_point(808, 124))
        ctrl.flush_pending_state(timeout=1.0)
        self.assertTrue(any(e.get('maxHover') is True for e in state_events))
        self.assertEqual(
            ctrl._handle_child_message(2002, WM_NCLBUTTONDOWN, HTMAXBUTTON, pack_lparam_point(808, 124)),
            0,
        )
        self.assertEqual(
            ctrl._handle_child_message(2002, WM_NCLBUTTONUP, HTMAXBUTTON, pack_lparam_point(808, 124)),
            0,
        )
        self.assertEqual(len(toggled), 2)
        ctrl._handle_child_message(2002, WM_NCMOUSELEAVE, 0, 0)
        ctrl.flush_pending_state(timeout=1.0)
        self.assertTrue(any(e.get('maxHover') is False for e in state_events))
        ctrl.detach()

    def test_native_window_async_state_dispatch_prevents_ui_thread_deadlock(self):
        import time
        from s1lf1.ui.native_window import (
            HTCLIENT,
            HTMAXBUTTON,
            NativeWindowController,
            WM_NCMOUSELEAVE,
            WM_NCMOUSEMOVE,
            WM_SIZE,
            WS_CAPTION,
            WS_MAXIMIZEBOX,
            WS_MINIMIZEBOX,
            WS_SYSMENU,
            WS_THICKFRAME,
            compute_frameless_style,
            pack_lparam_point,
        )

        # 0. Frameless style preserves WS_CAPTION | WS_THICKFRAME | WS_MINIMIZEBOX | WS_MAXIMIZEBOX
        #    and strips WS_SYSMENU so DWM does not composite duplicate native caption glyphs
        styled = compute_frameless_style(0x16CF0000)
        self.assertTrue(bool(styled & WS_CAPTION))
        self.assertTrue(bool(styled & WS_THICKFRAME))
        self.assertTrue(bool(styled & WS_MINIMIZEBOX))
        self.assertTrue(bool(styled & WS_MAXIMIZEBOX))
        self.assertFalse(bool(styled & WS_SYSMENU))

        ui_thread_id = threading.get_ident()
        ui_message_pump_ready = threading.Event()
        dispatched_events = []
        callback_threads = []
        callback_errors = []
        zoomed_state = [False]

        def simulated_pywebview_evaluate_js(patch):
            callback_threads.append(threading.get_ident())
            # PyWebView evaluate_js() blocks until the WinForms UI STA thread
            # returns from WndProc and pumps its SynchronizationContext queue.
            # If called synchronously on ui_thread_id, ui_message_pump_ready is
            # never set and this waits until timeout (simulating the deadlock).
            if not ui_message_pump_ready.wait(timeout=0.35):
                err = RuntimeError('Deadlock detected: evaluate_js blocked UI thread inside WndProc')
                callback_errors.append(err)
                raise err
            dispatched_events.append(dict(patch))

        ctrl = NativeWindowController(on_state_changed=simulated_pywebview_evaluate_js)
        ctrl._hwnd = 1001
        ctrl._win_rect_provider = lambda _h: (100, 100, 900, 700)
        ctrl._client_rect_provider = lambda _h: (0, 0, 784, 592)
        ctrl._screen_to_client_provider = lambda _h, sx, sy: (sx - 108, sy - 104)
        ctrl._is_zoomed_provider = lambda _h: zoomed_state[0]
        ctrl._call_old_proc = lambda *_a: HTCLIENT

        # Calling _handle_top_message on the UI thread must return immediately
        # BEFORE simulated_pywebview_evaluate_js completes.
        ctrl._handle_top_message(1001, WM_NCMOUSEMOVE, HTMAXBUTTON, pack_lparam_point(808, 124))
        zoomed_state[0] = True
        ctrl._handle_top_message(1001, WM_SIZE, 2, 0)

        # No deadlock error may occur inside _handle_top_message
        self.assertEqual(callback_errors, [])

        # Now the UI thread has returned from WndProc and pumps its message queue:
        ui_message_pump_ready.set()
        self.assertTrue(hasattr(ctrl, 'flush_pending_state') and ctrl.flush_pending_state(timeout=1.0))
        self.assertEqual(callback_errors, [])

        self.assertTrue(len(callback_threads) >= 1)
        for tid in callback_threads:
            self.assertNotEqual(tid, ui_thread_id)

        merged = {}
        for item in dispatched_events:
            merged.update(item)
        self.assertEqual(merged.get('maxHover'), True)
        self.assertEqual(merged.get('maximized'), True)

        # Rapid duplicate/oscillating WM_SIZE and WM_NCMOUSEMOVE events coalesce
        # while the dispatcher is gated, avoiding unbounded growth or duplicate emits.
        dispatched_events.clear()
        ui_message_pump_ready.clear()

        for i in range(40):
            zoomed_state[0] = (i % 2 == 1)
            ctrl._handle_top_message(1001, WM_SIZE, 0, 0)
            ctrl._handle_top_message(
                1001,
                WM_NCMOUSEMOVE,
                HTMAXBUTTON if (i % 2 == 0) else HTCLIENT,
                pack_lparam_point(808, 124),
            )
        # Final state settles on unmaximized (False) and WM_NCMOUSELEAVE (False)
        zoomed_state[0] = False
        ctrl._handle_top_message(1001, WM_SIZE, 0, 0)
        ctrl._handle_top_message(1001, WM_NCMOUSELEAVE, 0, 0)

        ui_message_pump_ready.set()
        self.assertTrue(ctrl.flush_pending_state(timeout=1.0))
        # Must coalesce to at most 2 dispatches (one in-flight + one coalesced batch)
        self.assertLessEqual(len(dispatched_events), 2)
        final_merged = {}
        for item in dispatched_events:
            final_merged.update(item)
        self.assertEqual(final_merged, {'maximized': False, 'maxHover': False})

        # Duplicate identical state is suppressed
        dispatched_events.clear()
        zoomed_state[0] = False
        ctrl._handle_top_message(1001, WM_SIZE, 0, 0)
        self.assertTrue(ctrl.flush_pending_state(timeout=1.0))
        self.assertEqual(dispatched_events, [])

        # Detach cancels pending notifications and prevents post-shutdown callbacks
        ui_message_pump_ready.clear()
        zoomed_state[0] = True
        ctrl._handle_top_message(1001, WM_SIZE, 2, 0)
        ctrl.detach()
        ui_message_pump_ready.set()
        time.sleep(0.05)
        self.assertEqual(dispatched_events, [])

    def test_voice_assistant_toggle_lifecycle_and_persistence(self):
        # 1. --no-voice (start_voice=False) is an explicit runtime override and must NOT
        #    mutate saved config['voice_enabled'] (which stays True by default).
        no_voice_app = S1LF1WebviewApp(
            start_voice=False,
            speaker_cls=FakeSpeaker,
            mic_cls=FakeMic,
            daemon_cls=FakeDaemon,
            agent_cls=FakeAgent,
            credential_store=self.store,
            history_store=self.history_store,
        )
        try:
            nv_init = no_voice_app.get_initial_state()
            self.assertFalse(nv_init['voiceEnabled'])
            self.assertEqual(nv_init['status'], 'VOICE_OFF')
            no_voice_app.start_background_services()
            self.assertFalse(no_voice_app.voice_daemon.started)
            self.assertEqual(no_voice_app.speaker.spoken, [])
            # Saved configs list was not mutated by --no-voice startup
            self.assertEqual(self.saved_configs, [])
        finally:
            no_voice_app.shutdown()

        # 2. Normal startup has voiceEnabled=True
        init = self.api.get_initial_state()
        self.assertTrue(init['voiceEnabled'])
        self.assertEqual(init['status'], 'IDLE_LISTENING')

        # 3. Turning Voice Assistant ON is idempotent and persists voice_enabled=True
        events = []
        unsub = self.app.subscribe(events.append)
        try:
            res_on = self.api.set_voice_enabled(True)
            self.assertTrue(res_on['ok'])
            self.assertTrue(res_on['enabled'])
            self.assertTrue(self.app.voice_daemon.started)
            self.assertTrue(self.saved_configs[-1]['voice_enabled'])
            self.assertEqual(self.api.get_initial_state()['status'], 'IDLE_LISTENING')
            self.assertTrue(any(e == {'type': 'voice_enabled', 'enabled': True} for e in events))

            # 4. Mic mute stays independent while Voice Assistant is ON
            self.api.set_mic_muted(True)
            self.assertTrue(self.app.voice_daemon.is_muted)
            self.assertEqual(self.api.get_initial_state()['status'], 'MIC_MUTED')

            # 5. Turning Voice Assistant OFF stops daemon, stops active TTS, persists voice_enabled=False,
            #    and preserves mic_muted preference independently.
            self.app.speaker.is_speaking = True
            prev_stops = self.app.speaker.stop_calls
            res_off = self.api.set_voice_enabled(False)
            self.assertTrue(res_off['ok'])
            self.assertFalse(res_off['enabled'])
            self.assertFalse(self.app.voice_daemon.started)
            self.assertEqual(self.app.speaker.stop_calls, prev_stops + 1)
            self.assertFalse(self.app.speaker.is_speaking)
            self.assertFalse(self.saved_configs[-1]['voice_enabled'])
            self.assertTrue(self.app.voice_daemon.is_muted)
            self.assertEqual(self.api.get_initial_state()['status'], 'VOICE_OFF')

            # Repeated OFF is safe & idempotent
            res_off2 = self.api.set_voice_enabled(False)
            self.assertTrue(res_off2['ok'])
            self.assertFalse(res_off2['enabled'])

            # Push-to-talk and voice commands are blocked when Voice Assistant is OFF
            ptt = self.api.push_to_talk()
            self.assertFalse(ptt['ok'])
            self.app._on_voice_command('open notepad')
            self.assertEqual(self.app.agent.calls, [])

            # 6. Text chat still works cleanly when Voice Assistant is OFF, without triggering TTS!
            self.app.speaker.spoken.clear()
            done = threading.Event()
            unsub_gen = self.app.subscribe(
                lambda e: done.set() if e.get('type') == 'generating' and not e.get('active') else None
            )
            try:
                send_res = self.api.send_message('hello while voice is off')
                self.assertTrue(send_res['ok'])
                self.assertTrue(done.wait(timeout=2.0))
            finally:
                unsub_gen()
            self.assertEqual(len(self.app.agent.calls), 1)
            self.assertEqual(self.app.speaker.spoken, [])
        finally:
            unsub()

        # 7. Saved preference survives restart (start_voice=True honors saved voice_enabled=False)
        persisted_cfg = dict(self.saved_configs[-1])
        with patch('s1lf1.ui.webview_app.load_config', return_value=persisted_cfg):
            app2 = S1LF1WebviewApp(
                start_voice=True,
                speaker_cls=FakeSpeaker,
                mic_cls=FakeMic,
                daemon_cls=FakeDaemon,
                agent_cls=FakeAgent,
                credential_store=self.store,
                history_store=self.history_store,
            )
            try:
                self.assertFalse(app2.get_initial_state()['voiceEnabled'])
                app2.start_background_services()
                self.assertFalse(app2.voice_daemon.started)
                self.assertEqual(app2.speaker.spoken, [])
            finally:
                app2.shutdown()

    def test_real_voice_daemon_idempotency_and_rapid_toggle(self):
        import queue as _queue
        import time
        from s1lf1.voice import S1LF1VoiceDaemon

        class BlockingMic:
            def __init__(self):
                self._running = False
                self.last_error = ''

            def capture_utterance(self, **_kwargs):
                time.sleep(0.03)
                return b'pcm' if self._running else b''

            def transcribe(self, _audio):
                return 's1lf1 open notepad'

        class StubSpeaker:
            def __init__(self):
                self.is_speaking = False
                self._queue = _queue.Queue()

            def speak_async(self, _text):
                pass

            def speak(self, _text):
                pass

        forwarded = []
        daemon = S1LF1VoiceDaemon(
            mic_manager=BlockingMic(),
            speaker=StubSpeaker(),
            on_command=forwarded.append,
        )
        try:
            # Repeated start() must not create duplicate daemon threads
            daemon.start()
            first_thread = daemon._thread
            daemon.start()
            daemon.start()
            self.assertIs(daemon._thread, first_thread)
            self.assertTrue(first_thread.is_alive())

            # Rapid ON/OFF switching must not race or forward commands after final stop()
            for _ in range(8):
                daemon.stop()
                daemon.start()
            daemon.stop()
            daemon.stop()
            count_at_stop = len(forwarded)
            time.sleep(0.08)
            self.assertFalse(daemon.is_active)
            self.assertEqual(len(forwarded), count_at_stop)
        finally:
            daemon.stop()

    def test_character_size_independent_clamping_persistence_and_floating_resize(self):
        from s1lf1.ui.webview_app import _floating_window_dimensions

        # Default sizes are locked to 140%
        init_app = self.api.get_appearance()
        self.assertEqual(init_app['dashboardAvatarSize'], 140)
        self.assertEqual(init_app['floatingCompanionSize'], 140)

        # Clamping bounds (70..140) and independence
        events = []
        unsub = self.app.subscribe(events.append)
        try:
            res1 = self.api.save_appearance({
                'dashboardAvatarSize': 180,
                'floatingCompanionSize': 100,
            })
            self.assertTrue(res1['ok'])
            self.assertEqual(res1['appearance']['dashboardAvatarSize'], 140)
            self.assertEqual(res1['appearance']['floatingCompanionSize'], 100)

            res2 = self.api.save_appearance({
                'dashboardAvatarSize': 140,
                'floatingCompanionSize': 40,
            })
            self.assertTrue(res2['ok'])
            self.assertEqual(res2['appearance']['dashboardAvatarSize'], 140)
            self.assertEqual(res2['appearance']['floatingCompanionSize'], 70)
            self.assertTrue(
                any(
                    e.get('type') == 'appearance'
                    and e.get('appearance', {}).get('floatingCompanionSize') == 70
                    for e in events
                )
            )
        finally:
            unsub()

        # Saved values survive restart
        persisted = dict(self.saved_configs[-1])
        self.assertEqual(persisted['appearance']['dashboard_avatar_size'], 140)
        self.assertEqual(persisted['appearance']['floating_companion_size'], 70)
        with patch('s1lf1.ui.webview_app.load_config', return_value=persisted):
            app2 = S1LF1WebviewApp(
                start_voice=False,
                speaker_cls=FakeSpeaker,
                mic_cls=FakeMic,
                daemon_cls=FakeDaemon,
                agent_cls=FakeAgent,
                credential_store=self.store,
                history_store=self.history_store,
            )
            try:
                restored = app2.get_appearance()
                self.assertEqual(restored['dashboardAvatarSize'], 140)
                self.assertEqual(restored['floatingCompanionSize'], 70)
            finally:
                app2.shutdown()

        # Floating companion window dimensions scale proportionally while keeping dock/popover room
        w70, h70 = _floating_window_dimensions(70)
        w100, h100 = _floating_window_dimensions(100)
        w140, h140 = _floating_window_dimensions(140)
        self.assertEqual((w100, h100), (340, 520))
        self.assertGreaterEqual(w70, 310)
        self.assertLess(h70, h100)
        self.assertGreater(w140, w100)
        self.assertGreater(h140, h100)

        # Reset restores both to locked default (140%)
        reset_res = self.api.reset_appearance()
        self.assertEqual(reset_res['appearance']['dashboardAvatarSize'], 140)
        self.assertEqual(reset_res['appearance']['floatingCompanionSize'], 140)

    def test_tier2_approval_bridge_approve_deny_switch_and_shutdown(self):
        import threading
        import time
        from s1lf1.tools import execute_tool, registry

        executed = []
        fake_cmd = registry.Tool(
            name='run_command',
            schema={'function': {'name': 'run_command'}},
            fn=lambda command: executed.append(command) or f'ran:{command}',
        )

        events = []
        unsub = self.app.subscribe(events.append)
        try:
            with patch.dict(registry._REGISTRY, {'run_command': fake_cmd}):
                # 1. Approve flow
                result_holder = []
                worker = threading.Thread(
                    target=lambda: result_holder.append(execute_tool('run_command', {'command': 'hostname'})),
                    daemon=True,
                )
                worker.start()

                deadline = time.time() + 2.0
                req_evt = None
                while time.time() < deadline and req_evt is None:
                    req_evt = next((e for e in events if e.get('type') == 'approval_request'), None)
                    if req_evt is None:
                        time.sleep(0.02)

                self.assertIsNotNone(req_evt)
                req_id = req_evt['request']['requestId']
                self.assertEqual(req_evt['request']['toolName'], 'run_command')
                self.assertEqual(executed, [])  # Never executes before approval

                res_ok = self.api.resolve_tool_approval(req_id, True)
                self.assertTrue(res_ok['ok'])
                worker.join(timeout=2.0)
                self.assertEqual(executed, ['hostname'])
                self.assertEqual(result_holder, ['ran:hostname'])
                self.assertTrue(any(e.get('type') == 'approval_resolved' and e.get('requestId') == req_id for e in events))

                # 2. Conversation switch cancels pending approval & denies
                events.clear()
                executed.clear()
                switch_holder = []
                worker2 = threading.Thread(
                    target=lambda: switch_holder.append(execute_tool('run_command', {'command': 'whoami'})),
                    daemon=True,
                )
                worker2.start()

                deadline = time.time() + 2.0
                req_evt2 = None
                while time.time() < deadline and req_evt2 is None:
                    req_evt2 = next((e for e in events if e.get('type') == 'approval_request'), None)
                    if req_evt2 is None:
                        time.sleep(0.02)
                self.assertIsNotNone(req_evt2)

                self.api.create_conversation()
                worker2.join(timeout=2.0)
                self.assertEqual(executed, [])
                self.assertTrue(switch_holder and 'Permission denied' in switch_holder[0])
        finally:
            unsub()


if __name__ == '__main__':
    unittest.main()
