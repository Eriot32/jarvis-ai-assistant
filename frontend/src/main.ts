import './styles.css';
import { h, icon } from './dom';
import { Store, initialAppState } from './state/store';
import { bindBackend } from './state/bind-backend';
import { createBackend } from './services/backend';
import { AudioFeed, MockAudioProducer } from './services/audio-feed';
import { createHeader } from './components/header';
import { createAvatarStage } from './components/avatar-stage';
import { createChatView } from './components/chat-view';
import { createComposer } from './components/composer';
import { createSettingsDrawer } from './components/settings-drawer';
import { mountToasts, toast } from './components/toast';
import { mountDemoPanel } from './components/demo-panel';

async function boot(): Promise<void> {
  const root = document.getElementById('app')!;
  const store = new Store(initialAppState());
  const backend = await createBackend();
  const feed = new AudioFeed();
  // Phase 2 keeps the radial spectrum on the mock audio producer driven by
  // live backend states. Phase 3 replaces this with real RMS/FFT band frames.
  const producer = new MockAudioProducer(feed);

  // Phase 3 entry point: Python pushes transient band frames here.
  (window as unknown as { __jarvisAudio: (f: unknown) => void }).__jarvisAudio = (f) =>
    feed.push(f as Parameters<AudioFeed['push']>[0]);

  bindBackend(store, backend);
  backend.on((e) => e.type === 'toast' && toast(e.text, e.level));

  const drawer = createSettingsDrawer(store, backend);
  const header = createHeader(store, backend, drawer.open);
  const stage = createAvatarStage(store, feed, producer);
  const chat = createChatView(store);
  const composer = createComposer(store, backend);

  const btnDock = h('button', { class: 'btn btn-tool', type: 'button' }, icon('dock'), 'Dock avatar');
  btnDock.addEventListener('click', async () => {
    const res = await backend.setPlacement('center').catch(() => null);
    if (res?.ok) store.set({ placement: 'center' });
  });
  const floatingNote = h(
    'div',
    { class: 'floating-note' },
    h('span', { class: 'status-dot', 'aria-hidden': 'true' }),
    h('span', { class: 'floating-note-text' }, 'Avatar is in the floating window'),
    btnDock,
  );

  const stageCol = h('div', { class: 'stage-col' }, stage);
  const chatCol = h('div', { class: 'chat-col' }, floatingNote, chat);
  const workspace = h('main', { class: 'workspace' }, stageCol, chatCol);
  const shell = h('div', { class: 'app-shell' }, header, workspace, composer);

  root.replaceChildren(shell, drawer.el);
  mountToasts(root);

  store.subscribe((s) => {
    workspace.dataset.placement = s.placement;
    shell.inert = s.settingsOpen;
  });

  const params = new URLSearchParams(location.search);
  if (backend.kind === 'mock' && (import.meta.env.DEV || params.has('demo'))) {
    mountDemoPanel(header.querySelector('.toolbar') ?? shell, store);
  }

  try {
    const init = await backend.getInitialState();
    store.set({ ...init, ready: true });
    if (!init.configured) {
      setTimeout(() => drawer.open(), 250);
    }
  } catch {
    store.set({ ready: true, status: 'OFFLINE' });
    toast('Could not reach the Jarvis backend.', 'error');
  }
}

void boot();
