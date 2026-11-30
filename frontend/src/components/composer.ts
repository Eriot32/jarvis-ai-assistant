import { h, icon } from '../dom';
import type { Backend } from '../types';
import type { Store } from '../state/store';
import { toast, withBusy } from './toast';

const PLACEHOLDER = 'Ask J.A.R.V.I.S. anything…';

/**
 * Floating rounded glass composer card.
 * Top row: sparkle icon + auto-growing textarea.
 * Bottom bar: keyboard hint on left, PTT Speak + Send/Stop on right.
 * (No duplicate Settings button inside the composer.)
 */
export function createComposer(store: Store, backend: Backend): HTMLElement {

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

  const btnMic = h('button', { class: 'btn btn-ptt', type: 'button' });
  btnMic.addEventListener('click', () =>
    void withBusy(btnMic, () => backend.setMicMuted(!store.get().micMuted), { silentOk: true }),
  );

  const btnAction = h('button', { class: 'btn btn-send', type: 'button' });
  let submitting = false;

  const submit = async () => {
    const s = store.get();
    if (s.isGenerating || submitting) return;
    const text = input.value.trim();
    if (!text) return;
    submitting = true;
    btnAction.disabled = true;
    try {
      const res = await backend.sendMessage(text, false).catch(() => null);
      if (res?.ok) {
        input.value = '';
        grow();
      } else {
        toast(res?.message ?? 'Could not send.', 'error');
      }
    } finally {
      submitting = false;
      sync();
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
    btnMic.replaceChildren(
      icon(s.micMuted ? 'micOff' : 'mic', 'size-4'),
      h('span', { class: 'ptt-label hide-sm' }, s.micMuted ? 'Mic off' : 'Mic on'),
    );
    btnMic.className = `btn btn-ptt${s.micMuted ? ' is-muted' : ''}`;
    btnMic.setAttribute('aria-label', s.micMuted ? 'Turn voice commands on' : 'Turn voice commands off');
    btnMic.setAttribute('aria-pressed', String(!s.micMuted));
    btnMic.title = s.micMuted ? 'Voice commands are off' : 'Voice commands are on';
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
    h(
      'div',
      { class: 'composer-left-tools' },
      btnMic,
      h('span', { class: 'composer-hint hide-md' }, 'Enter to send · Shift+Enter for new line'),
    ),
    h('div', { class: 'composer-right-tools' }, btnAction),
  );

  const card = h('div', { class: 'composer-card composer-field' }, topRow, bottomRow);
  return h('footer', { class: 'composer' }, card);
}
