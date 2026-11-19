import { h } from '../dom';
import type { Store } from '../state/store';

/**
 * Minimal top status bar inside the workspace.
 * All hardware/display/settings controls now live in the left sidebar Controls
 * section and the 3 Home quick-action cards so nothing is duplicated here.
 */
export function createHeader(store: Store): HTMLElement {
  const viewChip = h(
    'div',
    { class: 'top-view-pill' },
    h('span', { class: 'top-view-dot', 'aria-hidden': 'true' }),
    h('span', { class: 'top-view-label' }, 'Assistant Home'),
  );

  const conn = h(
    'span',
    { class: 'conn-chip' },
    h('span', { class: 'conn-dot', 'aria-hidden': 'true' }),
    h('span', { class: 'conn-text' }),
  );

  const right = h('div', { class: 'header-right' }, conn);

  store.subscribe((s) => {
    viewChip.querySelector('.top-view-label')!.textContent = s.view === 'home' ? 'Assistant Home' : 'Conversation';

    const [txt, cls] =
      s.connection === 'connected' ? ['Connected', 'is-ok']
      : s.connection === 'error' ? ['Connection error', 'is-err']
      : s.connection === 'testing' ? ['Testing…', 'is-busy']
      : !s.configured ? ['Setup required', 'is-err']
      : [s.ready ? 'Ready' : 'Starting…', s.ready ? 'is-ok' : 'is-busy'];
    conn.querySelector('.conn-text')!.textContent = txt;
    conn.className = `conn-chip ${cls}`;
  });

  return h('header', { class: 'app-header' }, viewChip, right);
}
