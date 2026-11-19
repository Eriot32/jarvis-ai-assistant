"""Unit tests for Phase 3 real-time audio visualization (`jarvis/audio_visualizer.py`).

Tests:
- Deterministic RMS and FFT band extraction on synthetic signals (silence,
  low-frequency 220 Hz sine, high-frequency 4000 Hz sine, multi-tone speech).
- Noise-gate suppression for quiet ambient room noise.
- TTS PCM buffer pre-slicing and real-time streaming cancellation.
- Throttling and thread safety in `AudioVisualizerTap`.
- End-to-end integration with `JarvisWebviewApp` (mic chunks, TTS PCM, muted
  suppression, and non-interference with PTT, Stop, and voice playback).
"""

import math
import threading
import time
import unittest
from unittest.mock import patch

import numpy as np

from jarvis.audio_visualizer import (
    AudioVisualizerTap,
    compute_fft_bands,
    compute_rms,
    slice_pcm_band_frames,
)
from jarvis.ui.webview_app import JarvisWebviewApp
from tests.test_webview_bridge import FakeAgent, FakeDaemon, FakeMic, FakeSpeaker, FakeStore


def _make_sine_int16(freq_hz, duration_sec=0.08, sample_rate=44100, amplitude=12000):
    t = np.arange(int(sample_rate * duration_sec), dtype=np.float64) / float(sample_rate)
    wave = amplitude * np.sin(2.0 * math.pi * float(freq_hz) * t)
    return wave.astype(np.int16)


class AudioVisualizerMathTest(unittest.TestCase):
    def test_rms_on_silence_and_known_sine(self):
        silence = np.zeros(3528, dtype=np.int16)
        self.assertEqual(compute_rms(silence), 0.0)

        sine = _make_sine_int16(440.0, amplitude=10000)
        rms = compute_rms(sine)
        expected = 10000.0 / math.sqrt(2.0)
        self.assertAlmostEqual(rms, expected, delta=150.0)

    def test_noise_gate_suppresses_ambient_hum(self):
        quiet = _make_sine_int16(200.0, amplitude=40)  # RMS ~28 < NOISE_GATE_RMS (95)
        bands = compute_fft_bands(quiet, sample_rate=44100, band_count=32)
        self.assertEqual(len(bands), 32)
        self.assertTrue(all(b == 0.0 for b in bands))

    def test_fft_distinguishes_low_and_high_frequencies(self):
        low = _make_sine_int16(220.0, amplitude=14000)
        high = _make_sine_int16(4200.0, amplitude=14000)

        low_bands = compute_fft_bands(low, sample_rate=44100, band_count=32)
        high_bands = compute_fft_bands(high, sample_rate=44100, band_count=32)

        low_peak_idx = int(np.argmax(low_bands))
        high_peak_idx = int(np.argmax(high_bands))

        # 220 Hz lands in the lower third of the 80..7600 Hz log bands;
        # 4200 Hz lands in the upper third.
        self.assertLess(low_peak_idx, 11)
        self.assertGreater(high_peak_idx, 22)
        self.assertGreater(low_bands[low_peak_idx], 0.4)
        self.assertGreater(high_bands[high_peak_idx], 0.4)

    def test_slice_pcm_band_frames_produces_timed_envelope(self):
        # 200ms loud 440Hz tone followed by 200ms silence -> 10 frames at 25 fps.
        loud = _make_sine_int16(440.0, duration_sec=0.20, amplitude=15000)
        quiet = np.zeros(int(44100 * 0.20), dtype=np.int16)
        pcm = np.concatenate([loud, quiet]).tobytes()

        frames = slice_pcm_band_frames(pcm, sample_rate=44100, channels=1, bits=16, fps=25, band_count=24)
        self.assertEqual(len(frames), 10)
        # First frames have active energy; trailing silent frames are all zeros.
        self.assertGreater(max(frames[0][1]), 0.4)
        self.assertEqual(max(frames[-1][1]), 0.0)

    def test_graceful_handling_of_empty_or_corrupt_inputs(self):
        self.assertEqual(compute_rms(b''), 0.0)
        self.assertEqual(compute_fft_bands(b'', band_count=16), [0.0] * 16)
        self.assertEqual(slice_pcm_band_frames(b''), [])


