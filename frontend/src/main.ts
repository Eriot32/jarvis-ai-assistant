import './styles.css';
import { h, icon } from './dom';
import { Store, initialAppState, type ViewTab } from './state/store';
import { bindBackend } from './state/bind-backend';
import { applyAppearanceToDom, normalizeAppearance } from './state/appearance';
import { createViewTransitionController } from './state/view-transition';
import { createBackend } from './services/backend';
import { AudioFeed, MockAudioProducer } from './services/audio-feed';
import { createSidebar } from './components/sidebar';
import { createHeader } from './components/header';
import { createAvatarStage } from './components/avatar-stage';
import { createChatView } from './components/chat-view';
import { createComposer } from './components/composer';
import { createQuickCards } from './components/quick-cards';
import { createSettingsDrawer } from './components/settings-drawer';
import { createApprovalModal } from './components/approval-modal';
import { mountToasts, toast } from './components/toast';
import { mountDemoPanel } from './components/demo-panel';

async function boot(): Promise<void> {
  const root = document.getElementById('app')!;
  const store = new Store(initialAppState());
  applyAppearanceToDom(store.get().appearance);

  const backend = await createBackend();
  const feed = new AudioFeed();
  // Real PyWebView backend pushes live RMS/FFT frames via window.__jarvisAudio.
  // MockBackend (browser dev / ?demo=1) uses MockAudioProducer.
  const producer = backend.kind === 'mock' ? new MockAudioProducer(feed) : null;

  (window as unknown as { __jarvisAudio: (f: unknown) => void }).__jarvisAudio = (f) =>
    feed.push(f as Parameters<AudioFeed['push']>[0]);

  bindBackend(store, backend);
  backend.on((e) => e.type === 'toast' && toast(e.text, e.level));

  const drawer = createSettingsDrawer(store, backend);
  const approvalModal = createApprovalModal(store, backend);
  const sidebar = createSidebar(store, backend, drawer.open);
  const header = createHeader(store, backend);
  const stage = createAvatarStage(store, feed, producer);
  const chat = createChatView(store, backend, (id) => {
    void backend.regenerateMessage(id).then((res) => {
      if (!res.ok) toast(res.message, 'error');
    });
  });
  const composer = createComposer(store, backend);
  const quickCards = createQuickCards(backend);

  const heroGreeting = h(
    'div',
    { class: 'hero-copy' },
    h('p', { class: 'hero-eyebrow' }, 'Hi, Master'),
    h('h1', { class: 'hero-title brand-title-hero' }, 'How can I help today?'),
    h('p', { class: 'hero-sub' }, 'Your personal AI companion — calm, capable, always here.'),
  );

  // Hidden visually cleanly or used by smoke probes that check `.brand-title`
  const srBrand = h('span', { class: 'brand-title sr-only' }, 'J.A.R.V.I.S.');

  const btnDock = h('button', { class: 'btn btn-tool', type: 'button' }, icon('dock'), 'Dock avatar');
  btnDock.addEventListener('click', async () => {
    const res = await backend.setPlacement('center').catch(() => null);
    if (res?.ok) store.set({ placement: 'center' });
  });
  const floatingNote = h(
    'div',
    { class: 'floating-note' },
    h('span', { class: 'status-dot', 'aria-hidden': 'true' }),
    h('span', { class: 'floating-note-text' }, 'Avatar is active in the floating companion window'),
    btnDock,
  );

  const stageCol = h('div', { class: 'stage-col' }, stage, heroGreeting);
  const chatCol = h('div', { class: 'chat-col' }, floatingNote, chat);
  const centerColumn = h('div', { class: 'center-stack' }, stageCol, chatCol, composer, quickCards);
  const workspace = h('main', { class: 'workspace' }, header, centerColumn);
  const island = h('div', { class: 'app-island' }, srBrand, sidebar, workspace);
  const shell = h('div', { class: 'app-shell' }, island);

  root.replaceChildren(shell, drawer.el, approvalModal);
  mountToasts(root);

  // ------------------------------------------------------------------
  // Bidirectional Composite Transition (Home <-> Conversation)
  // ------------------------------------------------------------------
  let renderedView: ViewTab = store.get().view;
  workspace.dataset.view = renderedView;
  const viewTransition = createViewTransitionController({
    workspace,
    centerColumn,
    avatarStage: stage,
    heroGreeting,
    chatCol,
    composer,
    quickCards,
  });

  store.subscribe((s, prev) => {
    workspace.dataset.placement = s.placement;
    shell.inert = s.settingsOpen || Boolean(s.pendingApproval);
    if (s.appearance !== prev.appearance) {
      applyAppearanceToDom(s.appearance);
    }
    if (s.view !== renderedView) {
      const prevView = renderedView;
      renderedView = s.view;
      viewTransition.transition(prevView, s.view, {
        ready: s.ready,
        placement: s.placement,
        motion: s.appearance.motion,
      });
    }
  });

  if (typeof window.matchMedia === 'function') {
    const mq = window.matchMedia('(prefers-reduced-motion: reduce)');
    mq.addEventListener?.('change', () => applyAppearanceToDom(store.get().appearance));
  }

  // Global keyboard shortcuts (capture phase so Ctrl+K works even when approval modal is open)
  document.addEventListener(
    'keydown',
    (e) => {
      if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey) {
        const k = e.key.toLowerCase();
        if (k === 'k') {
          e.preventDefault();
          e.stopPropagation();
          const pending = store.get().pendingApproval;
          if (pending) {
            store.set({ pendingApproval: null });
            void backend
              .resolveToolApproval(pending.requestId, false)
              .catch(() => null)
              .then(() => backend.createConversation().catch(() => {
                store.set({ view: 'home' });
              }));
            return;
          }
          if (store.get().settingsOpen) drawer.close();
          void backend.createConversation().catch(() => {
            store.set({ view: 'home' });
          });
          const textarea = composer.querySelector<HTMLTextAreaElement>('.composer-input');
          setTimeout(() => textarea?.focus(), 60);
        } else if (k === ',') {
          e.preventDefault();
          if (store.get().pendingApproval) return;
          if (store.get().settingsOpen) drawer.close();
          else drawer.open();
        }
      }
    },
    { capture: true },
  );

  const params = new URLSearchParams(location.search);
  if (backend.kind === 'mock' && (import.meta.env.DEV || params.has('demo'))) {
    mountDemoPanel(header.querySelector('.header-right') ?? shell, store);
  }

  try {
    const init = await backend.getInitialState();
    const appearance = normalizeAppearance(init.appearance);
    applyAppearanceToDom(appearance);
    const hasConversation = init.messages.some((m) => m.role === 'master');
    const initialView: ViewTab = hasConversation ? 'chat' : 'home';
    renderedView = initialView;
    workspace.dataset.view = initialView;
    store.set({
      ...init,
      voiceEnabled: init.voiceEnabled ?? true,
      appearance,
      conversations: init.conversations ?? [],
      activeConversationId: init.activeConversationId ?? null,
      windowMaximized: !!init.windowMaximized,
      pendingApproval: init.pendingApproval ?? null,
      view: initialView,
      ready: true,
    });
    // Belt-and-suspenders: ensure previous chats surface on first open even if
    // the initial-state payload carried none (bridge serialization or timing gap).
    // Clicking "New Chat" works because it reloads conversations via create_conversation;
    // fetch them here so they appear immediately without that manual trigger.
    if (!(init.conversations ?? []).length) {
      void backend.listConversations().then((conversations) => {
        if (conversations?.length) {
          store.set({ conversations });
        }
      }).catch(() => {});
    }
    if (!init.configured) {
      setTimeout(() => drawer.open(), 250);
    }
  } catch {
    store.set({ ready: true, status: 'OFFLINE' });
    toast('Could not reach the Jarvis backend.', 'error');
    // Even if getInitialState faulted, list_conversations may still be reachable.
    void backend.listConversations().then((conversations) => {
      if (conversations?.length) {
        store.set({ conversations });
      }
    }).catch(() => {});
  }
}

void boot();
