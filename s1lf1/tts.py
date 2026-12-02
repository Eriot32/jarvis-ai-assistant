"""Natural neural text-to-speech for S1LF1.

The default engine is ``edge-tts``: an unofficial client of Microsoft's
online neural TTS service. It needs an internet connection, it can break
when Microsoft changes the service, and the spoken text is sent to
Microsoft. The offline Windows SAPI voice (``tts_engine = "pyttsx3"``) is
the fallback and never needs the network.

Audio is played back with the native WinMM MCI API, so no extra audio
dependency is required.
"""

import asyncio
import ctypes
import itertools
import logging
import os
import queue
import re
import subprocess
import tempfile
import threading
import time
import urllib.parse

from s1lf1.process_utils import hidden_process_kwargs
from s1lf1.translation import detect_language

logger = logging.getLogger('s1lf1.tts')

DEFAULT_VOICE_ID = 'id-ID-GadisNeural'
DEFAULT_VOICE_EN = 'en-US-JennyNeural'

# Spoken when a reply contains a code block: reading it aloud is useless.
CODE_IN_CHAT = {
    'id': 'Kodenya sudah saya taruh di chat.',
    'en': 'I put the code in the chat.',
}

# Shown once per session when the neural engine fails and the offline voice
# takes over. Kept separate from the missing-Indonesian-voice notice.
EDGE_FALLBACK_NOTICE = (
    "Master, my neural voice can't reach the internet, so I'm using the "
    "offline Windows voice for now."
)


class SpeechSynthesisError(Exception):
    """Synthesis or playback failed.

    ``remaining_text`` is the part of the utterance that was not spoken yet,
    so the caller can hand exactly that to the offline engine instead of
    repeating sentences the user already heard.
    """

    def __init__(self, message, remaining_text=''):
        super().__init__(message)
        self.remaining_text = remaining_text


class _CancelToken:
    def __init__(self):
        self.cancelled = False

    def cancel(self):
        self.cancelled = True


# ============================================================
# SPEECH-FRIENDLY TEXT
# ============================================================

_CODE_FENCE = re.compile(r'```[^\n]*\n[\s\S]*?```|```[\s\S]*$')
_INLINE_CODE = re.compile(r'`([^`\n]+)`')
_IMAGE = re.compile(r'!\[[^\]]*\]\([^)]*\)')
_MARKDOWN_LINK = re.compile(r'\[([^\]]+)\]\(([^)]+)\)')
_URL = re.compile(r'(?:https?://|www\.)[^\s<>\]\)}"\']+')
_HTML_TAG = re.compile(r'<[^>]+>')
_LATEX_BLOCK = re.compile(r'\$\$([\s\S]*?)\$\$')
_LATEX_MATH = re.compile(r'\$(\S(?:[^$\n]*?\S)?)\$')
_LATEX_COMMAND = re.compile(r'\\[a-zA-Z]+')
_TABLE_RULE = re.compile(r'^\s*\|?[\s:|-]{3,}\|?\s*$')
_URL_HOSTS = {
    'youtube.com': 'YouTube',
    'youtu.be': 'YouTube',
    'github.com': 'GitHub',
    'google.com': 'Google',
    'wikipedia.org': 'Wikipedia',
    'reddit.com': 'Reddit',
    'stackoverflow.com': 'Stack Overflow',
    'openai.com': 'OpenAI',
    'microsoft.com': 'Microsoft',
}
_EMOJI = re.compile(
    '['
    '\U0001F000-\U0001FAFF'
    '\U00002190-\U000021FF'
    '\U00002300-\U000023FF'
    '\U000025A0-\U000025FF'
    '\U00002600-\U000027BF'
    '\U0000FE0F'
    '\U0000200D'
    ']'
)
_SENTENCE_END = re.compile(r'(?<=[.!?\u2026])\s+')
_CLAUSE_END = re.compile(r'(?<=[,;:])\s+')


def _speakable_url(match):
    raw = match.group(0)
    if not raw.lower().startswith(('http://', 'https://')):
        raw = 'http://' + raw
    try:
        host = urllib.parse.urlparse(raw).netloc.lower()
    except Exception:
        return ' '
    host = host.split('@')[-1].split(':')[0]
    if host.startswith('www.'):
        host = host[4:]
    if not host:
        return ' '
    for domain, label in _URL_HOSTS.items():
        if host == domain or host.endswith('.' + domain):
            return f' {label} '
    return f' {host.replace(".", " dot ")} '


def _table_line(line):
    cells = [cell.strip() for cell in line.strip().strip('|').split('|')]
    return ', '.join(cell for cell in cells if cell)


