import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from s1lf1 import tts
from s1lf1.tts import (
    CODE_IN_CHAT,
    EDGE_FALLBACK_NOTICE,
    EdgeTTSEngine,
    MciMp3Player,
    SpeechSynthesisError,
    clean_for_speech,
    split_sentences,
)
from s1lf1.voice import ButlerSpeaker


def _wait_for_empty(directory, timeout=1.0, settle=0.15):
    """Wait for cleanup, including producers still finishing after cancellation."""
    deadline = time.time() + timeout
    empty_since = None
    while time.time() < deadline:
        if os.listdir(directory):
            empty_since = None
        else:
            empty_since = empty_since or time.time()
            if time.time() - empty_since >= settle:
                return []
        time.sleep(0.01)
    return os.listdir(directory)


class CleanForSpeechTests(unittest.TestCase):
    def test_markdown_and_urls_become_speakable(self):
        text = (
            '## Result\n'
            '**Done** - see [the docs](https://example.com/page) or '
            'https://github.com/openai/example. 👍'
        )
        cleaned = clean_for_speech(text, 'en')
        self.assertIn('Result', cleaned)
        self.assertIn('Done', cleaned)
        self.assertIn('the docs', cleaned)
        self.assertIn('GitHub', cleaned)
        self.assertNotIn('http', cleaned)
        self.assertNotIn('**', cleaned)
        self.assertNotIn('#', cleaned)
        self.assertNotIn('👍', cleaned)

    def test_code_fence_is_replaced_with_a_short_notice(self):
        text = 'Here you go.\n```python\nprint("hi")\n```\nDone.'
        self.assertIn(CODE_IN_CHAT['en'], clean_for_speech(text, 'en'))
        self.assertIn(CODE_IN_CHAT['id'], clean_for_speech(text, 'id'))
        self.assertNotIn('print', clean_for_speech(text, 'en'))

    def test_inline_code_keeps_its_content(self):
        cleaned = clean_for_speech('Run `python main.py` now.', 'en')
        self.assertIn('python main.py', cleaned)
        self.assertNotIn('`', cleaned)

    def test_table_syntax_is_flattened(self):
        text = '| Name | Value |\n| --- | --- |\n| CPU | 42 |'
        cleaned = clean_for_speech(text, 'en')
        self.assertIn('Name, Value', cleaned)
        self.assertIn('CPU, 42', cleaned)
        self.assertNotIn('|', cleaned)

    def test_latex_math_is_spoken_plainly(self):
        cleaned = clean_for_speech('Solve $f(x+y)=f(x)+f(y)+xy$.\n\n$$\\frac{x}{2} + c$$', 'en')
        self.assertNotIn('$', cleaned)
        self.assertNotIn('\\', cleaned)
        self.assertNotIn('{', cleaned)
        self.assertIn('f(x+y)=f(x)+f(y)+xy', cleaned)

    def test_currency_is_not_mistaken_for_math(self):
        self.assertIn('$5', clean_for_speech('It costs $5 today.', 'en'))

    def test_name_is_spoken_as_silfi(self):
        cleaned = clean_for_speech('This is S1LF1, your assistant.', 'en')
        self.assertIn('SILFI', cleaned)
        self.assertNotIn('S1LF1', cleaned)
        self.assertNotIn('s1lf1', cleaned.lower())

    def test_numbers_are_left_readable(self):
        cleaned = clean_for_speech('Set it to 3.5 seconds on 2 devices.', 'en')
        self.assertIn('3.5', cleaned)
        self.assertIn('2', cleaned)

    def test_empty_input(self):
        self.assertEqual(clean_for_speech('', 'en'), '')
        self.assertEqual(clean_for_speech(None, 'en'), '')


class SplitSentencesTests(unittest.TestCase):
    def test_sentence_order_is_preserved(self):
        self.assertEqual(
            split_sentences('First one. Second one! Third one?'),
            ['First one.', 'Second one!', 'Third one?'],
        )

    def test_long_sentence_is_split_below_limit(self):
        text = 'word ' * 100
        parts = split_sentences(text, max_chars=80)
        self.assertGreater(len(parts), 1)
        self.assertTrue(all(len(part) <= 80 for part in parts))
        self.assertEqual(' '.join(parts).split(), text.split())

    def test_blank_text_has_no_sentences(self):
        self.assertEqual(split_sentences('   '), [])


