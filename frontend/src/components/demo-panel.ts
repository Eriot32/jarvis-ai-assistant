import { h } from '../dom';
import { STATUS } from '../status';
import type { StatusKey } from '../types';
import type { Store } from '../state/store';

/** Dev/design-review only (mock backend): force any agent status. */
export function mountDemoPanel(parent: HTMLElement, store: Store): void {
  const sel = h(
    'select',
    { class: 'select', 'aria-label': 'Demo status' },
    ...(Object.keys(STATUS) as StatusKey[]).map((k) => h('option', { value: k }, k)),
  );
  sel.addEventListener('change', () => store.set({ status: sel.value as StatusKey, micMuted: sel.value === 'MIC_MUTED' }));
  store.subscribe((s) => {
    if (sel.value !== s.status) sel.value = s.status;
  });
  parent.append(h('div', { class: 'demo-panel', title: 'Mock backend: design review states' }, h('span', {}, 'Mock'), sel));
}