def clean_for_speech(text, language=None):
    """Turn a chat reply into something that sounds right read aloud.

    Markdown, tables, emoji, bare URLs and code blocks are removed or
    replaced with a spoken sentence. Numbers are left untouched so TTS reads
    them naturally.
    """
    if not text:
        return ''
    lang = (language or detect_language(text) or 'en').lower()
    notice = CODE_IN_CHAT.get(lang, CODE_IN_CHAT['en'])

    cleaned = str(text)
    # Pronounce the name as the acronym expansion sounds: S1LF1 = SILFI.
    cleaned = cleaned.replace('S1LF1', 'SILFI').replace('s1lf1', 'silfi')

    cleaned = _CODE_FENCE.sub(f' {notice} ', cleaned)
    cleaned = _IMAGE.sub(' ', cleaned)
    cleaned = _MARKDOWN_LINK.sub(r'\1', cleaned)
    cleaned = _URL.sub(_speakable_url, cleaned)
    cleaned = _INLINE_CODE.sub(r'\1', cleaned)
    cleaned = _HTML_TAG.sub(' ', cleaned)
    cleaned = _LATEX_BLOCK.sub(r' \1 ', cleaned)
    cleaned = _LATEX_MATH.sub(r' \1 ', cleaned)
    cleaned = _LATEX_COMMAND.sub(' ', cleaned)
    cleaned = cleaned.replace('{', ' ').replace('}', ' ')

    lines = []
    for line in cleaned.splitlines():
        if _TABLE_RULE.match(line):
            continue
        if line.count('|') >= 2:
            line = _table_line(line)
        line = re.sub(r'^\s{0,3}#{1,6}\s*', '', line)
        line = re.sub(r'^\s{0,3}>\s?', '', line)
        line = re.sub(r'^\s*[-*+]\s+', '', line)
        line = re.sub(r'^\s*\d{1,2}[.)]\s+', '', line)
        lines.append(line)
    cleaned = ' '.join(lines)

    cleaned = cleaned.replace('**', '').replace('__', '')
    cleaned = re.sub(r'[*_~]', '', cleaned)
    cleaned = _EMOJI.sub(' ', cleaned)
    cleaned = cleaned.replace('\u2019', "'").replace('\u2018', "'")
    cleaned = cleaned.replace('\u201c', '"').replace('\u201d', '"')
    cleaned = cleaned.replace('\u2013', '-').replace('\u2014', '-')
    cleaned = re.sub(r'[^\x00-\x7F]+', ' ', cleaned)
    cleaned = re.sub(r'\s+', ' ', cleaned).strip()
    return cleaned


def split_sentences(text, max_chars=220):
    """Split speech text into sentences, keeping long ones speakable.

    The first sentence is what the user hears first, so splitting early is
    what keeps the reply feeling fast even on a slow connection.
    """
    text = ' '.join((text or '').split())
    if not text:
        return []

    raw = _SENTENCE_END.split(text)
    sentences = []
    for chunk in raw:
        chunk = chunk.strip()
        if not chunk:
            continue
        while len(chunk) > max_chars:
            cut = -1
            for match in _CLAUSE_END.finditer(chunk):
                if match.start() <= max_chars:
                    cut = match.start()
            if cut <= 0:
                cut = chunk.rfind(' ', 0, max_chars)
            if cut <= 0:
                cut = max_chars
            sentences.append(chunk[:cut].strip())
            chunk = chunk[cut:].strip()
        if chunk:
            sentences.append(chunk)
    return sentences


# ============================================================
# NATIVE MP3 PLAYBACK (WINMM MCI)
# ============================================================

class MciMp3Player:
    """Plays an MP3 file through the native WinMM MCI API.

    ``stop()`` is safe to call from another thread: the playing loop polls the
    MCI status and returns as soon as the alias is stopped.
    """

    def __init__(self, winmm=None):
        self._winmm = winmm
        self._lock = threading.Lock()
        self._aliases = set()
        self._counter = itertools.count(1)

    def _send(self, command):
        if self._winmm is None:
            self._winmm = ctypes.windll.winmm
        buffer = ctypes.create_unicode_buffer(256)
        code = self._winmm.mciSendStringW(command, buffer, 255, 0)
        return code, buffer.value

    def play(self, path, token=None):
        alias = f's1lf1Tts{next(self._counter)}'
        quoted = f'"{path}"'
        code, _ = self._send(f'open {quoted} type mpegvideo alias {alias}')
        if code != 0:
            code, message = self._send(f'open {quoted} alias {alias}')
        else:
            message = ''
        if code != 0:
            raise SpeechSynthesisError(f'MCI could not open audio: {message}')

        with self._lock:
            self._aliases.add(alias)
        try:
            code, message = self._send(f'play {alias}')
            if code != 0:
                raise SpeechSynthesisError(f'MCI could not play audio: {message}')
            started = time.time()
            while not (token and token.cancelled):
                code, mode = self._send(f'status {alias} mode')
                if code != 0:
                    break
                if mode == 'stopped' and time.time() - started > 0.05:
                    break
                time.sleep(0.02)
        finally:
            self._send(f'stop {alias}')
            self._send(f'close {alias}')
            with self._lock:
                self._aliases.discard(alias)

    def stop(self):
        with self._lock:
            aliases = list(self._aliases)
        for alias in aliases:
            try:
                self._send(f'stop {alias}')
            except Exception:
                pass


