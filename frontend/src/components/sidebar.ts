import { h, icon } from '../dom';
import type { Backend, Placement } from '../types';
import type { Store } from '../state/store';
import { toast, withBusy } from './toast';

/**
 * Slim floating left navigation rail.
 * - Workspace: Home (erased the Conversation item per user mark).
 * - Controls: single authoritative home for Mic mute, Audio output device
 *   selection, Avatar placement (Center panel / Floating window), and Settings
 *   (no duplicates in the header, composer, or quick cards).
 */
export function createSidebar(store: Store, backend: Backend, onOpenSettings: () => void): HTMLElement {
  const brand = h(
    'div',
    { class: 'rail-brand' },
    h('div', { class: 'brand-mark', 'aria-hidden': 'true' }, icon('spark', 'size-4')),
    h('span', { class: 'rail-brand-text' }, 'J.A.R.V.I.S.'),
  );

  const btnHome = h(
    'button',
    { class: 'rail-item', type: 'button', 'data-nav': 'home', title: 'Home', 'aria-label': 'Home' },
    h('span', { class: 'rail-icon' }, icon('home', 'size-4')),
    h('span', { class: 'rail-label' }, 'Home'),
  );
  btnHome.addEventListener('click', () => store.set({ view: 'home' }));

  const navGroup = h(
    'nav',
    { class: 'rail-nav', 'aria-label': 'Workspace navigation' },
    h('span', { class: 'rail-section-label' }, 'Workspace'),
    btnHome,
  );

  // --- Controls menu (single place for hardware/display/settings controls) ---
  const btnMic = h(
    'button',
    { class: 'rail-item rail-util btn-mic', type: 'button', 'aria-pressed': 'false' },
    h('span', { class: 'rail-icon' }, icon('mic', 'size-4')),
    h('span', { class: 'rail-label' }, 'Mic on'),
  );
  btnMic.addEventListener('click', async () => {
    const want = !store.get().micMuted;
    store.set({ micBusy: true });
    const res = await withBusy(btnMic, () => backend.setMicMuted(want), { silentOk: true });
    store.set({ micBusy: false, ...(res ? { micMuted: res.muted } : {}) });
  });

  const speaker = h('select', { class: 'rail-select select', 'aria-label': 'Audio output device' });
  speaker.addEventListener('change', async () => {
    const prev = store.get().selectedSpeaker;
    const res = await backend.setSpeaker(speaker.value).catch(() => null);
    if (res?.ok) store.set({ selectedSpeaker: speaker.value });
    else {
      speaker.value = prev;
      toast(res?.message ?? 'Could not change output device.', 'error');
    }
  });
  const speakerRow = h(
    'div',
    { class: 'rail-field', title: 'Audio output device' },
    h('span', { class: 'rail-icon', 'aria-hidden': 'true' }, icon('speaker', 'size-4')),
    speaker,
  );

  const placement = h(
    'select',
    { class: 'rail-select select', 'aria-label': 'Avatar placement' },
    h('option', { value: 'center' }, 'Center panel'),
    h('option', { value: 'floating' }, 'Floating window'),
  );
  placement.addEventListener('change', async () => {
    const want = placement.value as Placement;
    const res = await backend.setPlacement(want).catch(() => null);
    if (res?.ok) store.set({ placement: want });
    else {
      placement.value = store.get().placement;
      toast(res?.message ?? 'Could not move the avatar.', 'error');
    }
  });
  const placementRow = h(
    'div',
    { class: 'rail-field', title: 'Avatar placement' },
    h('span', { class: 'rail-icon', 'aria-hidden': 'true' }, icon('floatWin', 'size-4')),
    placement,
  );

  const btnSettings = h(
    'button',
    { class: 'rail-item rail-util', type: 'button', 'aria-label': 'Open settings', title: 'AI Service Settings' },
    h('span', { class: 'rail-icon' }, icon('settings', 'size-4')),
    h('span', { class: 'rail-label' }, 'Settings'),
  );
  btnSettings.addEventListener('click', onOpenSettings);

  const foot = h(
    'div',
    { class: 'rail-foot', role: 'group', 'aria-label': 'Controls' },
    h('span', { class: 'rail-section-label' }, 'Controls'),
    btnMic,
    speakerRow,
    placementRow,
    btnSettings,
  );

  store.subscribe((s, prev) => {
    btnHome.classList.toggle('is-active', s.view === 'home');
    btnHome.setAttribute('aria-current', s.view === 'home' ? 'page' : 'false');

    const micIcon = btnMic.querySelector('.rail-icon')!;
    micIcon.replaceChildren(icon(s.micMuted ? 'micOff' : 'mic', 'size-4'));
    btnMic.querySelector('.rail-label')!.textContent = s.micMuted ? 'Mic off' : 'Mic on';
    btnMic.classList.toggle('is-muted', s.micMuted);
    btnMic.classList.toggle('is-off', s.micMuted);
    btnMic.setAttribute('aria-pressed', String(!s.micMuted));
    btnMic.setAttribute('aria-label', s.micMuted ? 'Microphone muted, click to unmute' : 'Microphone live, click to mute');
    btnMic.title = s.micMuted ? 'Microphone muted — click to unmute' : 'Microphone live — click to mute';

    if (s.speakers !== prev.speakers || speaker.options.length === 0) {
      speaker.replaceChildren(...s.speakers.map((n) => h('option', { value: n }, n)));
    }
    speaker.value = s.selectedSpeaker;
    placement.value = s.placement;
  });

  return h('aside', { class: 'sidebar-rail', 'aria-label': 'Navigation sidebar' }, brand, navGroup, foot);
}
