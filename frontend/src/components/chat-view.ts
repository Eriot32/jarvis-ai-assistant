import { h, icon } from '../dom';
import type { ChatMessage } from '../types';
import type { Store } from '../state/store';

const NEAR_BOTTOM_PX = 90;

/**
 * Render plain text with fenced code blocks (```...```) and inline code (`...`)
 * using safe DOM nodes only (no innerHTML).
 */
function renderFormattedText(container: HTMLElement, text: string): void {
  const frag = document.createDocumentFragment();
  const fenceRe = /```([a-zA-Z0-9_-]*)\n?([\s\S]*?)```/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;

  const appendInline = (chunk: string) => {
    if (!chunk) return;
    const inlineRe = /`([^`\n]+)`/g;
    let idx = 0;
    let m: RegExpExecArray | null;
    while ((m = inlineRe.exec(chunk)) !== null) {
      if (m.index > idx) {
        frag.append(document.createTextNode(chunk.slice(idx, m.index)));
      }
      frag.append(h('code', { class: 'msg-inline-code' }, m[1]));
      idx = m.index + m[0].length;
    }
    if (idx < chunk.length) {
      frag.append(document.createTextNode(chunk.slice(idx)));
    }
  };

  while ((match = fenceRe.exec(text)) !== null) {
    if (match.index > lastIndex) {
      appendInline(text.slice(lastIndex, match.index));
    }
    const lang = match[1]?.trim();
    const code = match[2].replace(/\n$/, '');
    const pre = h(
      'pre',
      { class: 'msg-code', ...(lang ? { 'data-lang': lang } : {}) },
      h('code', {}, code),
    );
    frag.append(pre);
    lastIndex = match.index + match[0].length;
  }
  if (lastIndex < text.length) {
    appendInline(text.slice(lastIndex));
  }
  container.replaceChildren(frag);
}

function fillBody(body: HTMLElement, m: ChatMessage): void {
  if (m.pending && !m.text) {
    body.replaceChildren(
      h('span', { class: 'typing', 'aria-hidden': 'true' }, h('i'), h('i'), h('i')),
      h('span', { class: 'msg-pending' }, 'J.A.R.V.I.S. is thinking…'),
    );
  } else {
    renderFormattedText(body, m.text);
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

  const nodes = new Map<string, { el: HTMLElement; body: HTMLElement; text: string; pending: boolean }>();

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
        nodes.set(m.id, { el, body: created.body, text: m.text, pending: !!m.pending });
        addedNew = true;
      } else {
        el = cached.el;
        if (cached.text !== m.text || cached.pending !== !!m.pending) {
          el.classList.toggle('is-pending', !!m.pending);
          fillBody(cached.body, m);
          cached.text = m.text;
          cached.pending = !!m.pending;
        }
      }
      const expected: Element | null = anchor ? anchor.nextElementSibling : list.firstElementChild;
      if (expected !== el) list.insertBefore(el, expected);
      anchor = el;
    }
    for (const [id, n] of nodes) {
      if (!seen.has(id)) {
        n.el.remove();
        nodes.delete(id);
      }
    }
    empty.hidden = s.messages.length > 0;
    if (stick || addedNew) {
      scrollToBottom(addedNew);
    }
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
