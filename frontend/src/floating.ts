import './styles.css';
import { h, icon } from './dom';
import { Store, initialAppState } from './state/store';
import { bindBackend } from './state/bind-backend';
import { createBackend } from './services/backend';
import { AudioFeed, MockAudioProducer } from './services/audio-feed';
import { createAvatarStage } from './components/avatar-stage';
import { mountDemoPanel } from './components/demo-panel';

/** Compact floating avatar window (separate PyWebView window in Phase 2). */
async function boot(): Promise<void> {
  const root = document.getElementById('app')!;
  const store = new Store(initialAppState());
  const backend = await createBackend();
  const feed = new AudioFeed();
  const producer = backend.kind === 'mock' ? new MockAudioProducer(feed, 24) : null;
  (window as unknown as { __jarvisAudio: (f: unknown) => void }).__jarvisAudio = (f) =>
    feed.push(f as Parameters<AudioFeed['push']>[0]);
  bindBackend(store, backend);

  const btnDock = h('button', { class: 'btn btn-icon float-dock', type: 'button', 'aria-label': 'Dock avatar to main window', title: 'Dock to main window' }, icon('dock'));
  btnDock.addEventListener('click', () => void backend.setPlacement('center'));

  const stage = createAvatarStage(store, feed, producer, { compact: true });
  root.replaceChildren(h('div', { class: 'float-shell pywebview-drag-region' }, stage, btnDock));

  if (backend.kind === 'mock' && (import.meta.env.DEV || new URLSearchParams(location.search).has('demo'))) {
    mountDemoPanel(root, store);
  }
  const init = await backend.getInitialState().catch(() => null);
  store.set({ ...(init ?? {}), placement: 'floating', ready: true });
}

void boot();
