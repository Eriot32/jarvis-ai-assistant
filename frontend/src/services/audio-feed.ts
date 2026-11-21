import type { AudioFrame, VisualState } from '../types';

/**
 * Audio visualisation feed. Deliberately separate from the voice engine:
 * producers push compact band frames, the visualiser pulls the latest one.
 * Frames are transient analysis values only; nothing is recorded or stored.
 *
 * Phase 1: MockAudioProducer.
 * Phase 3: Python pushes real RMS/FFT bands via window.__jarvisAudio(frame).
 */
export class AudioFeed {
  static readonly STALE_MS = 250;
  private latest: AudioFrame | null = null;
  private at = 0;
  private listeners = new Set<() => void>();

  push(frame: AudioFrame): void {
    if (!frame || !Array.isArray(frame.bands)) return;
    this.latest = {
      source: frame.source === 'tts' ? 'tts' : 'mic',
      bands: frame.bands.map((v) => (Number.isFinite(v) ? Math.min(1, Math.max(0, v)) : 0)),
    };
    this.at = performance.now();
    for (const cb of this.listeners) cb();
  }

  subscribe(cb: () => void): () => void {
    this.listeners.add(cb);
    return () => this.listeners.delete(cb);
  }

  /** Latest frame, or null if no producer has spoken recently. */
  read(): AudioFrame | null {
    if (!this.latest || performance.now() - this.at > AudioFeed.STALE_MS) return null;
    return this.latest;
  }

  clear(): void {
    this.latest = null;
  }
}

export interface AudioProducer {
  /** Told the current visual state so it knows which source (if any) is live. */
  setState(state: VisualState): void;
  dispose(): void;
}

/**
 * Plausible speech-like spectrum for layout work. Emits only while the
 * matching state is active (speaking -> tts, listening -> mic); otherwise
 * emits nothing, so idle/muted never show fake activity.
 */
export class MockAudioProducer implements AudioProducer {
  private state: VisualState = 'idle';
  private timer: number | undefined;
  private t = 0;

  constructor(
    private feed: AudioFeed,
    private bandCount = 32,
  ) {
    this.timer = window.setInterval(() => this.tick(), 33);
  }

  setState(state: VisualState): void {
    this.state = state;
    if (state !== 'speaking' && state !== 'listening') this.feed.clear();
  }

  dispose(): void {
    window.clearInterval(this.timer);
  }

  private tick(): void {
    const source = this.state === 'speaking' ? 'tts' : this.state === 'listening' ? 'mic' : null;
    if (!source) return;
    this.t += 0.033;
    // Syllable-rate envelope (~4-6 Hz) with occasional pauses.
    const syl = Math.max(0, Math.sin(this.t * 11) * 0.6 + Math.sin(this.t * 3.7) * 0.4);
    const gain = source === 'tts' ? 0.95 : 0.6;
    const bands: number[] = [];
    for (let i = 0; i < this.bandCount; i++) {
      const f = i / (this.bandCount - 1);
      const formant = Math.exp(-((f - 0.18) ** 2) / 0.02) + 0.55 * Math.exp(-((f - 0.45) ** 2) / 0.03);
      const tilt = 1 - f * 0.65;
      const noise = 0.55 + Math.random() * 0.45;
      bands.push(Math.min(1, syl * gain * (0.25 + formant) * tilt * noise));
    }
    this.feed.push({ source, bands });
  }
}
