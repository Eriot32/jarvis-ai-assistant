import './styles.css';
import { h, icon } from './dom';
import { bindCopy, renderMarkdown } from './markdown';
import { statusInfo } from './status';
import { Store, initialAppState } from './state/store';
import { applyAppearanceToDom, normalizeAppearance } from './state/appearance';
import { bindBackend } from './state/bind-backend';
import { createBackend } from './services/backend';
import { AudioFeed, MockAudioProducer } from './services/audio-feed';
import { createApprovalModal } from './components/approval-modal';
import { mountDemoPanel } from './components/demo-panel';

const CLIPS = {
  idle: './media/while-silent.webm',
  talking: './media/while-talking-or-answering.webm',
};

/**
 * Transparent Desktop Companion (`floating.html`).
 *
 * - Displays only the transparent VP9-alpha elf character on the desktop.
 * - Initial state: dock and chat popover are hidden; only the character is visible.
 * - Clicking the character toggles a minimal horizontal 3-icon glass control dock
 *   (144 × 48px, 40 × 40px buttons: Chat, Mic On/Off, Dashboard).
 * - Clicking Chat opens a separate compact glass chat popover wired to the
 *   existing Python agent via the PyWebView bridge.
 */
async function boot(): Promise<void> {
  const root = document.getElementById('app')!;
  const store = new Store(initialAppState());
  const backend = await createBackend();
  const feed = new AudioFeed();
  const producer = backend.kind === 'mock' ? new MockAudioProducer(feed, 24) : null;
  (window as unknown as { __jarvisAudio: (f: unknown) => void }).__jarvisAudio = (f) =>
    feed.push(f as Parameters<AudioFeed['push']>[0]);
  bindBackend(store, backend);

  // --- Transparent Full-Character Avatar Stage ---
  const vIdle = h('video', {
    class: 'companion-video companion-video-idle is-on',
    src: CLIPS.idle,
    autoplay: true,
    loop: true,
    muted: true,
    playsinline: true,
  });
  const vTalk = h('video', {
    class: 'companion-video companion-video-talk',
    src: CLIPS.talking,
    loop: true,
    muted: true,
    playsinline: true,
    preload: 'auto',
  });
  vIdle.muted = true;
  vTalk.muted = true;

  const setVideoPlaying = (video: HTMLVideoElement, shouldPlay: boolean) => {
    if (shouldPlay) {
      if (video.paused) void video.play().catch(() => {});
    } else if (!video.paused) {
      video.pause();
    }
  };

  const characterBtn = h(
    'button',
    {
      class: 'companion-character pywebview-drag-region',
      type: 'button',
      'aria-label': 'J.A.R.V.I.S. floating companion — click to toggle control dock',
      'aria-expanded': 'false',
    },
    vIdle,
    vTalk,
  );

  // --- Compact Horizontal 3-Icon Control Dock (144x48px, 40x40px buttons) ---
  let dockOpen = false;
  let chatOpen = false;

  const makeDockBtn = (id: string, iconName: string, tooltip: string) => {
    const tip = h('span', { class: 'dock-tooltip', role: 'tooltip' }, tooltip);
    const icWrap = h('span', { class: 'dock-icon' }, icon(iconName, 'size-[18px]'));
    const btn = h(
      'button',
      {
        class: 'dock-btn',
        type: 'button',
        'data-dock-action': id,
        'aria-label': tooltip,
      },
      icWrap,
      tip,
    );
    return { btn, icWrap, tip };
  };

  const chatCtl = makeDockBtn('chat', 'messageCircle', 'Chat');
  const micCtl = makeDockBtn('mic', 'mic', 'Mic On');
  const micDot = h('span', { class: 'dock-mic-dot', 'aria-hidden': 'true' });
  micCtl.btn.append(micDot);
  const dashCtl = makeDockBtn('dashboard', 'layoutDashboard', 'Dashboard');

  const dock = h(
    'nav',
    {
      class: 'companion-dock',
      role: 'toolbar',
      'aria-label': 'Companion quick controls',
      'aria-hidden': 'true',
    },
    chatCtl.btn,
    micCtl.btn,
    dashCtl.btn,
  );
  // Prevent clicks inside the dock from bubbling to the character or outside-click handler
  dock.addEventListener('click', (e) => e.stopPropagation());

  // --- Separate Compact Chat Popover ---
  const popReply = h(
    'div',
    { class: 'companion-chat-reply msg-body', role: 'log', 'aria-live': 'polite' },
    "Hi, Master. I'm right here with you.",
  );
  bindCopy(popReply);
  const popClose = h(
    'button',
    { class: 'companion-chat-close', type: 'button', 'aria-label': 'Close chat popover', title: 'Close' },
    icon('close', 'size-3.5'),
  );
  const popHead = h(
    'div',
    { class: 'companion-chat-head' },
    h('span', { class: 'companion-chat-title' }, icon('spark', 'size-3.5'), 'J.A.R.V.I.S.'),
    popClose,
  );
  const popInput = h('input', {
    class: 'companion-chat-input',
    type: 'text',
    placeholder: 'Ask J.A.R.V.I.S.…',
    'aria-label': 'Message J.A.R.V.I.S.',
    autocomplete: 'off',
  });
  const popSend = h(
    'button',
    { class: 'companion-chat-send', type: 'button', 'aria-label': 'Send message' },
    icon('arrowUp', 'size-3.5'),
  );
  const popForm = h('div', { class: 'companion-chat-form' }, popInput, popSend);
  const chatPopover = h(
    'section',
    {
      class: 'companion-chat-popover',
      role: 'dialog',
      'aria-label': 'Quick chat with J.A.R.V.I.S.',
      'aria-hidden': 'true',
    },
    popHead,
    popReply,
    popForm,
  );
  chatPopover.addEventListener('click', (e) => e.stopPropagation());

  function syncMenuState(): void {
    dock.classList.toggle('is-open', dockOpen);
    dock.setAttribute('aria-hidden', String(!dockOpen));
    characterBtn.setAttribute('aria-expanded', String(dockOpen));
    chatCtl.btn.classList.toggle('is-active', chatOpen);
    chatPopover.classList.toggle('is-open', dockOpen && chatOpen);
    chatPopover.setAttribute('aria-hidden', String(!(dockOpen && chatOpen)));
  }

  function setDockOpen(open: boolean): void {
    dockOpen = open;
    if (!open) chatOpen = false;
    syncMenuState();
  }

  function setChatOpen(open: boolean): void {
    chatOpen = open;
    syncMenuState();
    if (open) {
      setTimeout(() => popInput.focus(), 40);
    }
  }

  // Toggle dock when clicking the character (ignore if user dragged the window)
  let downX = 0;
  let downY = 0;
  characterBtn.addEventListener('pointerdown', (e) => {
    downX = e.screenX;
    downY = e.screenY;
  });
  characterBtn.addEventListener('click', (e) => {
    e.stopPropagation();
    const moved = Math.hypot(e.screenX - downX, e.screenY - downY);
    if (moved > 8) return;
    setDockOpen(!dockOpen);
  });
  characterBtn.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      setDockOpen(!dockOpen);
    }
  });

  // 1. Chat button -> toggles compact chat popover
  chatCtl.btn.addEventListener('click', (e) => {
    e.stopPropagation();
    setChatOpen(!chatOpen);
  });
  popClose.addEventListener('click', (e) => {
    e.stopPropagation();
    setChatOpen(false);
  });

  const submitQuickChat = async () => {
    const s = store.get();
    if (s.isGenerating) {
      await backend.stopGeneration().catch(() => null);
      return;
    }
    const text = popInput.value.trim();
    if (!text) return;
    popInput.value = '';
    popReply.textContent = 'Thinking, Master…';
    popReply.classList.add('is-pending');
    const res = await backend.sendMessage(text).catch(() => null);
    if (!res?.ok) {
      popReply.textContent = res?.message ?? 'Could not send message.';
      popReply.classList.remove('is-pending');
    }
  };
  popSend.addEventListener('click', () => void submitQuickChat());
  popInput.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') {
      e.preventDefault();
      void submitQuickChat();
    } else if (e.key === 'Escape') {
      e.stopPropagation();
      setChatOpen(false);
    }
  });

  // 2. Microphone button -> toggles real microphone mute state via backend
  micCtl.btn.addEventListener('click', async (e) => {
    e.stopPropagation();
    if (micCtl.btn.disabled) return;
    micCtl.btn.disabled = true;
    try {
      const wantMuted = !store.get().micMuted;
      const res = await backend.setMicMuted(wantMuted);
      if (res) store.set({ micMuted: res.muted });
    } finally {
      micCtl.btn.disabled = false;
    }
  });

  // 3. Dashboard button -> brings main dashboard to foreground on Home view
  dashCtl.btn.addEventListener('click', async (e) => {
    e.stopPropagation();
    await backend.activateDashboard().catch(() => null);
  });

  // Click outside character/dock/popover or press Escape -> closes menu
  document.addEventListener('click', () => {
    if (dockOpen) setDockOpen(false);
  });
  window.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && dockOpen) {
      setDockOpen(false);
    }
  });

  const approvalModal = createApprovalModal(store, backend);
  const stageWrap = h('div', { class: 'companion-stage' }, characterBtn, dock, chatPopover, approvalModal);
  root.replaceChildren(stageWrap);

  store.subscribe((s, prev) => {
    if (s.appearance !== prev.appearance || s === prev) {
      applyAppearanceToDom(s.appearance);
    }
    const info = statusInfo(s.status);
    stageWrap.dataset.visual = info.visual;
    producer?.setState(info.visual);

    const talking = info.visual === 'speaking';
    const hidden = document.hidden;
    vTalk.classList.toggle('is-on', talking);
    vIdle.classList.toggle('is-on', !talking);
    setVideoPlaying(vTalk, !hidden && talking);
    setVideoPlaying(vIdle, !hidden && !talking);

    // Update Microphone button icon, tooltip, aria state, and status dot
    const voiceOn = s.voiceEnabled !== false;
    const micLabel = !voiceOn ? 'Voice Off' : s.micMuted ? 'Mic Off' : 'Mic On';
    micCtl.icWrap.replaceChildren(icon(!voiceOn || s.micMuted ? 'micOff' : 'mic', 'size-[18px]'));
    micCtl.tip.textContent = micLabel;
    micCtl.btn.disabled = !voiceOn;
    micCtl.btn.setAttribute('aria-label', micLabel);
    micCtl.btn.setAttribute('aria-pressed', String(voiceOn && !s.micMuted));
    micCtl.btn.classList.toggle('is-muted', !voiceOn || s.micMuted);
    micDot.classList.toggle('is-muted', !voiceOn || s.micMuted);

    // Update latest J.A.R.V.I.S. reply in the compact chat popover (with sanitized Markdown)
    const lastJarvis = [...s.messages].reverse().find((m) => m.role === 'jarvis');
    if (lastJarvis) {
      if (lastJarvis.pending && !lastJarvis.text) {
        popReply.textContent = 'Preparing response…';
        popReply.classList.add('is-pending');
      } else {
        popReply.innerHTML = renderMarkdown(lastJarvis.text);
        popReply.classList.toggle('is-pending', !!lastJarvis.pending);
      }
    }

    // Toggle Send <-> Stop icon inside popover during active generation
    popSend.replaceChildren(icon(s.isGenerating ? 'stop' : 'arrowUp', 'size-3.5'));
    popSend.classList.toggle('is-stop', s.isGenerating);
    popSend.setAttribute('aria-label', s.isGenerating ? 'Stop response' : 'Send message');
  });

  if (backend.kind === 'mock' && (import.meta.env.DEV || new URLSearchParams(location.search).has('demo'))) {
    mountDemoPanel(root, store);
  }
  const init = await backend.getInitialState().catch(() => null);
  const appearance = normalizeAppearance(init?.appearance);
  applyAppearanceToDom(appearance);
  store.set({
    ...(init ?? {}),
    voiceEnabled: init?.voiceEnabled ?? true,
    appearance,
    placement: 'floating',
    ready: true,
  });
}

void boot();
