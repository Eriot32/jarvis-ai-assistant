"""
S1LF1 Audio & Speech Subsystem
======================================
Architected for high-fidelity audio capture, real-time microphone diagnostics,
and synchronized, unruffled speech synthesis.
"""

import io
import wave
import logging
import winsound
import os
import re
import subprocess
import tempfile
import threading
import queue
import time
import urllib.error
import urllib.request
import numpy as np
import sounddevice as sd
import speech_recognition as sr
import pyttsx3

from s1lf1.translation import VOICE_FALLBACK_NOTICE, detect_language, pick_voice
from s1lf1.tts import (
    DEFAULT_VOICE_EN,
    DEFAULT_VOICE_ID,
    EDGE_FALLBACK_NOTICE,
    EdgeTTSEngine,
    clean_for_speech,
)


# ============================================================
# ROBUST FLAC CONVERSION PATCH FOR WINDOWS PACKAGED BINARIES
# Eliminates [WinError 50] "The request is not supported"
# ============================================================

_original_get_flac_data = sr.AudioData.get_flac_data

def _robust_get_flac_data(self, convert_rate=None, convert_width=None):
    """
    Substitutes anonymous Windows pipe duplication with isolated tempfiles.
    This guarantees flawless FLAC encoding inside PyInstaller executables.
    """
    try:
        wav_data = self.get_wav_data(convert_rate, convert_width)
        flac_converter = sr.audio.get_flac_converter()

        with tempfile.NamedTemporaryFile(suffix='.wav', delete=False) as f_in:
            f_in.write(wav_data)
            f_in_path = f_in.name
        f_out_path = f_in_path.replace('.wav', '.flac')

        startup_info = subprocess.STARTUPINFO()
        startup_info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startup_info.wShowWindow = subprocess.SW_HIDE

        res = subprocess.run(
            [flac_converter, '--totally-silent', '--best', '-f', '-o', f_out_path, f_in_path],
            capture_output=True,
            startupinfo=startup_info
        )
        if os.path.exists(f_out_path):
            with open(f_out_path, 'rb') as f_out:
                flac_bytes = f_out.read()
            return flac_bytes
    except Exception as e:
        logging.getLogger('s1lf1.voice').warning(f'Audio patch notice: {e}')
    finally:
        for p in (f_in_path, f_out_path):
            if 'p' in locals() and os.path.exists(p):
                try:
                    os.remove(p)
                except:
                    pass

    return _original_get_flac_data(self, convert_rate, convert_width)

sr.AudioData.get_flac_data = _robust_get_flac_data


# ============================================================
# AUDITORY SYNTHESIS (TEXT-TO-SPEECH) — NATIVE WINMM ENGINE
# ============================================================

import ctypes
from ctypes import wintypes

_winmm = ctypes.windll.winmm
_WAVE_MAPPER = 0xFFFFFFFF
_CALLBACK_NULL = 0x00000000
_WAVE_FORMAT_PCM = 1
_WHDR_DONE = 0x00000001


class _WAVEFORMATEX(ctypes.Structure):
    _fields_ = [
        ("wFormatTag", wintypes.WORD),
        ("nChannels", wintypes.WORD),
        ("nSamplesPerSec", wintypes.DWORD),
        ("nAvgBytesPerSec", wintypes.DWORD),
        ("nBlockAlign", wintypes.WORD),
        ("wBitsPerSample", wintypes.WORD),
        ("cbSize", wintypes.WORD),
    ]


class _WAVEHDR(ctypes.Structure):
    _fields_ = [
        ("lpData", ctypes.c_char_p),
        ("dwBufferLength", wintypes.DWORD),
        ("dwBytesRecorded", wintypes.DWORD),
        ("dwUser", ctypes.c_size_t),
        ("dwFlags", wintypes.DWORD),
        ("dwLoops", wintypes.DWORD),
        ("lpNext", ctypes.c_void_p),
        ("reserved", ctypes.c_size_t),
    ]


class _WAVEOUTCAPSW(ctypes.Structure):
    _fields_ = [
        ("wMid", wintypes.WORD),
        ("wPid", wintypes.WORD),
        ("vDriverVersion", wintypes.UINT),
        ("szPname", wintypes.WCHAR * 32),
        ("dwFormats", wintypes.DWORD),
        ("wChannels", wintypes.WORD),
        ("wReserved1", wintypes.WORD),
        ("dwSupport", wintypes.DWORD),
    ]