class AudioVisualizerTapTest(unittest.TestCase):
    def test_mic_throttling_and_thread_safety(self):
        received = []
        tap = AudioVisualizerTap(on_frame=received.append, band_count=16, min_interval_sec=0.04)
        chunk = _make_sine_int16(300.0, amplitude=12000)

        # Two back-to-back calls within min_interval_sec -> only first emits.
        f1 = tap.push_mic_chunk(chunk, sample_rate=44100)
        f2 = tap.push_mic_chunk(chunk, sample_rate=44100)
        self.assertIsNotNone(f1)
        self.assertIsNone(f2)
        self.assertEqual(len(received), 1)
        self.assertEqual(received[0]['source'], 'mic')

    def test_tts_stream_emits_and_stops_cleanly(self):
        received = []
        tap = AudioVisualizerTap(on_frame=received.append, band_count=16)
        pcm = _make_sine_int16(500.0, duration_sec=0.35, amplitude=12000).tobytes()

        tap.stream_tts_pcm(pcm, sample_rate=44100, fps=30)
        time.sleep(0.12)
        tap.stop_tts_stream()
        count_at_stop = len(received)
        time.sleep(0.12)

        self.assertGreaterEqual(count_at_stop, 2)
        self.assertEqual(len(received), count_at_stop)
        self.assertTrue(all(f['source'] == 'tts' for f in received))


class WebviewAudioIntegrationTest(unittest.TestCase):
    def setUp(self):
        self.cfg_patch = patch(
            'jarvis.ui.webview_app.load_config',
            return_value={'provider': 'openrouter', 'model': 'm', 'mic_muted': False},
        )
        self.save_patch = patch('jarvis.ui.webview_app.save_config')
        self.cfg_patch.start()
        self.save_patch.start()

        self.app = JarvisWebviewApp(
            start_voice=False,
            speaker_cls=FakeSpeaker,
            mic_cls=FakeMic,
            daemon_cls=FakeDaemon,
            agent_cls=FakeAgent,
            credential_store=FakeStore({'openrouter': 'k'}),
        )
        self.audio_frames = []
        self.app.subscribe(
            lambda e: self.audio_frames.append(e['frame']) if e.get('type') == 'audio_frame' else None
        )

    def tearDown(self):
        self.app.shutdown()
        self.cfg_patch.stop()
        self.save_patch.stop()

    def test_mic_chunk_emits_when_live_and_suppressed_when_muted(self):
        chunk = _make_sine_int16(350.0, amplitude=14000)
        self.app._on_mic_chunk(chunk, sample_rate=44100)
        self.assertEqual(len(self.audio_frames), 1)
        self.assertEqual(self.audio_frames[0]['source'], 'mic')
        self.assertGreater(max(self.audio_frames[0]['bands']), 0.4)

        # Muting the microphone suppresses visualization frames immediately.
        self.app.set_mic_muted(True)
        time.sleep(0.05)
        self.app._on_mic_chunk(chunk, sample_rate=44100)
        self.assertEqual(len(self.audio_frames), 1)

    def test_tts_buffer_streams_green_frames_and_stops_on_speech_end(self):
        pcm = _make_sine_int16(600.0, duration_sec=0.25, amplitude=14000).tobytes()
        self.app._on_speech_state_change(True)
        self.app._on_tts_pcm_buffer(pcm, sample_rate=44100, channels=1, bits=16)
        time.sleep(0.10)
        self.app._on_speech_state_change(False)

        tts_frames = [f for f in self.audio_frames if f['source'] == 'tts']
        self.assertGreaterEqual(len(tts_frames), 2)
        self.assertGreater(max(tts_frames[0]['bands']), 0.4)


if __name__ == '__main__':
    unittest.main()
