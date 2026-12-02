import { h } from '../dom';
import type { MotionPreference } from '../types';
import type { ViewTab } from './store';
import { resolveEffectiveMotion } from './appearance';

const EASE_STANDARD = 'cubic-bezier(0.22, 1, 0.36, 1)';
const SHARED_DURATION_MS = 480;
const EXIT_DURATION_MS = 200;
const ENTER_PANEL_MS = 320;
const CARD_STAGGER_MS = 42;

export interface TransitionElements {
  workspace: HTMLElement;
  centerColumn: HTMLElement;
  avatarStage: HTMLElement;
  heroGreeting: HTMLElement;
  chatCol: HTMLElement;
  composer: HTMLElement;
  quickCards: HTMLElement;
}

/**
 * Composite Home <-> Conversation transition controller:
 * - Shared Element (DOM FLIP) for `.stage` (exact 1:1 circular avatar + live video + FFT ring)
 *   and pure translation for `.status-pill` (no blurry font stretching).
 * - Container Transform for `.composer` (smooth travel + subtle card elevation morph, no scaleX distortion).
 * - Fade Through exit/entrance for Home-only content (greeting + staggered quick cards)
 *   and Conversation panel (`chatCol`), in both directions.
 * - Keeps left sidebar, top header, and native window completely stationary.
 * - Interrupt-safe: cancels stale animations and cleans up exit layers deterministically.
 */
