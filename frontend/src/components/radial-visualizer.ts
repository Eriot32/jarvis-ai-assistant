import type { VisualState } from '../types';
import type { AudioFeed } from '../services/audio-feed';
import { prefersReducedMotion } from '../dom';

type RGB = [number, number, number];

function cssColor(name: string, fallback: string): RGB {
  const raw = getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback;
  const hex = raw.replace('#', '');
  const full = hex.length === 3 ? hex.split('').map((c) => c + c).join('') : hex.padEnd(6, '0');
  const n = parseInt(full.slice(0, 6), 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

const rgba = (c: RGB, a: number) => `rgba(${c[0] | 0},${c[1] | 0},${c[2] | 0},${a.toFixed(3)})`;

export interface RadialOptions {
  bars?: number;
  /** Portrait radius as a fraction of the canvas size. Must match CSS. */
  portraitRatio?: number;
}

/**
 * Radial spectrum drawn around the circular portrait. Bars grow outward
 * from just outside the portrait edge so the face is never covered.
 * Reads audio from AudioFeed only; with no frame it shows no peaks.
 */
export class RadialVisualizer {
  private ctx: CanvasRenderingContext2D;
  private bars: number;
  private portraitRatio: number;
  private levels: Float32Array;
  private state: VisualState = 'idle';
  private color: RGB;
  private palette: Record<VisualState, RGB>;
  private accent2: RGB;
  private raf = 0;
  private size = 0;
  private dpr = 1;
  private t0 = performance.now();
  private reduced = prefersReducedMotion();
  private ro: ResizeObserver;

  constructor(
    private canvas: HTMLCanvasElement,
    private feed: AudioFeed,
    opts: RadialOptions = {},
  ) {
    const ctx = canvas.getContext('2d');
    if (!ctx) throw new Error('Canvas 2D unavailable');
    this.ctx = ctx;
    this.bars = opts.bars ?? 64;
    this.portraitRatio = opts.portraitRatio ?? 0.34;
    this.levels = new Float32Array(this.bars);
    this.palette = {
      idle: cssColor('--color-purple', '#9b7bf0'),
      listening: cssColor('--color-purple', '#9b7bf0'),
      thinking: cssColor('--color-purple', '#9b7bf0'),
      speaking: cssColor('--color-green', '#3ddc97'),
      muted: cssColor('--color-muted', '#6f6889'),
      error: cssColor('--color-danger', '#e05a70'),
    };
    this.accent2 = cssColor('--color-cyan', '#73cde0');
    this.color = [...this.palette.idle];
    this.ro = new ResizeObserver(() => this.resize());
    this.ro.observe(canvas);
    if (canvas.parentElement) this.ro.observe(canvas.parentElement);
    window.addEventListener('resize', this.onWinResize);
    window.matchMedia('(prefers-reduced-motion: reduce)').addEventListener('change', (e) => {
      this.reduced = e.matches;
    });
    this.resize();
    this.loop();
  }

  private onWinResize = (): void => this.resize();

  setState(state: VisualState): void {
    this.state = state;
  }

  dispose(): void {
    cancelAnimationFrame(this.raf);
    this.ro.disconnect();
    window.removeEventListener('resize', this.onWinResize);
  }

  private resize(): void {
    const el = this.canvas.parentElement ?? this.canvas;
    const rect = el.getBoundingClientRect();
    this.dpr = window.devicePixelRatio || 1;
    this.size = Math.max(1, Math.min(rect.width, rect.height));
    this.canvas.width = Math.round(this.size * this.dpr);
    this.canvas.height = Math.round(this.size * this.dpr);
  }

  private loop = (): void => {
    this.draw();
    this.raf = requestAnimationFrame(this.loop);
  };

  /** Map bar index to a band value; mirrored left/right, lows at the bottom. */
  private targetFor(i: number, bands: number[] | null): number {
    if (!bands || !bands.length) return 0;
    const half = this.bars / 2;
    const k = i < half ? i : this.bars - 1 - i;
    const idx = Math.min(bands.length - 1, Math.floor((k / half) * bands.length));
    return bands[idx];
  }

  private draw(): void {
    const { ctx, size, dpr } = this;
    const t = (performance.now() - this.t0) / 1000;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, size, size);

    // Ease colour toward the state colour (~250ms).
    const target = this.palette[this.state];
    for (let c = 0; c < 3; c++) this.color[c] += (target[c] - this.color[c]) * 0.12;

    const live =
      this.state === 'speaking' ||
      this.state === 'listening' ||
      this.state === 'idle';
    const frame = live ? this.feed.read() : null;
    const validSource =
      frame &&
      ((this.state === 'speaking' && frame.source === 'tts') ||
        ((this.state === 'listening' || this.state === 'idle') && frame.source === 'mic'));
    const bands = validSource ? frame.bands : null;
    const hasSignal = !!bands && bands.some((b) => b > 0.01);

    const cx = size / 2;
    const cy = size / 2;
    const inner = size * this.portraitRatio + Math.max(5, size * 0.022);
    const maxLen = size * 0.12;
    const minLen = Math.max(2, size * 0.008);
    const barW = Math.max(1.5, ((2 * Math.PI * inner) / this.bars) * 0.42);

    // Idle breathing (disabled for reduced motion).
    const breath = this.reduced ? 0.5 : 0.5 + 0.5 * Math.sin(t * 1.6);
    let baseAlpha: number;
    switch (this.state) {
      case 'muted': baseAlpha = 0.22; break;
      case 'error': baseAlpha = 0.45; break;
      case 'idle': baseAlpha = 0.22 + 0.18 * breath; break;
      case 'thinking': baseAlpha = 0.25; break;
      default: baseAlpha = 0.85;
    }

    // Guide ring.
    ctx.beginPath();
    ctx.arc(cx, cy, inner - 3, 0, Math.PI * 2);
    ctx.strokeStyle = rgba(this.color, this.state === 'muted' ? 0.12 : 0.22);
    ctx.lineWidth = 1;
    ctx.stroke();

    // Bars.
    ctx.lineCap = 'round';
    ctx.lineWidth = barW;
    if ((this.state === 'speaking' || this.state === 'listening' || hasSignal) && !this.reduced) {
      ctx.shadowColor = rgba(this.color, 0.55);
      ctx.shadowBlur = size * 0.02;
    } else {
      ctx.shadowBlur = 0;
    }
    for (let i = 0; i < this.bars; i++) {
      const tv = this.targetFor(i, bands);
      const cur = this.levels[i];
      this.levels[i] = cur + (tv - cur) * (tv > cur ? 0.45 : 0.1);
      const v = this.levels[i];
      const len = minLen + v * maxLen;
      const a = Math.PI / 2 + (i / this.bars) * Math.PI * 2;
      const cos = Math.cos(a);
      const sin = Math.sin(a);
      ctx.beginPath();
      ctx.moveTo(cx + cos * inner, cy + sin * inner);
      ctx.lineTo(cx + cos * (inner + len), cy + sin * (inner + len));
      ctx.strokeStyle = rgba(this.color, Math.min(1, baseAlpha + v * 0.4));
      ctx.stroke();
    }
    ctx.shadowBlur = 0;

    // Thinking: slow orbiting arc, purple -> cyan. No fake spectrum peaks.
    if (this.state === 'thinking') {
      const r = inner + maxLen * 0.35;
      const start = this.reduced ? -Math.PI / 2 : t * 1.4;
      const sweep = Math.PI * (this.reduced ? 2 : 0.7);
      const grad = ctx.createConicGradient(start, cx, cy);
      grad.addColorStop(0, rgba(this.color, 0));
      grad.addColorStop(sweep / (Math.PI * 2), rgba(this.accent2, 0.85));
      grad.addColorStop(Math.min(1, sweep / (Math.PI * 2) + 0.001), rgba(this.accent2, 0));
      ctx.beginPath();
      ctx.arc(cx, cy, r, start, start + sweep);
      ctx.strokeStyle = this.reduced ? rgba(this.color, 0.5) : grad;
      ctx.lineWidth = Math.max(2, size * 0.008);
      ctx.stroke();
    }
  }
}
