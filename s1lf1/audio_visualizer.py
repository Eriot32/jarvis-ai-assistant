"""Transient RMS & FFT frequency-band analyzer for the radial audio visualizer.

Kept strictly separate from the voice recognition and synthesis logic:
- Accepts raw 16-bit PCM chunks or buffers (`np.ndarray` or `bytes`).
- Computes RMS level and log-spaced FFT magnitude bands (80 Hz .. 7600 Hz)
  using a Hann window and `np.fft.rfft`.
- Throttles live emissions so UI updates stay around 20-30 fps without
  blocking the caller.
- Never records, persists, or logs audio samples.
"""

import math
import threading
import time

import numpy as np

DEFAULT_BAND_COUNT = 32
DEFAULT_MIN_HZ = 80.0
DEFAULT_MAX_HZ = 7600.0
# Int16 speech RMS below this gate is treated as ambient room silence so the
# idle/listening ring stays calm when nobody is speaking.
NOISE_GATE_RMS = 95.0


def compute_rms(samples):
    """Return the root-mean-square level of a 1D int16/float sample array."""
    arr = _to_float_mono(samples)
    if arr.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(arr * arr)))


def compute_fft_bands(
    samples,
    sample_rate=44100,
    band_count=DEFAULT_BAND_COUNT,
    min_hz=DEFAULT_MIN_HZ,
    max_hz=DEFAULT_MAX_HZ,
    noise_gate_rms=NOISE_GATE_RMS,
):
    """Compute normalized `[0.0 .. 1.0]` log-spaced FFT frequency bands.

    Parameters
    ----------
    samples : bytes | np.ndarray | Sequence[float]
        16-bit signed PCM bytes or 1D/2D numeric array.
    sample_rate : int
        Sample rate in Hz (default 44100).
    band_count : int
        Number of output frequency bands (low -> high).
    min_hz, max_hz : float
        Frequency range covered by the bands.
    noise_gate_rms : float
        RMS threshold (in int16 scale, 0..32768) below which all bands are 0.
    """
    if band_count <= 0:
        return []
    arr = _to_float_mono(samples)
    n = arr.size
    if n < 32 or sample_rate <= 0:
        return [0.0] * band_count

    rms = float(np.sqrt(np.mean(arr * arr)))
    if rms < noise_gate_rms:
        return [0.0] * band_count

    # Remove DC offset and apply Hann window to reduce spectral leakage.
    centered = (arr - float(np.mean(arr))) / 32768.0
    window = np.hanning(n)
    spectrum = np.abs(np.fft.rfft(centered * window)) / max(1.0, n * 0.25)
    freqs = np.fft.rfftfreq(n, d=1.0 / float(sample_rate))

    nyquist = sample_rate * 0.5
    hi = min(float(max_hz), nyquist * 0.98)
    lo = max(20.0, min(float(min_hz), hi * 0.5))
    edges = np.geomspace(lo, hi, band_count + 1)

    # Overall loudness envelope scales the spectral shape so quiet speech has
    # gentle bars and strong speech reaches near 1.0.
    rms_norm = min(1.0, max(0.0, (rms - noise_gate_rms) / 3800.0) ** 0.55)

    bands = []
    for i in range(band_count):
        f0, f1 = edges[i], edges[i + 1]
        mask = (freqs >= f0) & (freqs < f1)
        if not np.any(mask):
            idx = int(np.argmin(np.abs(freqs - 0.5 * (f0 + f1))))
            mag = float(spectrum[idx])
        else:
            # Peak + mean blend preserves narrow tonal peaks and speech formants.
            slice_spec = spectrum[mask]
            mag = 0.65 * float(np.max(slice_spec)) + 0.35 * float(np.mean(slice_spec))

        # Slight high-frequency pre-emphasis (+4 dB across the range) so upper
        # speech harmonics remain visible alongside fundamental frequencies.
        tilt = 1.0 + 0.6 * (i / max(1, band_count - 1))
        scaled = mag * tilt * 18.0
        val = math.log1p(max(0.0, scaled)) / math.log1p(6.0)
        val = min(1.0, max(0.0, val))
        bands.append(val)

    # 3-tap spatial smoothing ([0.22, 0.56, 0.22]) spreads narrow harmonic
    # peaks across adjacent bands so the radial ring shows a natural vocal arch
    # while preserving distinct low/mid/high frequency regions.
    smoothed = []
    for i in range(band_count):
        prev_v = bands[i - 1] if i > 0 else bands[i]
        curr_v = bands[i]
        next_v = bands[i + 1] if i + 1 < band_count else bands[i]
        blended = 0.22 * prev_v + 0.56 * curr_v + 0.22 * next_v
        # Soft loudness floor lifts adjacent speech bands slightly during active voice.
        final_v = min(1.0, max(0.0, blended * (0.35 + 0.65 * rms_norm) + 0.08 * rms_norm * curr_v))
        smoothed.append(round(final_v, 4))

    return smoothed


