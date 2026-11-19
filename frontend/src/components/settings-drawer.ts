import { h, icon } from '../dom';
import type { Backend, ServiceSettings, ServiceSettingsInput } from '../types';
import type { Store } from '../state/store';
import { withBusy } from './toast';

const NOT_CONFIGURED = '';

function field(id: string, label: string, control: HTMLElement, help?: string): HTMLElement {
  return h(
    'div',
    { class: 'field' },
    h('label', { class: 'field-label', for: id }, label),
    control,
    help ? h('p', { class: 'field-help', id: `${id}-help` }, help) : null,
  );
}

/** Right-side slide-over replacing the legacy AI Service Settings window. */
export function createSettingsDrawer(store: Store, backend: Backend): { el: HTMLElement; open: () => void; close: () => void } {
  const provider = h('select', { id: 'set-provider', class: 'select w-full' });
  const model = h('input', { id: 'set-model', class: 'input', type: 'text', autocomplete: 'off', spellcheck: 'false', placeholder: 'e.g. gpt-4.1-mini' });
  const key = h('input', { id: 'set-key', class: 'input pr-10', type: 'password', autocomplete: 'off', spellcheck: 'false', 'aria-describedby': 'set-key-help' });
  const reveal = h('button', { class: 'input-addon', type: 'button', 'aria-label': 'Show API key', 'aria-pressed': 'false' }, icon('eye'));
  reveal.addEventListener('click', () => {
    const show = key.type === 'password';
    key.type = show ? 'text' : 'password';
    reveal.replaceChildren(icon(show ? 'eyeOff' : 'eye'));
    reveal.setAttribute('aria-pressed', String(show));
    reveal.setAttribute('aria-label', show ? 'Hide API key' : 'Show API key');
  });
  const keyWrap = h('div', { class: 'relative' }, key, reveal);
  const endpoint = h('input', { id: 'set-endpoint', class: 'input', type: 'url', autocomplete: 'off', spellcheck: 'false', placeholder: 'Optional — leave blank for the provider default' });
  const language = h('select', { id: 'set-language', class: 'select w-full' });
  const keyHelp = h('p', { class: 'field-help', id: 'set-key-help' });

  const connLine = h('p', { class: 'conn-line', role: 'status', 'aria-live': 'polite' });

  const btnSave = h('button', { class: 'btn btn-primary', type: 'button' }, icon('check'), 'Save');
  const btnTest = h('button', { class: 'btn btn-secondary', type: 'button' }, icon('plug'), 'Test connection');
  const btnScan = h('button', { class: 'btn btn-secondary', type: 'button' }, icon('apps'), 'Scan my apps');
  const dataDir = h('code', { class: 'data-path' });

  const btnClose = h('button', { class: 'btn btn-icon', type: 'button', 'aria-label': 'Close settings' }, icon('close'));
  const overlay = h('div', { class: 'drawer-overlay', 'aria-hidden': 'true' });

  const keyField = h('div', { class: 'field' }, h('label', { class: 'field-label', for: 'set-key' }, 'API key'), keyWrap, keyHelp);

  const panel = h(
    'aside',
    { class: 'drawer', role: 'dialog', 'aria-modal': 'true', 'aria-labelledby': 'drawer-title', tabindex: '-1' },
    h(
      'header',
      { class: 'drawer-head' },
      h('div', {}, h('h2', { id: 'drawer-title', class: 'drawer-title' }, 'AI Service Settings'), h('p', { class: 'drawer-sub' }, 'Pick a provider, then add your model ID and API key.')),
      btnClose,
    ),
    h(
      'div',
      { class: 'drawer-body' },
      h(
        'section',
        { class: 'card' },
        h('h3', { class: 'card-title' }, 'AI provider'),
        field('set-provider', 'Provider', provider),
        field('set-model', 'Model', model),
        keyField,
        field('set-endpoint', 'Endpoint', endpoint, 'Only needed for self-hosted or proxy endpoints.'),
        field('set-language', 'Language', language, 'Language Jarvis uses when replying.'),
        connLine,
        h('div', { class: 'btn-row' }, btnSave, btnTest),
      ),
      h(
        'section',
        { class: 'card' },
        h('h3', { class: 'card-title' }, 'Apps'),
        h('p', { class: 'card-text' }, 'Index installed apps so Jarvis can open them by name.'),
        h('div', { class: 'btn-row' }, btnScan),
      ),
    ),
    h('footer', { class: 'drawer-foot' }, h('span', { class: 'drawer-foot-label' }, 'All data stays inside'), dataDir),
  );

  const el = h('div', { class: 'drawer-root' }, overlay, panel);
  let lastFocus: HTMLElement | null = null;

  const fill = (s: ServiceSettings) => {
    provider.replaceChildren(
      h('option', { value: NOT_CONFIGURED }, '— not configured —'),
      ...s.providers.map((p) => h('option', { value: p.id }, p.label)),
    );
    provider.value = s.provider || NOT_CONFIGURED;
    model.value = s.model;
    endpoint.value = s.endpoint;
    language.replaceChildren(...s.languages.map((l) => h('option', { value: l.id }, l.label)));
    language.value = s.language || 'auto';
    key.value = '';
    const updateKeyHint = () => {
      const sel = s.providers.find((p) => p.id === provider.value);
      const stored = sel ? !!sel.hasKey : s.hasApiKey;
      key.placeholder = stored ? '•••••••• stored — type to replace' : 'Paste your API key';
    };
    updateKeyHint();
    provider.onchange = updateKeyHint;
    keyHelp.textContent = 'Stored in Windows Credential Manager — never in config.json.';
    dataDir.textContent = s.dataDir;
  };

  const collect = (): ServiceSettingsInput => ({
    provider: provider.value,
    model: model.value,
    endpoint: endpoint.value,
    language: language.value,
    ...(key.value ? { apiKey: key.value } : {}),
  });

  btnSave.addEventListener('click', async () => {
    const res = await withBusy(btnSave, () => backend.saveServiceSettings(collect()));
    if (res?.ok) {
      key.value = '';
      fill(await backend.getServiceSettings());
      store.set({ configured: true });
    }
  });
  btnTest.addEventListener('click', async () => {
    store.set({ connection: 'testing' });
    connLine.textContent = 'Testing connection…';
    connLine.className = 'conn-line is-busy';
    const res = await withBusy(btnTest, () => backend.testConnection(collect()), { silentOk: true });
    store.set({ connection: res?.ok ? 'connected' : 'error' });
    connLine.textContent = res?.message ?? 'Connection test failed.';
    connLine.className = `conn-line ${res?.ok ? 'is-ok' : 'is-err'}`;
  });
  btnScan.addEventListener('click', () => void withBusy(btnScan, () => backend.scanApps()));

  const busy = () => [btnSave, btnTest].some((b) => b.dataset.busy === '1');

  const open = async () => {
    if (store.get().settingsOpen) return;
    lastFocus = document.activeElement as HTMLElement | null;
    connLine.textContent = '';
    connLine.className = 'conn-line';
    store.set({ settingsOpen: true });
    try {
      fill(await backend.getServiceSettings());
    } catch {
      connLine.textContent = 'Could not load settings.';
      connLine.className = 'conn-line is-err';
    }
    provider.focus();
  };
  const close = () => {
    if (!store.get().settingsOpen || busy()) return;
    key.value = '';
    store.set({ settingsOpen: false });
    lastFocus?.focus();
  };

  btnClose.addEventListener('click', close);
  overlay.addEventListener('click', close);
  window.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && store.get().settingsOpen) {
      e.stopPropagation();
      close();
    }
  });
  panel.addEventListener('keydown', (e) => {
    if (e.key === 'Tab') {
      const f = [...panel.querySelectorAll<HTMLElement>('button, input, select, [tabindex="0"]')].filter((x) => !x.hasAttribute('disabled'));
      if (!f.length) return;
      const first = f[0];
      const last = f[f.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    }
  });

  store.subscribe((s) => {
    el.classList.toggle('is-open', s.settingsOpen);
    el.inert = !s.settingsOpen;
  });

  return { el, open: () => void open(), close };
}
