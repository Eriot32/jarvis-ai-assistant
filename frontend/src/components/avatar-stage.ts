import { h, icon } from '../dom';
import { statusInfo } from '../status';
import type { Store } from '../state/store';
import type { AudioFeed, AudioProducer } from '../services/audio-feed';
import { RadialVisualizer } from './radial-visualizer';

const CLIPS = {
  idle: './media/while-silent.webm',
  talking: './media/while-talking-or-answering.webm',
};

export interface AvatarStageOptions {
  compact?: boolean;
}

/** Status label + circular portrait + radial spectrum ring. */
export function createAvatarStage(
  store: Store,
  feed: AudioFeed,
  producer: AudioProducer | null,
  opts: AvatarStageOptions = {},
): HTMLElement {
  const dot = h('span', { class: 'status-dot', 'aria-hidden': 'true' });
  const label = h('span', { class: 'status-text' });
  const badge = h('div', { class: 'status-pill', role: 'status', 'aria-live': 'polite' }, dot, label);

  const canvas = h('canvas', { class: 'stage-canvas', 'aria-hidden': 'true' });
  const vIdle = h('video', { class: 'portrait-video portrait-video-idle is-on', src: CLIPS.idle, autoplay: true, loop: true, muted: true, playsinline: true });
  const vTalk = h('video', { class: 'portrait-video portrait-video-talk', src: CLIPS.talking, autoplay: true, loop: true, muted: true, playsinline: true });
  const fallback = h('div', { class: 'portrait-fallback', 'aria-hidden': 'true' }, 'J');
  for (const v of [vIdle, vTalk]) {
    v.muted = true;
    v.addEventListener('error', () => fallback.classList.add('is-on'));
  }
  const mutedBadge = h('div', { class: 'portrait-muted', title: 'Microphone muted' }, icon('micOff', 'size-3.5'));
  const portrait = h('div', { class: 'portrait', role: 'img', 'aria-label': 'J.A.R.V.I.S. avatar' }, vIdle, vTalk, fallback);
  const stage = h('div', { class: 'stage' }, canvas, portrait, mutedBadge);

  const root = h('section', { class: `avatar-stage${opts.compact ? ' is-compact' : ''}`, 'aria-label': 'Voice status' }, badge, stage);

  const viz = new RadialVisualizer(canvas, feed, { bars: opts.compact ? 48 : 64 });

  store.subscribe((s, prev) => {
    const info = statusInfo(s.status);
    label.textContent = info.label;
    root.dataset.visual = info.visual;
    viz.setState(info.visual);
    producer?.setState(info.visual);
    mutedBadge.classList.toggle('is-on', s.micMuted);
    const talking = info.visual === 'speaking';
    if (talking !== (statusInfo(prev.status).visual === 'speaking') || prev === s) {
      vTalk.classList.toggle('is-on', talking);
      vIdle.classList.toggle('is-on', !talking);
    }
  });

  return root;
}