class FakePlayer:
    def __init__(self, block_first=False):
        self.played = []
        self.active = 0
        self.max_active = 0
        self.started = threading.Event()
        self.release_first = threading.Event()
        self.block_first = block_first
        self.lock = threading.Lock()

    def play(self, path, token=None):
        with self.lock:
            self.played.append(os.path.basename(path))
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        try:
            if self.block_first and len(self.played) == 1:
                self.started.set()
                self.release_first.wait(5)
        finally:
            with self.lock:
                self.active -= 1

    def stop(self):
        with self.lock:
            active = self.active
        if active:
            self.release_first.set()


def _write_temp_file(directory, name, content=b'audio'):
    path = os.path.join(directory, name)
    with open(path, 'wb') as handle:
        handle.write(content)
    return path


class EdgeTTSEngineTests(unittest.TestCase):
    def test_voice_per_language(self):
        engine = EdgeTTSEngine('id-ID-GadisNeural', 'en-US-JennyNeural', player=FakePlayer())
        self.assertEqual(engine.voice_for('id'), 'id-ID-GadisNeural')
        self.assertEqual(engine.voice_for('en'), 'en-US-JennyNeural')
        self.assertEqual(engine.voice_for('fr'), 'en-US-JennyNeural')

    def test_sentences_play_in_order_and_temp_files_are_removed(self):
        directory = tempfile.mkdtemp(prefix='s1lf1-tts-test-')
        seen = []

        def synthesizer(text, voice, timeout):
            seen.append((text, voice))
            return _write_temp_file(directory, f'{len(seen)}.mp3')

        player = FakePlayer()
        engine = EdgeTTSEngine(synthesizer=synthesizer, player=player)
        engine.speak('One. Two. Three.', 'id')

        self.assertEqual([item[0] for item in seen], ['One.', 'Two.', 'Three.'])
        self.assertTrue(all(item[1] == 'id-ID-GadisNeural' for item in seen))
        self.assertEqual(player.played, ['1.mp3', '2.mp3', '3.mp3'])
        self.assertEqual(os.listdir(directory), [])
        os.rmdir(directory)

    def test_pcm_tap_receives_each_sentence_before_its_playback(self):
        directory = tempfile.mkdtemp(prefix='s1lf1-tts-test-')
        seen = []
        taps = []

        def synthesizer(text, voice, timeout):
            seen.append(text)
            return _write_temp_file(directory, f'{len(seen)}.mp3')

        def on_pcm_buffer(pcm, sample_rate, channels, bits):
            taps.append((pcm, sample_rate, channels, bits, len(player.played)))

        player = FakePlayer()
        engine = EdgeTTSEngine(
            synthesizer=synthesizer, player=player, on_pcm_buffer=on_pcm_buffer)
        engine._decode_pcm = lambda path: b'pcm:' + os.path.basename(path).encode()
        engine.speak('One. Two. Three.')

        self.assertEqual(
            [(item[0], item[4]) for item in taps],
            [(b'pcm:1.mp3', 0), (b'pcm:2.mp3', 1), (b'pcm:3.mp3', 2)],
        )
        self.assertTrue(all(item[1:] == (44100, 1, 16, item[4]) for item in taps))
        self.assertEqual(player.played, ['1.mp3', '2.mp3', '3.mp3'])
        self.assertEqual(os.listdir(directory), [])
        os.rmdir(directory)

    def test_pcm_tap_is_skipped_without_a_callback(self):
        directory = tempfile.mkdtemp(prefix='s1lf1-tts-test-')
        decoded = []

        def synthesizer(text, voice, timeout):
            return _write_temp_file(directory, 'only.mp3')

        engine = EdgeTTSEngine(synthesizer=synthesizer, player=FakePlayer())
        engine._decode_pcm = lambda path: decoded.append(path) or b''
        engine.speak('Only sentence.')

        self.assertEqual(decoded, [])
        self.assertEqual(os.listdir(directory), [])
        os.rmdir(directory)

    @unittest.skipUnless(sys.platform == 'win32', 'Windows console flags')
    def test_ffmpeg_decode_hides_console_window(self):
        completed = mock.Mock(stdout=b'pcm')
        with mock.patch.object(tts.subprocess, 'run', return_value=completed) as run, \
                mock.patch('imageio_ffmpeg.get_ffmpeg_exe', return_value='ffmpeg.exe'):
            self.assertEqual(EdgeTTSEngine._decode_pcm('sentence.mp3'), b'pcm')

        kwargs = run.call_args.kwargs
        self.assertTrue(kwargs['creationflags'] & subprocess.CREATE_NO_WINDOW)
        self.assertTrue(kwargs['startupinfo'].dwFlags & subprocess.STARTF_USESHOWWINDOW)
        self.assertEqual(kwargs['startupinfo'].wShowWindow, subprocess.SW_HIDE)

    def test_pcm_tap_failure_does_not_interrupt_speech(self):
        directory = tempfile.mkdtemp(prefix='s1lf1-tts-test-')

        def synthesizer(text, voice, timeout):
            return _write_temp_file(directory, 'only.mp3')

        def on_pcm_buffer(pcm, sample_rate, channels, bits):
            raise RuntimeError('visualizer exploded')

        player = FakePlayer()
        engine = EdgeTTSEngine(
            synthesizer=synthesizer, player=player, on_pcm_buffer=on_pcm_buffer)
        engine._decode_pcm = lambda path: b'pcm'
        engine.speak('Only sentence.')

        self.assertEqual(player.played, ['only.mp3'])
        self.assertEqual(os.listdir(directory), [])
        os.rmdir(directory)

        directory = tempfile.mkdtemp(prefix='s1lf1-tts-test-')
        player = FakePlayer(block_first=True)
        second_synth_done = threading.Event()
        synth_saw_playback = []

        def synthesizer(text, voice, timeout):
            if text.startswith('Two'):
                player.started.wait(2)
                synth_saw_playback.append(player.active)
                second_synth_done.set()
            return _write_temp_file(directory, f'{len(synth_saw_playback)}-{text[:3]}.mp3')

        engine = EdgeTTSEngine(synthesizer=synthesizer, player=player)
        worker = threading.Thread(target=engine.speak, args=('One. Two. Three.', 'en'))
        worker.start()
        self.assertTrue(player.started.wait(2), 'first sentence never started playing')
        self.assertTrue(second_synth_done.wait(2), 'second sentence was not synthesized early')
        self.assertEqual(synth_saw_playback, [1], 'second sentence was not synthesized during playback')
        player.release_first.set()
        worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertEqual(player.max_active, 1, 'speech sentences overlapped')
        self.assertEqual(_wait_for_empty(directory), [])
        os.rmdir(directory)

    def test_synthesis_error_exposes_unspoken_remainder(self):
        directory = tempfile.mkdtemp(prefix='s1lf1-tts-test-')

        def synthesizer(text, voice, timeout):
            if text.startswith('Two'):
                raise RuntimeError('network down')
            return _write_temp_file(directory, 'one.mp3')

        player = FakePlayer()
        engine = EdgeTTSEngine(synthesizer=synthesizer, player=player)
        with self.assertRaises(SpeechSynthesisError) as caught:
            engine.speak('One. Two. Three.', 'en')
        self.assertEqual(caught.exception.remaining_text, 'Two. Three.')
        self.assertEqual(player.played, ['one.mp3'])
        self.assertEqual(os.listdir(directory), [])
        os.rmdir(directory)

    def test_stop_cancels_current_and_unblocks_playback(self):
        directory = tempfile.mkdtemp(prefix='s1lf1-tts-test-')
        synth_started = threading.Event()

        def synthesizer(text, voice, timeout):
            synth_started.set()
            return _write_temp_file(directory, 'slow.mp3')

        player = FakePlayer(block_first=True)
        engine = EdgeTTSEngine(synthesizer=synthesizer, player=player)
        worker = threading.Thread(target=engine.speak, args=('One. Two.', 'en'))
        worker.start()
        self.assertTrue(player.started.wait(2))
        engine.stop()
        worker.join(2)
        self.assertFalse(worker.is_alive(), 'stop did not interrupt playback')
        self.assertEqual(_wait_for_empty(directory), [])
        os.rmdir(directory)

    def test_new_reply_cancels_previous_one(self):
        directory = tempfile.mkdtemp(prefix='s1lf1-tts-test-')
        first_synth_started = threading.Event()
        release_first_synth = threading.Event()

        def synthesizer(text, voice, timeout):
            if text.startswith('Old'):
                first_synth_started.set()
                release_first_synth.wait(5)
            return _write_temp_file(directory, f'{text[:3]}.mp3')

        player = FakePlayer()
        engine = EdgeTTSEngine(synthesizer=synthesizer, player=player)
        first = threading.Thread(target=engine.speak, args=('Old sentence.', 'en'))
        first.start()
        self.assertTrue(first_synth_started.wait(2))
        engine.speak('New sentence.', 'en')
        release_first_synth.set()
        first.join(3)
        self.assertFalse(first.is_alive())
        self.assertEqual(player.played, ['New.mp3'])
        self.assertEqual(_wait_for_empty(directory), [])
        os.rmdir(directory)

    def test_stop_without_speech_is_safe(self):
        engine = EdgeTTSEngine(player=FakePlayer())
        engine.stop()
        engine.stop()