class ButlerSpeaker:
    """
    Hardware-direct Windows Multimedia (winmm.dll) TTS engine.
    Synthesizes speech into 44.1kHz 16-bit mono PCM in memory via SAPI.SpMemoryStream
    and writes directly to WinMM waveOut hardware handles (waiting for WHDR_DONE).
    Avoids PortAudio MME error 33 when microphone capture is active and eliminates echo.
    """
    AUTO_ALL_LABEL = "Auto (Speakers + Headphones)"

    def __init__(self, rate=1, volume=100, on_speech_state=None, output_device_index=None,
                 output_device_name=None, on_voice_fallback=None, tts_engine='edge',
                 tts_voice_id=DEFAULT_VOICE_ID, tts_voice_en=DEFAULT_VOICE_EN,
                 on_pcm_buffer=None):
        # SAPI runs 0..100; clamp rather than paper over bad values. (A previous
        # version silently reset volume values <= 1 to 100, which overrode a
        # deliberate low volume; config now ships the correct 0-100 default.)
        rate = -10 if rate > 10 else max(-10, min(10, int(rate)))
        volume = max(0, min(100, int(volume)))
        self._rate = rate
        self._volume = volume
        self._on_speech_state = on_speech_state
        # Per-utterance PCM hook for the webview audio visualizer.
        self._on_pcm_buffer = on_pcm_buffer
        # Called at most once per session when Indonesian was requested but no
        # Indonesian voice is installed.
        self._on_voice_fallback = on_voice_fallback
        self._voice_fallback_notified = False
        self._voice_lock = threading.Lock()
        # Neural engine is the default; 'pyttsx3' selects the offline SAPI
        # voice directly. The neural path itself falls back to SAPI.
        self.tts_engine = 'edge' if str(tts_engine).lower() == 'edge' else 'pyttsx3'
        self._edge_engine = None
        if self.tts_engine == 'edge':
            try:
                self._edge_engine = EdgeTTSEngine(
                    tts_voice_id, tts_voice_en, on_pcm_buffer=on_pcm_buffer)
            except Exception as exc:
                logging.getLogger('s1lf1.voice').warning(
                    f'Neural voice unavailable, using offline voice: {exc}')
                self.tts_engine = 'pyttsx3'
        self._edge_fallback_notified = False
        self._edge_fallback_lock = threading.Lock()
        # Speaking stop support: a stop invalidates queued utterances and
        # resets active WinMM playback handles.
        self._generation = 0
        self._generation_lock = threading.Lock()
        self._active_wave_handles = []
        self._wave_lock = threading.Lock()
        self.output_device_index = output_device_index
        self.output_device_name = output_device_name
        self._queue = queue.Queue()
        self.is_speaking = False
        self._worker_thread = threading.Thread(target=self._speech_loop, daemon=True)
        self._worker_thread.start()

    @staticmethod
    def get_output_devices():
        """Returns active WinMM hardware audio output devices (index 0..N-1)."""
        devices = []
        full_names = []
        try:
            import pythoncom
            import win32com.client
            pythoncom.CoInitialize()
            sp = win32com.client.dynamic.Dispatch("SAPI.SpVoice")
            for o in list(sp.GetAudioOutputs()):
                desc = o.GetDescription()
                if desc:
                    full_names.append(desc)
        except Exception:
            pass

        try:
            num_devs = _winmm.waveOutGetNumDevs()
            for dev_id in range(num_devs):
                caps = _WAVEOUTCAPSW()
                if _winmm.waveOutGetDevCapsW(dev_id, ctypes.byref(caps), ctypes.sizeof(caps)) == 0:
                    short_name = caps.szPname.strip()
                    if not short_name or "mapper" in short_name.lower():
                        continue
                    # Match full untruncated name from SAPI if available
                    resolved_name = short_name
                    for fn in full_names:
                        if fn.lower().startswith(short_name.lower()[:24]):
                            resolved_name = fn
                            break
                    devices.append({
                        'index': dev_id,
                        'name': resolved_name,
                        'short_name': short_name,
                    })
        except Exception as e:
            logging.getLogger('s1lf1.voice').warning(f'WinMM device enumeration error: {e}')
        return devices

    def set_output_device(self, device_name=None):
        """Select a specific audio output by name (defaults strictly to Windows Default)."""
        self.output_device_name = device_name or "Windows Default"
        if self.output_device_name in ("Windows Default", self.AUTO_ALL_LABEL, "Auto (Headphones first)"):
            self.output_device_index = None
            return
        for dev in self.get_output_devices():
            if (dev['name'].lower() in self.output_device_name.lower() or
                    self.output_device_name.lower() in dev['name'].lower() or
                    dev.get('short_name', '').lower() in self.output_device_name.lower()):
                self.output_device_index = dev['index']
                return

    def _resolve_winmm_device_ids(self):
        """Return the single WinMM device ID to play on (strictly 1 device for Windows Default or selected speaker)."""
        devices = self.get_output_devices()
        if not devices:
            return [_WAVE_MAPPER]

        # 1. Windows Default (or None / unset): strictly play ONLY on Windows Default (_WAVE_MAPPER)
        if not self.output_device_name or self.output_device_name in ("Windows Default", "Auto (Headphones first)"):
            return [_WAVE_MAPPER]

        # 2. Explicit multi-output only if user specifically selected AUTO_ALL_LABEL
        if self.output_device_name == self.AUTO_ALL_LABEL:
            unique_ids = []
            for dev in devices:
                if dev['index'] not in unique_ids:
                    unique_ids.append(dev['index'])
            return unique_ids if unique_ids else [_WAVE_MAPPER]

        # 3. Specific single device chosen by user in dropdown
        target = self.output_device_name.lower()
        for dev in devices:
            if (dev['name'].lower() in target or
                    target in dev['name'].lower() or
                    dev.get('short_name', '').lower() in target):
                return [dev['index']]

        # Fallback if a previously selected device was unplugged: use Windows Default (single device)
        return [_WAVE_MAPPER]

    def _play_pcm_buffer(self, pcm_bytes, sample_rate=44100, channels=1, bits=16):
        """Play PCM buffer directly via WinMM waveOutWrite waiting for WHDR_DONE."""
        if not pcm_bytes:
            return False

        if self._on_pcm_buffer:
            try:
                self._on_pcm_buffer(pcm_bytes, sample_rate, channels, bits)
            except Exception:
                pass

        wfx = _WAVEFORMATEX()
        wfx.wFormatTag = _WAVE_FORMAT_PCM
        wfx.nChannels = channels
        wfx.nSamplesPerSec = sample_rate
        wfx.wBitsPerSample = bits
        wfx.nBlockAlign = (channels * bits) // 8
        wfx.nAvgBytesPerSec = sample_rate * wfx.nBlockAlign
        wfx.cbSize = 0

        target_ids = self._resolve_winmm_device_ids()
        active_handles = []

        # Step 1: Open and prepare all target hardware handles BEFORE writing
        for dev_id in target_ids:
            try:
                hwave = wintypes.HANDLE()
                res = _winmm.waveOutOpen(
                    ctypes.byref(hwave),
                    wintypes.UINT(dev_id),
                    ctypes.byref(wfx),
                    0,
                    0,
                    _CALLBACK_NULL,
                )
                if res != 0:
                    continue
                buf = ctypes.create_string_buffer(pcm_bytes, len(pcm_bytes))
                hdr = _WAVEHDR()
                hdr.lpData = ctypes.cast(buf, ctypes.c_char_p)
                hdr.dwBufferLength = len(pcm_bytes)
                hdr.dwFlags = 0
                hdr.dwLoops = 0
                res = _winmm.waveOutPrepareHeader(hwave, ctypes.byref(hdr), ctypes.sizeof(hdr))
                if res != 0:
                    _winmm.waveOutClose(hwave)
                    continue
                active_handles.append((hwave, hdr, buf))
            except Exception:
                pass

        if not active_handles:
            # Ultimate fallback to synchronous winsound.PlaySound
            try:
                wav_buf = io.BytesIO()
                with wave.open(wav_buf, "wb") as wf:
                    wf.setnchannels(channels)
                    wf.setsampwidth(bits // 8)
                    wf.setframerate(sample_rate)
                    wf.writeframes(pcm_bytes)
                winsound.PlaySound(wav_buf.getvalue(), winsound.SND_MEMORY)
                return True
            except Exception:
                return False

        # Step 2: Trigger waveOutWrite across all prepared handles at the exact same instant
        with self._wave_lock:
            self._active_wave_handles = list(active_handles)
        started_handles = []
        for hwave, hdr, buf in active_handles:
            res = _winmm.waveOutWrite(hwave, ctypes.byref(hdr), ctypes.sizeof(hdr))
            if res == 0:
                started_handles.append((hwave, hdr, buf))
            else:
                _winmm.waveOutUnprepareHeader(hwave, ctypes.byref(hdr), ctypes.sizeof(hdr))
                _winmm.waveOutClose(hwave)

        # Step 3: Wait for WHDR_DONE so we never trigger MME error 33 (WAVERR_STILLPLAYING)
        max_wait = (len(pcm_bytes) / float(wfx.nAvgBytesPerSec)) + 3.0
        deadline = time.time() + max_wait
        for hwave, hdr, buf in started_handles:
            while not (hdr.dwFlags & _WHDR_DONE) and time.time() < deadline:
                time.sleep(0.015)
            try:
                _winmm.waveOutUnprepareHeader(hwave, ctypes.byref(hdr), ctypes.sizeof(hdr))
            except Exception:
                pass
            try:
                _winmm.waveOutClose(hwave)
            except Exception:
                pass
        with self._wave_lock:
            self._active_wave_handles = []

        return len(started_handles) > 0

    def _speech_loop(self):
        try:
            import pythoncom
            pythoncom.CoInitialize()
        except Exception:
            pass

        speaker = None
        default_voice = None
        indonesian_voice = None
        try:
            import win32com.client
            speaker = win32com.client.dynamic.Dispatch("SAPI.SpVoice")
            speaker.Rate = int(self._rate)
            speaker.Volume = int(self._volume)
            voices = list(speaker.GetVoices())
            candidates = []
            for voice in voices:
                description = voice.GetDescription().lower()
                try:
                    gender = voice.GetAttribute("Gender").lower()
                    language = voice.GetAttribute("Language").lower()
                except Exception:
                    gender, language = "", ""
                is_female = "female" in gender or any(
                    name in description for name in ("zira", "aria", "jenny", "ava", "jane", "michelle")
                )
                is_us_english = any(
                    marker in (description + " " + language)
                    for marker in ("en-us", "english (united states)", "0409", "409")
                )
                if is_female and is_us_english:
                    candidates.append((0 if any(
                        name in description for name in ("zira", "aria", "jenny", "ava")
                    ) else 1, voice))
            if candidates:
                default_voice = sorted(candidates, key=lambda item: item[0])[0][1]
                speaker.Voice = default_voice
            # Indonesian is only needed when a reply asks for it; the lookup is
            # a pure function over the installed voice list so a missing voice
            # never raises.
            indonesian_voice = pick_voice(voices, 'id')
        except Exception as e:
            logging.getLogger('s1lf1.voice').info(f'Speaker SAPI initialization note: {e}')

        while True:
            item = self._queue.get()
            if item is None:
                break
            cleaned_text, done_evt, on_complete_cb, language, generation = item
            if cleaned_text and generation == self._generation:
                self.is_speaking = True
                self._notify_speech_state(True)
                try:
                    self._speak_utterance(
                        speaker, cleaned_text, language, default_voice, indonesian_voice)
                finally:
                    time.sleep(0.10)
                    # A newer utterance already owns the state; do not report
                    # it as stopped just because this older one was cut off.
                    if generation == self._generation:
                        self.is_speaking = False
                        self._notify_speech_state(False)
            if on_complete_cb:
                try:
                    on_complete_cb()
                except Exception:
                    pass
            if done_evt:
                done_evt.set()
            self._queue.task_done()

        try:
            import pythoncom
            pythoncom.CoUninitialize()
        except Exception:
            pass

    def _speak_utterance(self, speaker, cleaned_text, language, default_voice, indonesian_voice):
        """Speak through the neural engine, falling back to the offline voice.

        A failure after some sentences were already heard hands only the
        unspoken remainder to the offline engine, so nothing repeats.
        """
        language = (language or detect_language(cleaned_text) or 'en').lower()
        if self._edge_engine is not None:
            try:
                self._edge_engine.speak(cleaned_text, language)
                return
            except Exception as exc:
                remaining = getattr(exc, 'remaining_text', '') or cleaned_text
                logging.getLogger('s1lf1.voice').warning(
                    f'Neural speech failed, using offline voice: {exc}')
                self._notify_edge_fallback()
                self._speak_local(
                    speaker, remaining, language, default_voice, indonesian_voice)
                return
        self._speak_local(speaker, cleaned_text, language, default_voice, indonesian_voice)

    def _speak_local(self, speaker, cleaned_text, language, default_voice, indonesian_voice):
        """The offline Windows SAPI path, unchanged from the pre-neural engine."""
        self._apply_voice(speaker, language, default_voice, indonesian_voice)
        spoken = False
        try:
            # 1. Primary path: synthesize in-memory 44.1kHz PCM via SAPI.SpMemoryStream
            # and play directly through WinMM waveOutWrite
            if speaker:
                try:
                    import win32com.client
                    mem_stream = win32com.client.dynamic.Dispatch("SAPI.SpMemoryStream")
                    mem_stream.Format.Type = 34  # SAFT44kHz16BitMono
                    speaker.AudioOutputStream = mem_stream
                    speaker.Speak(cleaned_text, 0)
                    raw_pcm = bytes(mem_stream.GetData())
                    speaker.AudioOutputStream = None
                    if raw_pcm:
                        spoken = self._play_pcm_buffer(raw_pcm, sample_rate=44100, channels=1, bits=16)
                except Exception as mem_err:
                    logging.getLogger('s1lf1.voice').info(f'Speaker SAPI MemoryStream note: {mem_err}')
                    try:
                        speaker.AudioOutputStream = None
                    except Exception:
                        pass

            # 2. Fallback path: synthesize WAV in memory via .NET SpeechSynthesizer
            # and play through the same WinMM waveOutWrite engine
            if not spoken:
                try:
                    safe_txt = cleaned_text.replace("'", " ").replace('"', " ")
                    ps_cmd = (
                        "Add-Type -AssemblyName System.Speech; "
                        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                        "$s.SelectVoiceByHints([System.Speech.Synthesis.VoiceGender]::Female); "
                        "$s.Volume = 100; $s.Rate = 0; "
                        "$ms = New-Object System.IO.MemoryStream; "
                        "$s.SetOutputToWaveStream($ms); "
                        f"$s.Speak('{safe_txt}'); "
                        "[Convert]::ToBase64String($ms.ToArray())"
                    )
                    si = subprocess.STARTUPINFO()
                    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                    si.wShowWindow = subprocess.SW_HIDE
                    proc = subprocess.run(
                        ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_cmd],
                        capture_output=True,
                        text=True,
                        startupinfo=si,
                        timeout=20,
                    )
                    b64_out = (proc.stdout or "").strip()
                    if b64_out:
                        import base64
                        wav_bytes = base64.b64decode(b64_out)
                        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
                            wav_rate = wf.getframerate()
                            wav_channels = wf.getnchannels()
                            wav_bits = wf.getsampwidth() * 8
                            pcm_data = wf.readframes(wf.getnframes())
                        spoken = self._play_pcm_buffer(
                            pcm_data, sample_rate=wav_rate, channels=wav_channels, bits=wav_bits)
                except Exception as ps_err:
                    logging.getLogger('s1lf1.voice').info(f'Speaker .NET fallback note: {ps_err}')
        finally:
            with self._wave_lock:
                self._active_wave_handles = []
        return spoken

    def _stop_local_playback(self):
        with self._wave_lock:
            handles = list(self._active_wave_handles)
        for hwave, _hdr, _buf in handles:
            try:
                _winmm.waveOutReset(hwave)
            except Exception:
                pass

    def _notify_speech_state(self, is_speaking):
        if self._on_speech_state:
            try:
                self._on_speech_state(is_speaking)
            except Exception as exc:
                logging.getLogger('s1lf1.voice').info(f'Speech-state callback note: {exc}')

    def _apply_voice(self, speaker, language, default_voice, indonesian_voice):
        """Switch the SAPI voice for one utterance; never raise.

        A missing Indonesian voice falls back to the default voice and tells
        the user once per session instead of failing the utterance.
        """
        if speaker is None:
            return
        wanted_indonesian = (language or '').strip().lower() == 'id'
        try:
            if wanted_indonesian and indonesian_voice is not None:
                speaker.Voice = indonesian_voice
            elif wanted_indonesian:
                if default_voice is not None:
                    speaker.Voice = default_voice
                self._notify_voice_fallback()
            elif default_voice is not None:
                speaker.Voice = default_voice
        except Exception as exc:
            logging.getLogger('s1lf1.voice').info(f'Speaker voice switch note: {exc}')

    def _notify_voice_fallback(self):
        with self._voice_lock:
            if self._voice_fallback_notified:
                return
            self._voice_fallback_notified = True
        if self._on_voice_fallback:
            try:
                self._on_voice_fallback(VOICE_FALLBACK_NOTICE)
            except Exception as exc:
                logging.getLogger('s1lf1.voice').info(f'Voice-fallback callback note: {exc}')

    def _notify_edge_fallback(self):
        with self._edge_fallback_lock:
            if self._edge_fallback_notified:
                return
            self._edge_fallback_notified = True
        if self._on_voice_fallback:
            try:
                self._on_voice_fallback(EDGE_FALLBACK_NOTICE)
            except Exception as exc:
                logging.getLogger('s1lf1.voice').info(f'Voice-fallback callback note: {exc}')

    def _clean_text(self, text, language=None):
        return clean_for_speech(text, language)

    def stop(self):
        """Immediately silence speech and drop anything queued.

        Safe from the GUI thread: the playing loop polls, so it returns as
        soon as its alias or WinMM handle is reset.
        """
        with self._generation_lock:
            self._generation += 1
        if self._edge_engine is not None:
            try:
                self._edge_engine.stop()
            except Exception:
                pass
        self._stop_local_playback()
        while True:
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                break
            if item is None:
                continue
            done_evt = item[1]
            if done_evt:
                done_evt.set()
            self._queue.task_done()
        self.is_speaking = False
        self._notify_speech_state(False)

    def speak(self, text, timeout=15.0, language=None):
        """Synchronously speaks, waiting until the utterance is complete."""
        self.stop()
        language = (language or detect_language(text) or 'en').lower()
        cleaned = self._clean_text(text, language)
        if not cleaned:
            return
        self.is_speaking = True
        done_evt = threading.Event()
        self._queue.put((cleaned, done_evt, None, language, self._generation))
        done_evt.wait(timeout=timeout)

    def speak_async(self, text, on_complete_cb=None, language=None):
        """Asynchronously enqueues speech, cancelling any older utterance."""
        self.stop()
        language = (language or detect_language(text) or 'en').lower()
        cleaned = self._clean_text(text, language)
        if not cleaned:
            if on_complete_cb:
                on_complete_cb()
            return False
        self.is_speaking = True
        self._queue.put((cleaned, None, on_complete_cb, language, self._generation))
        return True