export function createViewTransitionController(els: TransitionElements) {
  let activeAnimations: Animation[] = [];
  let activeExitLayer: HTMLElement | null = null;

  const cancel = () => {
    for (const anim of activeAnimations) {
      try {
        anim.cancel();
      } catch {
        // ignore already-finished animations
      }
    }
    activeAnimations = [];
    if (activeExitLayer) {
      activeExitLayer.remove();
      activeExitLayer = null;
    }
    els.workspace.classList.remove('is-transitioning');
  };

  const track = (el: Element | null, keyframes: Keyframe[], options: KeyframeAnimationOptions): Animation | null => {
    if (!el || typeof el.animate !== 'function') return null;
    const anim = el.animate(keyframes, options);
    activeAnimations.push(anim);
    return anim;
  };

  const pinGhost = (layer: HTMLElement, wsRect: DOMRect, source: HTMLElement): HTMLElement | null => {
    const r = source.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) return null;
    const clone = source.cloneNode(true) as HTMLElement;
    clone.style.position = 'absolute';
    clone.style.left = `${r.left - wsRect.left}px`;
    clone.style.top = `${r.top - wsRect.top}px`;
    clone.style.width = `${r.width}px`;
    clone.style.height = `${r.height}px`;
    clone.style.margin = '0';
    clone.style.pointerEvents = 'none';
    layer.append(clone);
    return clone;
  };

  const spawnHomeExitGhosts = (): HTMLElement => {
    const wsRect = els.workspace.getBoundingClientRect();
    const layer = h('div', { class: 'transition-exit-layer', 'aria-hidden': 'true' });

    const heroGhost = pinGhost(layer, wsRect, els.heroGreeting);
    if (heroGhost) {
      track(
        heroGhost.querySelector('.hero-eyebrow'),
        [
          { opacity: 1, transform: 'translate3d(0, 0, 0)' },
          { opacity: 0, transform: 'translate3d(0, -6px, 0)' },
        ],
        { duration: 170, easing: EASE_STANDARD, fill: 'forwards' },
      );
      track(
        heroGhost.querySelector('.hero-title'),
        [
          { opacity: 1, transform: 'translate3d(0, 0, 0)' },
          { opacity: 0, transform: 'translate3d(0, -8px, 0)' },
        ],
        { duration: 190, easing: EASE_STANDARD, fill: 'forwards' },
      );
      track(
        heroGhost.querySelector('.hero-sub'),
        [
          { opacity: 1, transform: 'translate3d(0, 0, 0)' },
          { opacity: 0, transform: 'translate3d(0, -4px, 0)' },
        ],
        { duration: 160, easing: EASE_STANDARD, fill: 'forwards' },
      );
    }

    const cards = [...els.quickCards.querySelectorAll<HTMLElement>('.quick-card')];
    cards.forEach((card, idx) => {
      const ghost = pinGhost(layer, wsRect, card);
      track(
        ghost,
        [
          { opacity: 1, transform: 'translate3d(0, 0, 0) scale(1)' },
          { opacity: 0, transform: 'translate3d(0, 10px, 0) scale(0.98)' },
        ],
        {
          duration: EXIT_DURATION_MS,
          delay: idx * CARD_STAGGER_MS,
          easing: EASE_STANDARD,
          fill: 'forwards',
        },
      );
    });

    els.workspace.append(layer);
    return layer;
  };

  const spawnChatExitGhost = (): HTMLElement => {
    const wsRect = els.workspace.getBoundingClientRect();
    const layer = h('div', { class: 'transition-exit-layer', 'aria-hidden': 'true' });
    const chatGhost = pinGhost(layer, wsRect, els.chatCol);
    track(
      chatGhost,
      [
        { opacity: 1, transform: 'translate3d(0, 0, 0) scale(1)' },
        { opacity: 0, transform: 'translate3d(0, 10px, 0) scale(0.985)' },
      ],
      { duration: EXIT_DURATION_MS, easing: EASE_STANDARD, fill: 'forwards' },
    );
    els.workspace.append(layer);
    return layer;
  };

  const transition = (
    prevView: ViewTab,
    nextView: ViewTab,
    opts: { ready: boolean; placement: 'center' | 'floating'; motion: MotionPreference },
  ) => {
    cancel();

    const effMotion = resolveEffectiveMotion(opts.motion);
    if (!opts.ready || effMotion === 'minimal') {
      els.workspace.dataset.view = nextView;
      return;
    }

    if (effMotion === 'reduced') {
      els.workspace.dataset.view = nextView;
      track(els.centerColumn, [{ opacity: 0.45 }, { opacity: 1 }], {
        duration: 180,
        easing: 'ease-out',
      });
      return;
    }

    // 1. FIRST — measure exact rects of the persistent shared elements before layout changes
    const avatarOrb = els.avatarStage.querySelector<HTMLElement>('.stage');
    const avatarPill = els.avatarStage.querySelector<HTMLElement>('.status-pill');
    const composerCard = els.composer.querySelector<HTMLElement>('.composer-card');

    const firstOrb = avatarOrb?.getBoundingClientRect() ?? null;
    const firstPill = avatarPill?.getBoundingClientRect() ?? null;
    const firstComposer = els.composer.getBoundingClientRect();
    const showAvatar = opts.placement !== 'floating' && !!firstOrb && firstOrb.width > 0 && firstOrb.height > 0;

    // 2. Spawn Fade-Through exit ghosts before switching layout
    let exitLayer: HTMLElement | null = null;
    if (prevView === 'home' && nextView === 'chat') {
      exitLayer = spawnHomeExitGhosts();
    } else if (prevView === 'chat' && nextView === 'home') {
      exitLayer = spawnChatExitGhost();
    }
    activeExitLayer = exitLayer;

    // 3. Commit destination layout
    els.workspace.classList.add('is-transitioning');
    els.workspace.dataset.view = nextView;

    // Force layout read for LAST rects
    const lastOrb = avatarOrb?.getBoundingClientRect() ?? null;
    const lastPill = avatarPill?.getBoundingClientRect() ?? null;
    const lastComposer = els.composer.getBoundingClientRect();

    // 4. Shared Element FLIP — exact 1:1 square avatar orb (preserves video & FFT ring, zero text distortion)
    if (showAvatar && avatarOrb && firstOrb && lastOrb && lastOrb.width > 0) {
      const dx = firstOrb.left + firstOrb.width / 2 - (lastOrb.left + lastOrb.width / 2);
      const dy = firstOrb.top + firstOrb.height / 2 - (lastOrb.top + lastOrb.height / 2);
      const scale = firstOrb.width / lastOrb.width;
      if (Math.abs(dx) > 0.5 || Math.abs(dy) > 0.5 || Math.abs(scale - 1) > 0.01) {
        track(
          avatarOrb,
          [
            { transform: `translate3d(${dx}px, ${dy}px, 0) scale(${scale})`, transformOrigin: 'center center' },
            { transform: 'translate3d(0, 0, 0) scale(1)', transformOrigin: 'center center' },
          ],
          { duration: SHARED_DURATION_MS, easing: EASE_STANDARD },
        );
      }
    }

    // Pure translation for the status pill so its typography stays 100% crisp
    if (showAvatar && avatarPill && firstPill && lastPill && lastPill.width > 0) {
      const pdx = firstPill.left + firstPill.width / 2 - (lastPill.left + lastPill.width / 2);
      const pdy = firstPill.top + firstPill.height / 2 - (lastPill.top + lastPill.height / 2);
      if (Math.abs(pdx) > 0.5 || Math.abs(pdy) > 0.5) {
        track(
          avatarPill,
          [
            { transform: `translate3d(${pdx}px, ${pdy}px, 0)` },
            { transform: 'translate3d(0, 0, 0)' },
          ],
          { duration: SHARED_DURATION_MS, easing: EASE_STANDARD },
        );
      }
    }

    // 5. Container Transform — composer travels cleanly without non-uniform scaleX distortion
    if (firstComposer.width > 0 && lastComposer.width > 0) {
      const cdx = firstComposer.left + firstComposer.width / 2 - (lastComposer.left + lastComposer.width / 2);
      const cdy = firstComposer.top - lastComposer.top;
      if (Math.abs(cdx) > 0.5 || Math.abs(cdy) > 0.5) {
        track(
          els.composer,
          [
            { transform: `translate3d(${cdx}px, ${cdy}px, 0)` },
            { transform: 'translate3d(0, 0, 0)' },
          ],
          { duration: SHARED_DURATION_MS, easing: EASE_STANDARD },
        );
        if (composerCard) {
          track(
            composerCard,
            [
              { transform: 'scale(0.992)', borderRadius: nextView === 'chat' ? '22px' : '18px' },
              { transform: 'scale(1)', borderRadius: nextView === 'chat' ? '18px' : '22px' },
            ],
            { duration: SHARED_DURATION_MS, easing: EASE_STANDARD },
          );
        }
      }
    }

    // 6. Fade-Through / subtle entrance for destination-only elements
    if (nextView === 'chat') {
      track(
        els.chatCol,
        [
          { opacity: 0, transform: 'translate3d(0, 12px, 0) scale(0.988)' },
          { opacity: 1, transform: 'translate3d(0, 0, 0) scale(1)' },
        ],
        { duration: ENTER_PANEL_MS, delay: 95, easing: EASE_STANDARD, fill: 'backwards' },
      );
    } else if (nextView === 'home') {
      track(
        els.heroGreeting,
        [
          { opacity: 0, transform: 'translate3d(0, 8px, 0)' },
          { opacity: 1, transform: 'translate3d(0, 0, 0)' },
        ],
        { duration: 280, delay: 100, easing: EASE_STANDARD, fill: 'backwards' },
      );
      const cards = [...els.quickCards.querySelectorAll<HTMLElement>('.quick-card')];
      cards.forEach((card, idx) => {
        track(
          card,
          [
            { opacity: 0, transform: 'translate3d(0, 10px, 0) scale(0.98)' },
            { opacity: 1, transform: 'translate3d(0, 0, 0) scale(1)' },
          ],
          {
            duration: 280,
            delay: 120 + idx * CARD_STAGGER_MS,
            easing: EASE_STANDARD,
            fill: 'backwards',
          },
        );
      });
    }

    const pending = [...activeAnimations];
    void Promise.allSettled(pending.map((a) => a.finished)).then(() => {
      if (exitLayer && activeExitLayer === exitLayer) {
        exitLayer.remove();
        activeExitLayer = null;
      }
      if (activeAnimations.every((a) => a.playState === 'finished' || a.playState === 'idle')) {
        activeAnimations = [];
        els.workspace.classList.remove('is-transitioning');
      }
    });
  };

  return { transition, cancel };
}
