import { h, icon } from '../dom';
import type { Backend } from '../types';
import type { Store } from '../state/store';

/**
 * Integrated 40px dark-glass custom title bar + workspace status header (Approach C).
 * - Uses native WebView2 CSS `app-region: drag` on the bar and spacer.
 * - Reports the Maximize button's CSS bounding rect + devicePixelRatio to Python
 *   (`window_set_max_button_rect`) so `NativeWindowController` can return `HTMAXBUTTON (9)`
 *   for the native Windows 11 Snap Layout flyout.
 * - Provides a deduplicated click fallback for browser/mock mode.
 */
export function createHeader(store: Store, backend: Backend): HTMLElement {
  const viewChip = h(
    'div',
    { class: 'top-view-pill' },
    h('span', { class: 'top-view-dot', 'aria-hidden': 'true' }),
    h('span', { class: 'top-view-label' }, 'Assistant Home'),
  );

  const dragSpacer = h('div', { class: 'titlebar-drag-spacer', 'aria-hidden': 'true' });

  const conn = h(
    'span',
    { class: 'conn-chip' },
    h('span', { class: 'conn-dot', 'aria-hidden': 'true' }),
    h('span', { class: 'conn-text' }),
  );

  const btnMin = h(
    'button',
    {
      class: 'win-btn win-btn-min',
      type: 'button',
      'data-win-action': 'minimize',
      'aria-label': 'Minimize window',
      title: 'Minimize',
    },
    icon('winMin', 'size-3.5'),
  );

  // In native PyWebView mode, a non-button div without app-region:no-drag stays inside
  // WebView2's in-process Chrome_WidgetWin_0 non-client region so Python's WndProc can
  // return HTMAXBUTTON (9) for native Windows 11 Snap Layouts.
  const btnMax =
    backend.kind === 'pywebview'
      ? h(
          'div',
          {
            class: 'win-btn win-btn-max',
            role: 'button',
            'data-win-action': 'maximize',
            'aria-label': 'Maximize window',
            title: 'Maximize',
          },
          icon('winMax', 'size-3.5'),
        )
      : h(
          'button',
          {
            class: 'win-btn win-btn-max is-browser',
            type: 'button',
            'data-win-action': 'maximize',
            'aria-label': 'Maximize window',
            title: 'Maximize',
          },
          icon('winMax', 'size-3.5'),
        );

  const btnClose = h(
    'button',
    {
      class: 'win-btn win-btn-close',
      type: 'button',
      'data-win-action': 'close',
      'aria-label': 'Close window',
      title: 'Close',
    },
    icon('winClose', 'size-3.5'),
  );

  btnMin.addEventListener('click', () => {
    void backend.windowMinimize().catch(() => null);
  });

  btnMax.addEventListener('click', () => {
    void backend.windowToggleMaximize().catch(() => null);
  });

  btnClose.addEventListener('click', () => {
    void backend.windowClose().catch(() => null);
  });

  const winControls = h(
    'div',
    { class: 'win-controls', role: 'group', 'aria-label': 'Window controls' },
    btnMin,
    btnMax,
    btnClose,
  );

  const right = h('div', { class: 'header-right' }, conn);
  const header = h('header', { class: 'app-header' }, viewChip, dragSpacer, right, winControls);

  let lastRectKey = '';
  const syncMaxButtonRect = () => {
    const r = btnMax.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) return;
    const dpr = window.devicePixelRatio || 1;
    const key = `${Math.round(r.left)},${Math.round(r.top)},${Math.round(r.right)},${Math.round(r.bottom)},${dpr.toFixed(2)}`;
    if (key === lastRectKey) return;
    lastRectKey = key;
    void backend
      .windowSetMaxButtonRect({
        left: r.left,
        top: r.top,
        right: r.right,
        bottom: r.bottom,
        dpr,
      })
      .catch(() => null);
  };

  if (typeof ResizeObserver === 'function') {
    new ResizeObserver(() => syncMaxButtonRect()).observe(header);
  }
  window.addEventListener('resize', syncMaxButtonRect);
  requestAnimationFrame(() => syncMaxButtonRect());

  store.subscribe((s) => {
    viewChip.querySelector('.top-view-label')!.textContent =
      s.view === 'home' ? 'Assistant Home' : 'Conversation';

    const [txt, cls] =
      s.connection === 'connected'
        ? ['Connected', 'is-ok']
        : s.connection === 'error'
          ? ['Connection error', 'is-err']
          : s.connection === 'testing'
            ? ['Testing…', 'is-busy']
            : !s.configured
              ? ['Setup required', 'is-err']
              : [s.ready ? 'Ready' : 'Starting…', s.ready ? 'is-ok' : 'is-busy'];
    conn.querySelector('.conn-text')!.textContent = txt;
    conn.className = `conn-chip ${cls}`;

    const isMax = !!s.windowMaximized;
    const label = isMax ? 'Restore window' : 'Maximize window';
    btnMax.setAttribute('aria-label', label);
    btnMax.setAttribute('title', isMax ? 'Restore' : 'Maximize');
    btnMax.classList.toggle('is-hovered', !!s.windowMaxHovered);
    btnMax.replaceChildren(icon(isMax ? 'winRestore' : 'winMax', 'size-3.5'));
    requestAnimationFrame(() => syncMaxButtonRect());
  });

  return header;
}
