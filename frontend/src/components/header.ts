import { h, icon } from '../dom';
import type { Backend, Placement } from '../types';
import type { Store } from '../state/store';
import { toast, withBusy } from './toast';

/** Brand header + compact device toolbar (all legacy menu-bar actions). */
export function createHeader(store: Store, backend: Backend, onOpenSettings: () => void): HTMLElement {
  const brand = h(
    'div',
    { class: 'flex items-center gap-3 min-w-0' },
    h('div', { class: 'brand-mark', 'aria-hidden': 'true' }, icon('spark', 'size-4')),
    h(
      'div',
      { class: 'min-w-0' },
      h('h1', { class: 'brand-title' }, 'J.A.R.V.I.S.'),
      h('p', { class: 'brand-sub' }, 'Your personal AI companion · Calm, capable, always here'),
    ),
  );

  const conn = h('span', { class: 'conn-chip' }, h('span', { class: 'conn-dot', 'aria-hidden': 'true' }), h('span', { class: 'conn-text' }));
  const btnSettings = h('button', { class: 'btn btn-ghost', type: 'button', 'aria-label': 'Open settings' }, icon('settings'), h('span', { class: 'hide-sm' }, 'Settings'));
  btnSettings.addEventListener('click', onOpenSettings);

  const top = h('div', { class: 'header-top' }, brand, h('div', { class: 'flex items-center gap-2' }, conn, btnSettings));

  // --- Device toolbar -------------------------------------------------
  const btnTestMic = h('button', { class: 'btn btn-tool', type: 'button' }, icon('wave'), h('span', {}, 'Test mic'));
  btnTestMic.addEventListener('click', () => void withBusy(btnTestMic, () => backend.testMicrophone()));

  const btnMic = h('button', { class: 'btn btn-tool btn-mic', type: 'button', 'aria-pressed': 'false' });
  btnMic.addEventListener('click', async () => {
    const want = !store.get().micMuted;
    store.set({ micBusy: true });
    const res = await withBusy(btnMic, () => backend.setMicMuted(want), { silentOk: true });
    // Reflect the backend-confirmed state, not the requested one.
    store.set({ micBusy: false, ...(res ? { micMuted: res.muted } : {}) });
  });

  const speaker = h('select', { class: 'select', 'aria-label': 'Audio output device' });
  speaker.addEventListener('change', async () => {
    const prev = store.get().selectedSpeaker;
    const res = await backend.setSpeaker(speaker.value).catch(() => null);
    if (res?.ok) store.set({ selectedSpeaker: speaker.value });
    else {
      speaker.value = prev;
      toast(res?.message ?? 'Could not change output device.', 'error');
    }
  });

  const btnTestVoice = h('button', { class: 'btn btn-tool', type: 'button' }, icon('speaker'), h('span', {}, 'Test voice'));
  btnTestVoice.addEventListener('click', () => void withBusy(btnTestVoice, () => backend.testVoice(), { silentOk: true }));

  const placement = h(
    'select',
    { class: 'select', 'aria-label': 'Avatar placement' },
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

  const group = (label: string, ...kids: Node[]) =>
    h('div', { class: 'tool-group', role: 'group', 'aria-label': label }, ...kids);

  const toolbar = h(
    'div',
    { class: 'toolbar', role: 'toolbar', 'aria-label': 'Voice and display controls' },
    group('Microphone', btnMic, btnTestMic),
    group('Output', h('span', { class: 'tool-icon', 'aria-hidden': 'true' }, icon('speaker')), speaker, btnTestVoice),
    group('Avatar', h('span', { class: 'tool-icon', 'aria-hidden': 'true' }, icon('layout')), placement),
  );

  store.subscribe((s, prev) => {
    btnMic.replaceChildren(icon(s.micMuted ? 'micOff' : 'mic'), h('span', {}, s.micMuted ? 'Mic off' : 'Mic on'));
    btnMic.setAttribute('aria-pressed', String(!s.micMuted));
    btnMic.classList.toggle('is-off', s.micMuted);
    btnMic.setAttribute('aria-label', s.micMuted ? 'Microphone muted, click to unmute' : 'Microphone live, click to mute');

    if (s.speakers !== prev.speakers || speaker.options.length === 0) {
      speaker.replaceChildren(...s.speakers.map((n) => h('option', { value: n }, n)));
    }
    speaker.value = s.selectedSpeaker;
    placement.value = s.placement;

    const [txt, cls] =
      s.connection === 'connected' ? ['Connected', 'is-ok']
      : s.connection === 'error' ? ['Connection error', 'is-err']
      : s.connection === 'testing' ? ['Testing…', 'is-busy']
      : !s.configured ? ['Not configured', 'is-err']
      : [s.ready ? 'Ready' : 'Starting…', s.ready ? 'is-ok' : 'is-busy'];
    conn.querySelector('.conn-text')!.textContent = txt;
    conn.className = `conn-chip ${cls}`;
  });

  return h('header', { class: 'app-header' }, top, toolbar);
}
