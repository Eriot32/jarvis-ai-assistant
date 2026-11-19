import { h, icon } from '../dom';
import type { ChatMessage } from '../types';
import type { Store } from '../state/store';

const NEAR_BOTTOM_PX = 80;

function bubble(m: ChatMessage): HTMLElement {
  const who = m.role === 'master' ? 'Master' : m.role === 'system' ? 'System' : 'J.A.R.V.I.S.';
  const body = h('div', { class: 'msg-body' });
  if (m.pending && !m.text) {
    body.append(
      h('span', { class: 'typing', 'aria-hidden': 'true' }, h('i'), h('i'), h('i')),
      h('span', { class: 'msg-pending' }, 'Preparing response…'),
    );
  } else {
    body.textContent = m.text;
  }
  return h(
    'article',
    { class: `msg msg-${m.role}${m.pending ? ' is-pending' : ''}`, 'data-id': m.id },
    h('header', { class: 'msg-who' }, m.role === 'jarvis' ? icon('spark', 'size-3') : null, who),
    body,
  );
}

/** Scrollable conversation timeline. Keyed re-render, sticky-bottom scroll. */
export function createChatView(store: Store): HTMLElement {
  const list = h('div', { class: 'chat-list' });
  const empty = h(
    'div',
    { class: 'chat-empty' },
    h('div', { class: 'chat-empty-mark', 'aria-hidden': 'true' }, icon('spark', 'size-5')),
    h('p', { class: 'chat-empty-title' }, 'Ready when you are, Master.'),
    h('p', { class: 'chat-empty-sub' }, 'Type an instruction below or press Speak.'),
  );
  const scroller = h('div', { class: 'chat-scroll', role: 'log', 'aria-live': 'polite', 'aria-label': 'Conversation', tabindex: '0' }, empty, list);

  const nodes = new Map<string, { el: HTMLElement; text: string; pending: boolean }>();

  store.subscribe((s, prev) => {
    if (s.messages === prev.messages && nodes.size) return;
    const stick = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < NEAR_BOTTOM_PX;
    const seen = new Set<string>();
    let anchor: Element | null = null;
    for (const m of s.messages) {
      seen.add(m.id);
      const cached = nodes.get(m.id);
      let el: HTMLElement;
      if (!cached || cached.text !== m.text || cached.pending !== !!m.pending) {
        el = bubble(m);
        if (cached) cached.el.replaceWith(el);
        nodes.set(m.id, { el, text: m.text, pending: !!m.pending });
      } else {
        el = cached.el;
      }
      const expected: Element | null = anchor ? anchor.nextElementSibling : list.firstElementChild;
      if (expected !== el) list.insertBefore(el, expected);
      anchor = el;
    }
    for (const [id, n] of nodes) if (!seen.has(id)) { n.el.remove(); nodes.delete(id); }
    empty.hidden = s.messages.length > 0;
    if (stick) scroller.scrollTop = scroller.scrollHeight;
  });

  let pinnedBottom = true;
  scroller.addEventListener('scroll', () => {
    pinnedBottom = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < NEAR_BOTTOM_PX;
  });
  new ResizeObserver(() => {
    if (pinnedBottom) scroller.scrollTop = scroller.scrollHeight;
  }).observe(scroller);

  return h('section', { class: 'chat', 'aria-label': 'Conversation' }, scroller);
}
