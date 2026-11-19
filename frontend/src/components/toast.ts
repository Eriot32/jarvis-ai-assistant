import { h } from '../dom';

export type ToastLevel = 'info' | 'success' | 'error';

let host: HTMLElement | null = null;

export function mountToasts(parent: HTMLElement): void {
  host = h('div', { class: 'toast-host', role: 'status', 'aria-live': 'polite' });
  parent.append(host);
}

export function toast(text: string, level: ToastLevel = 'info', ms = 3200): void {
  if (!host) return;
  const el = h('div', { class: `toast toast-${level}` }, h('span', { class: 'toast-dot', 'aria-hidden': 'true' }), text);
  host.append(el);
  requestAnimationFrame(() => el.classList.add('is-in'));
  setTimeout(() => {
    el.classList.remove('is-in');
    setTimeout(() => el.remove(), 250);
  }, ms);
}

/** Run an async op with a busy button, then toast the result. */
export async function withBusy<T extends { ok: boolean; message: string }>(
  btn: HTMLButtonElement,
  op: () => Promise<T>,
  opts: { silentOk?: boolean } = {},
): Promise<T | null> {
  if (btn.dataset.busy === '1') return null;
  btn.dataset.busy = '1';
  btn.setAttribute('aria-busy', 'true');
  btn.disabled = true;
  try {
    const res = await op();
    if (!res.ok || !opts.silentOk) toast(res.message, res.ok ? 'success' : 'error');
    return res;
  } catch (err) {
    toast(err instanceof Error ? err.message : 'Something went wrong.', 'error');
    return null;
  } finally {
    delete btn.dataset.busy;
    btn.removeAttribute('aria-busy');
    btn.disabled = false;
  }
}