class FakeWinmm:
    def __init__(self, open_code=0):
        self.open_code = open_code
        self.commands = []

    def mciSendStringW(self, command, buffer, size, hwnd):
        self.commands.append(command)
        if command.startswith('status'):
            buffer.value = 'stopped'
        return self.open_code if command.startswith('open') else 0


class MciMp3PlayerTests(unittest.TestCase):
    def test_play_opens_plays_and_closes_alias(self):
        winmm = FakeWinmm()
        player = MciMp3Player(winmm=winmm)
        player.play(r'C:\temp\speech.mp3')
        self.assertTrue(winmm.commands[0].startswith('open "C:\\temp\\speech.mp3" type mpegvideo alias '))
        self.assertTrue(any(command.startswith('play s1lf1Tts') for command in winmm.commands))
        self.assertTrue(any(command.startswith('close s1lf1Tts') for command in winmm.commands))

    def test_open_failure_raises(self):
        player = MciMp3Player(winmm=FakeWinmm(open_code=1))
        with self.assertRaises(SpeechSynthesisError):
            player.play(r'C:\temp\broken.mp3')


class FallbackSpeaker(ButlerSpeaker):
    def __init__(self, engine):
        self._edge_engine = engine
        self.notices = []
        self._on_voice_fallback = self.notices.append
        self._edge_fallback_notified = False
        self._edge_fallback_lock = threading.Lock()
        self._generation = 0
        self._generation_lock = threading.Lock()
        self._active_wave_handles = []
        self._wave_lock = threading.Lock()
        self._queue = queue.Queue()
        self.is_speaking = False
        self._on_speech_state = None
        self.local_calls = []

    def _speak_local(self, speaker, text, language, default_voice, indonesian_voice):
        self.local_calls.append((text, language))