# ============================================================
# MICROPHONE INGESTION & DIAGNOSTICS
# ============================================================

class MicrophoneManager:
    """
    Manages audio input devices with dynamic fallback and real-time level metering.
    """
    SAMPLE_RATE = 44100  # Standard native rate across Windows MME/WASAPI

    def __init__(self, device_index=None, stt_languages=None):
        self.device_index = device_index
        # Ordered language preference for Google Web Speech recognition.
        # Default tries Indonesian first, then English, and keeps the
        # higher-confidence result. Power users can trim or reorder this in
        # data/config.json ("stt_languages") to cut per-utterance latency.
        self.stt_languages = list(stt_languages) if stt_languages else ['id-ID', 'en-US']
        self.last_error = ''
        self.recognizer = sr.Recognizer()
        self.recognizer.dynamic_energy_threshold = False
        self.recognizer.energy_threshold = 200
        self.recognizer.pause_threshold = 0.8
        self._running = False
        self.ensure_valid_device()

    @staticmethod
    def get_input_devices():
        """Returns a curated list of all physical input devices."""
        devices = []
        try:
            dev_list = sd.query_devices()
            apis = sd.query_hostapis()
            for idx, dev in enumerate(dev_list):
                if dev['max_input_channels'] > 0:
                    api_name = apis[dev['hostapi']]['name']
                    devices.append({
                        'index': idx,
                        'name': f"{dev['name']} ({api_name})",
                        'raw_name': dev['name'],
                        'default_samplerate': int(dev['default_samplerate']),
                        'channels': dev['max_input_channels']
                    })
        except Exception as e:
            logging.getLogger('s1lf1.voice').warning(f'Mic device listing failed: {e}')
        return devices

    def ensure_valid_device(self):
        """Chooses the most sensible audio input, avoiding Bluetooth Hands-Free mics that mute A2DP stereo output."""
        devices = self.get_input_devices()
        if self.device_index is not None:
            for dev in devices:
                if dev['index'] == self.device_index:
                    # If config pointed to a Bluetooth Hands-Free Headset mic while a Realtek mic exists,
                    # prefer Realtek so Bluetooth headphones stay in stereo A2DP playback mode.
                    if any(bt in dev['raw_name'].lower() for bt in ('headset', 'hands-free', 'jete', 'k20i', 'rb120')):
                        for rdev in devices:
                            if 'realtek' in rdev['raw_name'].lower() and rdev['index'] <= 15:
                                self.device_index = rdev['index']
                                return self.device_index
                    return self.device_index
        for dev in devices:
            if 'realtek' in dev['raw_name'].lower() and dev['index'] <= 15:
                self.device_index = dev['index']
                return self.device_index
        self.device_index = 0
        return self.device_index

    def test_microphone_level(self, duration=1.0):
        """
        Samples the microphone for diagnostics.
        Returns (rms_level, peak_level, max_possible).
        """
        try:
            samples = int(self.SAMPLE_RATE * duration)
            rec = sd.rec(
                samples,
                samplerate=self.SAMPLE_RATE,
                channels=1,
                dtype='int16',
                device=self.device_index
            )
            sd.wait()
            rec_flat = rec.flatten()
            rms = float(np.sqrt(np.mean(rec_flat.astype(float) ** 2)))
            peak = int(np.max(np.abs(rec_flat)))
            return rms, peak, 32767
        except Exception as e:
            logging.getLogger('s1lf1.voice').warning(f'Mic test error on dev #{self.device_index}: {e}')
            return 0.0, 0, 32767

    def capture_utterance(self, max_seconds=7.0, silence_timeout=1.2, meter_callback=None, chunk_callback=None):
        """
        Captures speech, dynamically notifying a meter callback for UI responsiveness.
        """
        chunk_ms = 80
        chunk_samples = int(self.SAMPLE_RATE * (chunk_ms / 1000.0))
        chunks = []
        silence_chunks = 0
        max_silence_chunks = int(silence_timeout / (chunk_ms / 1000.0))
        speech_detected = False

        try:
            with sd.InputStream(
                samplerate=self.SAMPLE_RATE,
                channels=1,
                dtype='int16',
                device=self.device_index,
                blocksize=chunk_samples
            ) as stream:
                iterations = int(max_seconds * 1000 / chunk_ms)
                for _ in range(iterations):
                    if not self._running:
                        break
                    data, _ = stream.read(chunk_samples)
                    if not self._running:
                        break
                    chunk = data.flatten()
                    rms = float(np.sqrt(np.mean(chunk.astype(float) ** 2)))

                    if meter_callback:
                        meter_callback(rms)
                    if chunk_callback:
                        try:
                            chunk_callback(chunk, self.SAMPLE_RATE)
                        except Exception:
                            pass

                    if rms > 140:
                        speech_detected = True
                        silence_chunks = 0
                        chunks.append(chunk)
                    elif speech_detected:
                        chunks.append(chunk)
                        silence_chunks += 1
                        if silence_chunks >= max_silence_chunks:
                            break
        except Exception as e:
            logging.getLogger('s1lf1.voice').warning(f'Mic stream error on dev #{self.device_index}: {e}')
            return None

        if not chunks or not speech_detected:
            return None

        raw_bytes = np.concatenate(chunks).tobytes()
        return sr.AudioData(raw_bytes, self.SAMPLE_RATE, 2)

    def transcribe(self, audio_data):
        """
        Transcribes audio data using direct in-memory Google Web Speech API.
        Pure Python via HTTP request — avoids flac-win32.exe and [WinError 50].
        Sets self.last_error on network trouble so the voice loop can warn
        the user aloud instead of failing silently.
        """
        self.last_error = ''
        if audio_data is None:
            return None
        try:
            import urllib.request
            import json

            # Convert to 16kHz 16-bit PCM in memory
            raw_pcm = audio_data.get_raw_data(convert_rate=16000, convert_width=2)
            candidates = []
            last_http_error = ''
            for language in self.stt_languages:
                url = (
                    "https://www.google.com/speech-api/v2/recognize"
                    f"?client=chromium&lang={language}&key=AIzaSyBOti4mM-6x9WDnZIjIeyEU21OpBXqWBgw"
                )
                req = urllib.request.Request(url, data=raw_pcm, headers={
                    "Content-Type": "audio/l16; rate=16000",
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
                })
                try:
                    with urllib.request.urlopen(req, timeout=8) as response:
                        response_text = response.read().decode("utf-8", errors="ignore")
                    for line in response_text.strip().split("\n"):
                        payload = json.loads(line)
                        for res in payload.get('result', []):
                            alternatives = res.get('alternative', [])
                            if alternatives and alternatives[0].get('transcript'):
                                best = alternatives[0]
                                candidates.append((best.get('confidence', 0.0), language, best['transcript'].strip()))
                                break
                except Exception as http_exc:
                    last_http_error = str(http_exc)
                    continue
            if candidates:
                # Prefer the first configured language only on a confidence tie.
                first_lang = self.stt_languages[0] if self.stt_languages else 'en-US'
                candidates.sort(key=lambda item: (item[0], item[1] == first_lang), reverse=True)
                return candidates[0][2]
            if last_http_error:
                self.last_error = f'Speech service unreachable: {last_http_error}'
                logging.getLogger('s1lf1.voice').warning(self.last_error)
            return None
        except Exception as e:
            # Timeouts, DNS failures, or blocked endpoints surface a spoken
            # notice through the voice loop; the mic itself stays alive.
            self.last_error = f'Speech service unreachable: {e}'
            logging.getLogger('s1lf1.voice').warning(self.last_error)
            return None


