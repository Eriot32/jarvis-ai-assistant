import { h, icon } from '../dom';
import { bindCopy, renderMarkdown } from '../markdown';
import type { ChatMessage } from '../types';
import type { Store } from '../state/store';

const NEAR_BOTTOM_PX = 90;

function fillBody(body: HTMLElement, m: ChatMessage): void {
  if (m.pending && !m.text) {
    body.replaceChildren(
      h('span', { class: 'typing', 'aria-hidden': 'true' }, h('i'), h('i'), h('i')),
      h('span', { class: 'msg-pending' }, 'J.A.R.V.I.S. is thinking…'),
    );
    return;
  }
  if (m.role === 'jarvis') {
    body.innerHTML = renderMarkdown(m.text);
  } else {
    body.textContent = m.text;
  }
}

function createBubble(m: ChatMessage): { el: HTMLElement; body: HTMLElement } {
  const who = m.role === 'master' ? 'Master' : m.role === 'system' ? 'System' : 'J.A.R.V.I.S.';
  const body = h('div', { class: 'msg-body' });
  fillBody(body, m);
  const el = h(
    'article',
    { class: `msg msg-${m.role}${m.pending ? ' is-pending' : ''}`, 'data-id': m.id },
    h('header', { class: 'msg-who' }, m.role === 'jarvis' ? icon('spark', 'size-3') : null, who),
    body,
  );
  return { el, body };
}

/** Scrollable conversation timeline. In-place streaming updates, smooth auto-scroll. */
export function createChatView(store: Store): HTMLElement {
  const list = h('div', { class: 'chat-list' });
  const empty = h(
    'div',
    { class: 'chat-empty' },
    h('div', { class: 'chat-empty-mark', 'aria-hidden': 'true' }, icon('spark', 'size-5')),
    h('p', { class: 'chat-empty-title' }, 'Ready when you are, Master.'),
    h('p', { class: 'chat-empty-sub' }, 'Type an instruction below or press Speak.'),
  );
  const scroller = h(
    'div',
    {
      class: 'chat-scroll',
      role: 'log',
      'aria-live': 'polite',
      'aria-label': 'Conversation',
      tabindex: '0',
    },
    empty,
    list,
  );

  const nodes = new Map<string, { el: HTMLElement; body: HTMLElement; msg: ChatMessage }>();
  const queued = new Set<string>();
  let frame = 0;
  let pinnedBottom = true;

  const paint = (id: string) => {
    const node = nodes.get(id);
    if (!node) return;
    node.el.classList.toggle('is-pending', !!node.msg.pending);
    fillBody(node.body, node.msg);
  };

  /** One render per animation frame keeps long streaming replies cheap. */
  const flush = () => {
    frame = 0;
    for (const id of queued) paint(id);
    queued.clear();
    if (pinnedBottom) scroller.scrollTop = scroller.scrollHeight;
  };

  const schedule = (id: string) => {
    queued.add(id);
    if (!frame) frame = requestAnimationFrame(flush);
  };

  const scrollToBottom = (smooth: boolean) => {
    const motion = document.documentElement.dataset.motion;
    if (smooth && motion === 'full' && typeof scroller.scrollTo === 'function') {
      scroller.scrollTo({ top: scroller.scrollHeight, behavior: 'smooth' });
    } else {
      scroller.scrollTop = scroller.scrollHeight;
    }
  };

  store.subscribe((s, prev) => {
    if (s.messages === prev.messages && nodes.size) return;
    const stick = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < NEAR_BOTTOM_PX;
    const seen = new Set<string>();
    let anchor: Element | null = null;
    let addedNew = false;

    for (const m of s.messages) {
      seen.add(m.id);
      const cached = nodes.get(m.id);
      let el: HTMLElement;
      if (!cached) {
        const created = createBubble(m);
        el = created.el;
        nodes.set(m.id, { el, body: created.body, msg: m });
        addedNew = true;
      } else {
        el = cached.el;
        const changed = cached.msg.text !== m.text || !!cached.msg.pending !== !!m.pending;
        cached.msg = m;
        if (changed) {
          if (m.role === 'jarvis' && m.pending) {
            schedule(m.id);
          } else {
            queued.delete(m.id);
            paint(m.id);
          }
        }
      }
      const expected: Element | null = anchor ? anchor.nextElementSibling : list.firstElementChild;
      if (expected !== el) list.insertBefore(el, expected);
      anchor = el;
    }
    for (const [id, n] of nodes) {
      if (!seen.has(id)) {
        queued.delete(id);
        n.el.remove();
        nodes.delete(id);
      }
    }
    empty.hidden = s.messages.length > 0;
    if (stick || addedNew) {
      scrollToBottom(addedNew);
    }
  });

  scroller.addEventListener('scroll', () => {
    pinnedBottom = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < NEAR_BOTTOM_PX;
  });
  new ResizeObserver(() => {
    if (pinnedBottom) scroller.scrollTop = scroller.scrollHeight;
  }).observe(scroller);

  bindCopy(scroller);

  return h('section', { class: 'chat', 'aria-label': 'Conversation' }, scroller);
}