def slice_pcm_band_frames(
    pcm_bytes,
    sample_rate=44100,
    channels=1,
    bits=16,
    fps=25,
    band_count=DEFAULT_BAND_COUNT,
):
    """Pre-slice a synthesized TTS PCM buffer into `(offset_sec, bands)` frames.

    Used before WinMM playback starts so a lightweight daemon timer can emit
    each frame in sync with actual audio output without touching WinMM handles.
    """
    if not pcm_bytes or bits != 16 or sample_rate <= 0 or fps <= 0:
        return []
    ch = max(1, int(channels))
    samples = np.frombuffer(pcm_bytes, dtype=np.int16)
    if ch > 1 and samples.size >= ch:
        samples = samples[: (samples.size // ch) * ch].reshape(-1, ch)[:, 0]
    step = max(256, int(sample_rate / float(fps)))
    frames = []
    for idx, start in enumerate(range(0, samples.size, step)):
        chunk = samples[start : start + step]
        if chunk.size < 64:
            break
        bands = compute_fft_bands(
            chunk,
            sample_rate=sample_rate,
            band_count=band_count,
            noise_gate_rms=45.0,
        )
        frames.append((idx / float(fps), bands))
    return frames


class AudioVisualizerTap:
    """Thread-safe dispatcher that feeds transient mic and TTS bands to the UI."""

    def __init__(self, on_frame, band_count=DEFAULT_BAND_COUNT, min_interval_sec=0.038):
        self._on_frame = on_frame
        self.band_count = band_count
        self.min_interval_sec = float(min_interval_sec)
        self._last_mic_at = 0.0
        self._tts_cancel = threading.Event()
        self._lock = threading.Lock()

    def push_mic_chunk(self, chunk, sample_rate=44100):
        """Analyze one microphone chunk and emit `{source: 'mic', bands, rms}`."""
        now = time.monotonic()
        with self._lock:
            if now - self._last_mic_at < self.min_interval_sec:
                return None
            self._last_mic_at = now
        try:
            rms = compute_rms(chunk)
            bands = compute_fft_bands(chunk, sample_rate=sample_rate, band_count=self.band_count)
            frame = {'source': 'mic', 'bands': bands, 'rms': round(rms, 2)}
            if self._on_frame:
                self._on_frame(frame)
            return frame
        except Exception:
            return None

    def stream_tts_pcm(self, pcm_bytes, sample_rate=44100, channels=1, bits=16, fps=25):
        """Stream pre-computed TTS spectrum frames in sync with playback on a daemon thread."""
        self.stop_tts_stream()
        frames = slice_pcm_band_frames(
            pcm_bytes,
            sample_rate=sample_rate,
            channels=channels,
            bits=bits,
            fps=fps,
            band_count=self.band_count,
        )
        if not frames:
            return
        cancel = threading.Event()
        with self._lock:
            self._tts_cancel = cancel

        def _runner():
            t0 = time.perf_counter()
            for offset_sec, bands in frames:
                if cancel.is_set():
                    break
                wait = offset_sec - (time.perf_counter() - t0)
                if wait > 0:
                    if cancel.wait(timeout=wait):
                        break
                if cancel.is_set():
                    break
                try:
                    if self._on_frame:
                        self._on_frame({'source': 'tts', 'bands': bands})
                except Exception:
                    pass

        threading.Thread(target=_runner, daemon=True).start()

    def stop_tts_stream(self):
        with self._lock:
            self._tts_cancel.set()


def _to_float_mono(samples):
    if samples is None:
        return np.empty(0, dtype=np.float64)
    if isinstance(samples, (bytes, bytearray, memoryview)):
        if len(samples) < 2:
            return np.empty(0, dtype=np.float64)
        arr = np.frombuffer(samples, dtype=np.int16).astype(np.float64)
        return arr
    arr = np.asarray(samples, dtype=np.float64)
    if arr.ndim > 1:
        arr = arr.reshape(-1, arr.shape[-1])[:, 0]
    return arr.ravel()