def _remove_file(path):
    if not path:
        return
    try:
        os.remove(path)
    except OSError:
        pass


# ============================================================
# NEURAL ENGINE (EDGE-TTS) WITH SENTENCE PIPELINING
# ============================================================

class EdgeTTSEngine:
    """Synthesizes with edge-tts and plays through MCI.

    Sentence N+1 is synthesized while sentence N is still playing, so audio
    starts after the first sentence instead of after the whole reply.
    """

    def __init__(self, voice_id=DEFAULT_VOICE_ID, voice_en=DEFAULT_VOICE_EN,
                 player=None, synthesizer=None, timeout=20, on_pcm_buffer=None):
        self._voices = {
            'id': voice_id or DEFAULT_VOICE_ID,
            'en': voice_en or DEFAULT_VOICE_EN,
        }
        self._player = player or MciMp3Player()
        self._synthesizer = synthesizer or self._synthesize_to_file
        self._timeout = timeout
        # Optional per-sentence PCM tap for the UI audio visualizer. Speech
        # never depends on it: failures are logged and playback continues.
        self._on_pcm_buffer = on_pcm_buffer
        self._lock = threading.Lock()
        self._token = None

    def voice_for(self, language):
        return self._voices.get((language or '').lower(), self._voices['en'])

    def _synthesize_to_file(self, text, voice, timeout):
        try:
            import edge_tts
        except Exception as exc:
            raise SpeechSynthesisError(f'edge-tts is unavailable: {exc}') from exc

        fd, path = tempfile.mkstemp(prefix='s1lf1-tts-', suffix='.mp3')
        os.close(fd)

        async def _save():
            communicate = edge_tts.Communicate(
                text, voice, connect_timeout=8, receive_timeout=timeout)
            await asyncio.wait_for(communicate.save(path), timeout=timeout)

        try:
            asyncio.run(_save())
            if os.path.getsize(path) <= 0:
                raise SpeechSynthesisError('edge-tts returned empty audio')
        except Exception:
            _remove_file(path)
            raise
        return path

    @staticmethod
    def _decode_pcm(path, sample_rate=44100):
        """Decode a synthesized MP3 to mono 16-bit PCM for the visualizer tap."""
        import imageio_ffmpeg

        command = [
            imageio_ffmpeg.get_ffmpeg_exe(),
            '-nostdin', '-loglevel', 'quiet', '-i', path,
            '-f', 's16le', '-acodec', 'pcm_s16le', '-ac', '1',
            '-ar', str(int(sample_rate)), 'pipe:1',
        ]
        completed = subprocess.run(
            command, capture_output=True, timeout=15, check=False,
            **hidden_process_kwargs())
        return completed.stdout or b''

    def speak(self, text, language='en'):
        sentences = split_sentences(text)
        if not sentences:
            return

        token = _CancelToken()
        with self._lock:
            previous, self._token = self._token, token
        if previous:
            previous.cancel()
        self._player.stop()

        voice = self.voice_for(language)
        pending = queue.Queue(maxsize=2)

        def _put(item):
            while not token.cancelled:
                try:
                    pending.put(item, timeout=0.1)
                    return True
                except queue.Full:
                    continue
            return False

        def _produce():
            for index, sentence in enumerate(sentences):
                if token.cancelled:
                    return
                try:
                    path = self._synthesizer(sentence, voice, self._timeout)
                except Exception as exc:
                    if not token.cancelled:
                        _put((index, None, exc, b''))
                    return
                pcm = b''
                if self._on_pcm_buffer is not None:
                    try:
                        pcm = self._decode_pcm(path)
                    except Exception as exc:
                        logger.info(f'Neural speech PCM tap skipped: {exc}')
                if token.cancelled or not _put((index, path, None, pcm)):
                    _remove_file(path)
                    return
            _put((len(sentences), None, None, b''))

        threading.Thread(target=_produce, daemon=True).start()

        try:
            while True:
                if token.cancelled:
                    return
                try:
                    index, path, error, pcm = pending.get(timeout=0.1)
                except queue.Empty:
                    continue
                if error is not None:
                    raise SpeechSynthesisError(
                        f'Neural speech failed: {error}',
                        remaining_text=' '.join(sentences[index:]),
                    ) from error
                if path is None:
                    return
                if pcm and self._on_pcm_buffer is not None:
                    try:
                        self._on_pcm_buffer(pcm, 44100, 1, 16)
                    except Exception:
                        pass
                try:
                    self._player.play(path, token)
                except SpeechSynthesisError as exc:
                    if not exc.remaining_text:
                        exc.remaining_text = ' '.join(sentences[index:])
                    raise
                finally:
                    _remove_file(path)
        finally:
            while True:
                try:
                    _, path, _, _ = pending.get_nowait()
                except queue.Empty:
                    break
                _remove_file(path)

    def stop(self):
        with self._lock:
            token, self._token = self._token, None
        if token:
            token.cancel()
        try:
            self._player.stop()
        except Exception as exc:
            logger.info(f'Neural speech stop note: {exc}')