# ============================================================
# S1LF1 CONTINUOUS LISTENER LOOP
# ============================================================

class S1LF1VoiceDaemon:
    """
    Background daemon capturing Master's spoken instructions.
    Recognizes wake words or directly forwards spoken commands to the executive deck.
    """
    WAKE_WORDS = [
        's1lf1', 'hey s1lf1', 'hi s1lf1', 'ok s1lf1', 'okay s1lf1',
        'alfred', 'hey alfred',
        'service', 'harvest', 'travis', 'javis', 'yarvis', 'darvis',
        'charles',
    ]

    def __init__(self, mic_manager, speaker=None, on_wake=None, on_command=None, on_status=None, on_meter=None,
                 muted=False, wake_words=None, on_chunk=None):
        self.mic = mic_manager
        self.speaker = speaker or ButlerSpeaker()
        self.on_wake = on_wake
        self.on_command = on_command
        self.on_status = on_status
        self.on_meter = on_meter
        self.on_chunk = on_chunk
        # Wake words come from data/config.json (lowercased); the class list is
        # only the shipped fallback when a config has none.
        self.WAKE_WORDS_ACTIVE = [w.lower() for w in (wake_words or self.WAKE_WORDS)]
        self._thread = None
        self._is_active = False
        self._generation = 0
        self._lifecycle_lock = threading.Lock()
        self._last_command = ''
        self._last_command_at = 0.0
        self._muted = bool(muted)
        self._mute_lock = threading.Lock()
        self._last_stt_notice = 0.0

    @property
    def is_active(self):
        with self._lifecycle_lock:
            return self._is_active

    @property
    def is_muted(self):
        with self._mute_lock:
            return self._muted

    def set_muted(self, muted):
        """Pause/resume microphone capture; spoken responses remain unaffected."""
        with self._mute_lock:
            self._muted = bool(muted)
            active = self._is_active
            self.mic._running = active and not self._muted
        if active:
            self.set_status('MIC_MUTED' if self._muted else 'IDLE_LISTENING')

    def start(self):
        with self._lifecycle_lock:
            if self._is_active and self._thread is not None and self._thread.is_alive():
                return
            self._is_active = True
            self._generation += 1
            gen = self._generation
            self.mic._running = not self.is_muted
            self._thread = threading.Thread(
                target=self._loop,
                args=(gen,),
                name=f'S1LF1VoiceDaemon-{gen}',
                daemon=True,
            )
            self._thread.start()

    def stop(self):
        with self._lifecycle_lock:
            self._is_active = False
            self._generation += 1
            self.mic._running = False

    def _is_current_generation(self, gen):
        with self._lifecycle_lock:
            return self._is_active and self._generation == gen

    def set_status(self, text):
        if self.on_status:
            self.on_status(text)

    def _forward_command_once(self, text, gen=None):
        """Ignore an immediate duplicate transcript from room noise or speaker echo."""
        if gen is not None and not self._is_current_generation(gen):
            return
        normalized = ' '.join(text.lower().split())
        now = time.monotonic()
        if normalized == self._last_command and now - self._last_command_at < 12.0:
            logging.getLogger('s1lf1.voice').info(f'Ear: ignored duplicate command: {text}')
            return
        self._last_command = normalized
        self._last_command_at = now
        if self.on_command:
            self.on_command(text)

    def _loop(self, gen=None):
        if gen is None:
            gen = self._generation
        if not self._is_current_generation(gen):
            return
        self.set_status('MIC_MUTED' if self.is_muted else 'IDLE_LISTENING')
        while self._is_current_generation(gen):
            try:
                if self.is_muted:
                    self.set_status('MIC_MUTED')
                    time.sleep(0.15)
                    continue
                self.mic._running = True
                # Do not listen while S1LF1 is speaking aloud
                if getattr(self.speaker, 'is_speaking', False) or not self.speaker._queue.empty():
                    self.mic._running = False
                    time.sleep(0.15)
                    continue

                audio = self.mic.capture_utterance(
                    max_seconds=6.0,
                    silence_timeout=1.0,
                    meter_callback=self.on_meter,
                    chunk_callback=self.on_chunk,
                )
                if not audio or not self._is_current_generation(gen):
                    continue

                if getattr(self.speaker, 'is_speaking', False):
                    continue

                self.set_status('PROCESSING_AUDIO')
                transcript = self.mic.transcribe(audio)
                if not self._is_current_generation(gen):
                    break

                if not transcript or not transcript.strip():
                    self.set_status('IDLE_LISTENING')
                    # If the speech service is unreachable, say so (max once
                    # per 60 seconds) instead of failing silently forever.
                    err = self.mic.last_error
                    now = time.time()
                    if err and now - self._last_stt_notice > 60:
                        self._last_stt_notice = now
                        self.speaker.speak_async(
                            "My ears cannot reach the speech service at the moment, Master. "
                            "You can still type in the command bar."
                        )
                    continue

                logging.getLogger('s1lf1.voice').info(f'Ear heard: {transcript}')
                clean = transcript.lower().strip()

                if getattr(self.speaker, 'is_speaking', False):
                    self.set_status('IDLE_LISTENING')
                    continue

                # Detect wake word
                wake_found = False
                command_tail = ""
                for word in self.WAKE_WORDS_ACTIVE:
                    if word in clean:
                        wake_found = True
                        idx = clean.find(word)
                        before = clean[:idx].strip(" ,.")
                        after = clean[idx + len(word):].strip(" ,.")
                        command_tail = (before + " " + after).strip()
                        break

                if wake_found:
                    if not self._is_current_generation(gen):
                        break
                    self.set_status('WAKE_TRIGGERED')
                    if self.on_wake:
                        self.on_wake()

                    if command_tail:
                        # User spoke command with wake word in one sentence (e.g. "S1LF1 open steam")
                        self._forward_command_once(command_tail, gen=gen)
                    else:
                        # Prompt with unflappable etiquette and listen for direct command
                        self.speaker.speak("At your command, Master.")
                        if not self._is_current_generation(gen):
                            break
                        self.set_status('LISTENING_COMMAND')
                        cmd_audio = self.mic.capture_utterance(
                            max_seconds=8.0,
                            silence_timeout=1.4,
                            meter_callback=self.on_meter,
                            chunk_callback=self.on_chunk,
                        )
                        if not self._is_current_generation(gen):
                            break
                        cmd_text = self.mic.transcribe(cmd_audio)
                        if not self._is_current_generation(gen):
                            break
                        if cmd_text:
                            self._forward_command_once(cmd_text, gen=gen)
                        else:
                            self.speaker.speak("Standing by, Master.")
                else:
                    # Master spoke directly without a wake word (e.g. "open steam for me", "what time is it")
                    # Forward immediately to S1LF1 UI
                    if len(clean) >= 2:
                        self._forward_command_once(transcript.strip(), gen=gen)

                if self._is_current_generation(gen):
                    self.set_status('IDLE_LISTENING')

            except Exception as e:
                logging.getLogger('s1lf1.voice').warning(f'Voice loop notice: {e}')
                time.sleep(0.4)
                if self._is_current_generation(gen):
                    self.set_status('IDLE_LISTENING')


# Backwards compatibility alias
Speaker = ButlerSpeaker