class FailingEngine:
    def __init__(self, remaining_text):
        self.remaining_text = remaining_text

    def speak(self, text, language):
        remaining = self.remaining_text if text.startswith('One') else text
        raise SpeechSynthesisError('offline', remaining_text=remaining)

    def stop(self):
        pass


class ButlerSpeakerFallbackTests(unittest.TestCase):
    def test_edge_failure_speaks_remainder_offline_and_notifies_once(self):
        speaker = FallbackSpeaker(FailingEngine('Two. Three.'))
        speaker._speak_utterance(None, 'One. Two. Three.', 'en', None, None)
        speaker._speak_utterance(None, 'Four.', 'en', None, None)

        self.assertEqual(speaker.local_calls, [('Two. Three.', 'en'), ('Four.', 'en')])
        self.assertEqual(speaker.notices, [EDGE_FALLBACK_NOTICE])

    def test_without_edge_engine_offline_is_used_directly(self):
        speaker = FallbackSpeaker(None)
        speaker._speak_utterance(None, 'Halo Master.', 'id', None, None)
        self.assertEqual(speaker.local_calls, [('Halo Master.', 'id')])
        self.assertEqual(speaker.notices, [])

    def test_stop_drains_queue_and_signals_callbacks(self):
        speaker = FallbackSpeaker(None)
        done = threading.Event()
        speaker._queue.put(('Queued.', done, None, 'en', 0))
        speaker.is_speaking = True
        states = []
        speaker._on_speech_state = states.append

        speaker.stop()

        self.assertTrue(done.is_set())
        self.assertEqual(speaker._generation, 1)
        self.assertFalse(speaker.is_speaking)
        self.assertEqual(states, [False])
        self.assertTrue(speaker._queue.empty())


if __name__ == '__main__':
    unittest.main()
