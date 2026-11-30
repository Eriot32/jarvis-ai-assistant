import { h, icon } from '../dom';
import type { Backend, ExecutionMode } from '../types';
import type { Store } from '../state/store';
import { toast, withBusy } from './toast';

const PLACEHOLDER = 'Ask J.A.R.V.I.S. anything…';

const MODE_META: Record<ExecutionMode, { label: string; shortDesc: string; fullDesc: string }> = {
  chat: {
    label: 'Chat',
    shortDesc: 'Conversation only',
    fullDesc: 'Chat mode: general conversation only; desktop, browser, and file tools disabled.',
  },
  agent: {
    label: 'Agent',
    shortDesc: 'Tools & automation enabled',
    fullDesc: 'Agent mode: desktop, browser, app, and file tools enabled with PolicyEngine approval.',
  },
};

/**
 * Floating rounded glass composer card.
 * Top row: sparkle icon + auto-growing textarea.
 * Bottom bar: Chat/Agent mode selector + short description on left, PTT Speak + Send/Stop on right.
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

  const btnPtt = h(
    'button',
    { class: 'btn btn-ptt', type: 'button', 'aria-label': 'Speak to Jarvis' },
    icon('mic', 'size-4'),
    h('span', { class: 'ptt-label hide-sm' }, 'Speak'),
  );
  btnPtt.addEventListener('click', () => void withBusy(btnPtt, () => backend.pushToTalk(), { silentOk: true }));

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
      const mode = store.get().mode;
      const res = await backend.sendMessage(text, mode).catch(() => null);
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

  const modeDesc = h('span', { class: 'composer-mode-desc hide-md' }, MODE_META.agent.shortDesc);
  const modeLive = h('span', { class: 'sr-only', 'aria-live': 'polite', 'aria-atomic': 'true' }, '');

  const makeModeBtn = (m: ExecutionMode): HTMLButtonElement =>
    h(
      'button',
      {
        class: 'seg-btn composer-mode-btn',
        type: 'button',
        role: 'radio',
        'aria-checked': 'false',
        'data-mode': m,
        title: MODE_META[m].fullDesc,
      },
      h('span', { class: 'composer-mode-dot', 'aria-hidden': 'true' }),
      h('span', {}, MODE_META[m].label),
    ) as HTMLButtonElement;

  const btnChatMode = makeModeBtn('chat');
  const btnAgentMode = makeModeBtn('agent');
  const modeBtns: HTMLButtonElement[] = [btnChatMode, btnAgentMode];

  const selectMode = (nextMode: ExecutionMode, announce = true) => {
    if (store.get().mode !== nextMode) {
      store.set({ mode: nextMode });
    }
    if (announce) {
      modeLive.textContent = MODE_META[nextMode].fullDesc;
    }
  };

  for (const btn of modeBtns) {
    btn.addEventListener('click', () => {
      const m = (btn.dataset.mode as ExecutionMode) || 'agent';
      selectMode(m, true);
    });
    btn.addEventListener('keydown', (e) => {
      if (e.key === 'ArrowRight' || e.key === 'ArrowDown' || e.key === 'ArrowLeft' || e.key === 'ArrowUp') {
        e.preventDefault();
        const curIdx = modeBtns.indexOf(btn);
        const step = e.key === 'ArrowRight' || e.key === 'ArrowDown' ? 1 : -1;
        const nextBtn = modeBtns[(curIdx + step + modeBtns.length) % modeBtns.length];
        const nextMode = (nextBtn.dataset.mode as ExecutionMode) || 'agent';
        selectMode(nextMode, true);
        nextBtn.focus();
      }
    });
  }

  const modeGroup = h(
    'div',
    {
      class: 'seg composer-mode-seg',
      role: 'radiogroup',
      'aria-label': 'Execution mode',
    },
    btnChatMode,
    btnAgentMode,
  );

  function syncMode(activeMode: ExecutionMode): void {
    for (const btn of modeBtns) {
      const isOn = btn.dataset.mode === activeMode;
      btn.classList.toggle('is-on', isOn);
      btn.setAttribute('aria-checked', String(isOn));
      btn.tabIndex = isOn ? 0 : -1;
    }
    modeDesc.textContent = MODE_META[activeMode].shortDesc;
  }

  store.subscribe((s) => {
    const voiceOn = s.voiceEnabled !== false;
    btnPtt.disabled = !voiceOn;
    btnPtt.title = !voiceOn
      ? 'Turn on Voice Assistant to use Speak'
      : s.micMuted
        ? 'Microphone is muted'
        : 'Push to talk';
    syncMode(s.mode);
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
    h('div', { class: 'composer-left-tools' }, modeGroup, modeDesc, modeLive),
    h('div', { class: 'composer-right-tools' }, btnPtt, btnAction),
  );

  const card = h('div', { class: 'composer-card composer-field' }, topRow, bottomRow);
  return h('footer', { class: 'composer' }, card);
}
