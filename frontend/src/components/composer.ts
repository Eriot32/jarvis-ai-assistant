import { h, icon } from '../dom';
import type { Backend, Mode } from '../types';
import type { Store } from '../state/store';
import { toast, withBusy } from './toast';

const PLACEHOLDER = "Enter instruction for JARVIS (e.g. 'open terminal', 'system status', 'search web')…";

/** Bottom composer: PTT, Chat/Agent mode, multi-line input, Send <-> Stop. */
export function createComposer(store: Store, backend: Backend): HTMLElement {
  const btnPtt = h('button', { class: 'btn btn-ptt', type: 'button', 'aria-label': 'Speak to Jarvis' }, icon('mic'), h('span', { class: 'hide-sm' }, 'Speak'));
  btnPtt.addEventListener('click', () => void withBusy(btnPtt, () => backend.pushToTalk(), { silentOk: true }));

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

  const input = h('textarea', { class: 'composer-input', rows: 1, placeholder: PLACEHOLDER, 'aria-label': 'Instruction for Jarvis' });
  const grow = () => {
    input.style.height = 'auto';
    if (!input.value) {
      input.style.removeProperty('height');
      return;
    }
    input.style.height = `${Math.min(input.scrollHeight, 148)}px`;
  };
  input.addEventListener('input', () => {
    if (input.value === '\n') input.value = '';
    grow();
    sync();
  });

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
      btnAction.replaceChildren(icon('stop'), h('span', { class: 'hide-sm' }, 'Stop'));
      btnAction.className = 'btn btn-stop';
      btnAction.setAttribute('aria-label', 'Stop response');
      btnAction.disabled = false;
    } else {
      btnAction.replaceChildren(icon('send'), h('span', { class: 'hide-sm' }, 'Send'));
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

  const field = h('div', { class: 'composer-field' }, input, btnAction);
  return h(
    'footer',
    { class: 'composer' },
    h('div', { class: 'composer-row' }, btnPtt, field),
    h('div', { class: 'composer-meta' }, seg, h('span', { class: 'composer-hint hide-sm' }, 'Enter to send · Shift+Enter for a new line')),
  );
}
