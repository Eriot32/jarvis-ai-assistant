import { h, icon } from '../dom';
import type { Backend, Mode } from '../types';
import type { Store } from '../state/store';
import { toast, withBusy } from './toast';

const PLACEHOLDER = 'Ask J.A.R.V.I.S. anything…';

/**
 * Floating rounded glass composer card.
 * Top row: sparkle icon + auto-growing textarea.
 * Bottom bar: Chat/Agent mode pills + keyboard hint on left, PTT Speak + Send/Stop on right.
 * (No duplicate Settings button inside the composer.)
 */
export function createComposer(store: Store, backend: Backend): HTMLElement {
  const modeBtns = (['Chat', 'Agent'] as Mode[]).map((m) => {
    const b = h('button', { class: 'seg-btn', type: 'button', role: 'radio', 'aria-checked': 'false' }, m);
    b.addEventListener('click', async () => {
      if (store.get().mode === m) return;
      const res = await backend.setMode(m).catch(() => null);
      if (res?.ok) store.set({ mode: m });
      else toast(res?.message ?? 'Could not switch mode.', 'error');
    });
    return b;
  });
  const seg = h('div', { class: 'seg', role: 'radiogroup', 'aria-label': 'Operating mode' }, ...modeBtns);

  const input = h('textarea', {
    class: 'composer-input',
    rows: 1,
    placeholder: PLACEHOLDER,
    'aria-label': 'Instruction for Jarvis',
  });
  const grow = () => {
    input.style.height = 'auto';
    if (!input.value) {
      input.style.removeProperty('height');
      return;
    }
    input.style.height = `${Math.min(input.scrollHeight, 136)}px`;
  };
  input.addEventListener('input', () => {
    if (input.value === '\n') input.value = '';
    grow();
    sync();
  });

  const btnPtt = h(
    'button',
    { class: 'btn btn-ptt', type: 'button', 'aria-label': 'Speak to Jarvis' },
    icon('mic', 'size-4'),
    h('span', { class: 'ptt-label hide-sm' }, 'Speak'),
  );
  btnPtt.addEventListener('click', () => void withBusy(btnPtt, () => backend.pushToTalk(), { silentOk: true }));

  const btnAction = h('button', { class: 'btn btn-send', type: 'button' });

  const submit = async () => {
    const s = store.get();
    if (s.isGenerating) return;
    const text = input.value.trim();
    if (!text) return;
    input.value = '';
    grow();
    sync();
    const res = await backend.sendMessage(text, s.mode).catch(() => null);
    if (!res?.ok) {
      input.value = text;
      grow();
      sync();
      toast(res?.message ?? 'Could not send.', 'error');
    }
  };

  const stop = async () => {
    btnAction.disabled = true;
    const res = await backend.stopGeneration().catch(() => null);
    if (!res?.ok) toast(res?.message ?? 'Could not stop.', 'error');
    btnAction.disabled = false;
  };

  btnAction.addEventListener('click', () => void (store.get().isGenerating ? stop() : submit()));
  input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      void submit();
    } else if (e.key === 'Escape' && store.get().isGenerating) {
      void stop();
    }
  });

  function sync(): void {
    const s = store.get();
    if (s.isGenerating) {
      btnAction.replaceChildren(icon('stop', 'size-4'), h('span', {}, 'Stop'));
      btnAction.className = 'btn btn-stop';
      btnAction.setAttribute('aria-label', 'Stop response');
      btnAction.disabled = false;
    } else {
      btnAction.replaceChildren(icon('arrowUp', 'size-4'), h('span', { class: 'send-label' }, 'Send'));
      btnAction.className = 'btn btn-send';
      btnAction.setAttribute('aria-label', 'Send instruction');
      btnAction.disabled = !input.value.trim();
    }
  }

  store.subscribe((s) => {
    modeBtns.forEach((b, i) => {
      const on = (['Chat', 'Agent'] as Mode[])[i] === s.mode;
      b.setAttribute('aria-checked', String(on));
      b.classList.toggle('is-on', on);
    });
    btnPtt.title = s.micMuted ? 'Microphone is muted' : 'Push to talk';
    sync();
  });

  const topRow = h(
    'div',
    { class: 'composer-top' },
    h('span', { class: 'composer-spark', 'aria-hidden': 'true' }, icon('spark', 'size-4')),
    input,
  );

  const bottomRow = h(
    'div',
    { class: 'composer-bottom' },
    h('div', { class: 'composer-left-tools' }, seg, h('span', { class: 'composer-hint hide-md' }, 'Enter to send · Shift+Enter for new line')),
    h('div', { class: 'composer-right-tools' }, btnPtt, btnAction),
  );

  const card = h('div', { class: 'composer-card composer-field' }, topRow, bottomRow);
  return h('footer', { class: 'composer' }, card);
}
