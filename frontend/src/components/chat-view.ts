import { h, icon } from '../dom';
import { bindCopy, renderMarkdown } from '../markdown';
import type { Backend, ChatMessage } from '../types';
import type { Store } from '../state/store';

const NEAR_BOTTOM_PX = 90;

/** Explicit user toggles survive streaming repaints; unset = follow the live state. */
const thinkingOpen = new Map<string, boolean>();

interface ThinkingNode {
  el: HTMLElement;
  head: HTMLElement;
  label: HTMLElement;
  pre: HTMLElement;
}

function setThinkingOpen(node: ThinkingNode, open: boolean): void {
  node.el.dataset.open = open ? '1' : '0';
  node.head.setAttribute('aria-expanded', String(open));
}

function createThinking(): ThinkingNode {
  const label = h('span', { class: 'thinking-label' }, 'Thinking…');
  const pre = h('pre', { class: 'thinking-text' });
  const head = h(
    'button',
    { class: 'thinking-head', type: 'button', 'aria-expanded': 'false' },
    h('span', { class: 'thinking-spinner', 'aria-hidden': 'true' }),
    label,
    h('span', { class: 'thinking-chevron', 'aria-hidden': 'true' }),
  );
  const el = h('section', { class: 'thinking', 'aria-label': 'Model thinking' }, head, pre);
  el.hidden = true;
  const node: ThinkingNode = { el, head, label, pre };
  head.addEventListener('click', () => {
    const open = el.dataset.open !== '1';
    if (el.dataset.id) thinkingOpen.set(el.dataset.id, open);
    setThinkingOpen(node, open);
  });
  return node;
}

function renderThinking(node: ThinkingNode, m: ChatMessage): void {
  if (!m.thinking) {
    node.el.hidden = true;
    return;
  }
  node.el.hidden = false;
  node.el.dataset.id = m.id;
  const live = !m.thinkingDone;
  node.el.classList.toggle('is-live', live);
  const label = live
    ? 'Thinking…'
    : m.thinkingTokens
      ? `Thought for ~${m.thinkingTokens} tokens`
      : 'Thought process';
  if (node.label.textContent !== label) node.label.textContent = label;
  if (node.pre.textContent !== m.thinking) node.pre.textContent = m.thinking;
  setThinkingOpen(node, thinkingOpen.has(m.id) ? thinkingOpen.get(m.id) === true : live);
}

function fillBody(body: HTMLElement, m: ChatMessage): void {
  if (m.pending && !m.text && !m.thinking) {
    body.replaceChildren(
      h('span', { class: 'typing', 'aria-hidden': 'true' }, h('i'), h('i'), h('i')),
      h('span', { class: 'msg-pending' }, 'J.A.R.V.I.S. is thinking…'),
    );
    return;
  }
  if (m.role === 'jarvis') {
    // Preserve active "Copied" button feedback on earlier code blocks while subsequent paragraphs stream
    const copiedIndices = new Set<number>();
    body.querySelectorAll<HTMLElement>('.code-block button.copy-btn').forEach((btn, idx) => {
      if (btn.dataset.copied === '1') copiedIndices.add(idx);
    });
    body.innerHTML = renderMarkdown(m.text);
    if (copiedIndices.size > 0) {
      body.querySelectorAll<HTMLElement>('.code-block button.copy-btn').forEach((btn, idx) => {
        if (copiedIndices.has(idx)) {
          btn.textContent = 'Copied';
          btn.dataset.copied = '1';
        }
      });
    }
  } else {
    body.textContent = m.text;
  }
}

function syncStatusBadge(head: HTMLElement, m: ChatMessage): void {
  const existing = head.querySelector<HTMLElement>('.msg-status-badge');
  const st = m.status;
  if (!m.pending && (st === 'interrupted' || st === 'failed')) {
    const label = st === 'interrupted' ? 'Interrupted' : 'Failed';
    const cls = `msg-status-badge is-${st}`;
    if (existing) {
      existing.className = cls;
      existing.textContent = label;
    } else {
      head.append(h('span', { class: cls, 'data-msg-status': st }, label));
    }
  } else if (existing) {
    existing.remove();
  }
}

function createBubble(
  store: Store,
  m: ChatMessage,
  backend: Backend,
  onRegenerate?: (id: string) => void,
): {
  el: HTMLElement;
  head: HTMLElement;
  body: HTMLElement;
  thinking: ThinkingNode;
  regen?: HTMLButtonElement;
  speak?: HTMLButtonElement;
} {
  const who = m.role === 'master' ? 'Master' : m.role === 'system' ? 'System' : 'J.A.R.V.I.S.';
  const head = h(
    'header',
    { class: 'msg-who' },
    m.role === 'jarvis' ? icon('spark', 'size-3') : null,
    h('span', { class: 'msg-who-name' }, who),
  );
  syncStatusBadge(head, m);
  const thinking = createThinking();
  renderThinking(thinking, m);
  const body = h('div', { class: 'msg-body' });
  fillBody(body, m);
  let regen: HTMLButtonElement | undefined;
  let speak: HTMLButtonElement | undefined;
  if (m.role === 'jarvis' && onRegenerate) {
    regen = h(
      'button',
      {
        class: 'msg-regen',
        type: 'button',
        'aria-label': 'Regenerate this reply',
        title: 'Regenerate this reply',
      },
      icon('refresh', 'size-3'),
    );
    regen.addEventListener('click', () => onRegenerate(m.id));
  }
  if (m.role === 'jarvis') {
    speak = h('button', { class: 'msg-regen', type: 'button' }, icon('speaker', 'size-3'));
    speak.hidden = !!m.pending;
    speak.addEventListener('click', () => {
      const active = store.get().speakingId === m.id;
      void (active ? backend.stopSpeech() : backend.speakText(m.text, m.id)).catch(() => undefined);
    });
  }
  const st = m.status || (m.pending ? 'streaming' : 'complete');
  const el = h(
    'article',
    {
      class: `msg msg-${m.role}${m.pending ? ' is-pending' : ''}${st === 'interrupted' || st === 'failed' ? ` is-${st}` : ''}`,
      'data-id': m.id,
      'data-status': st,
    },
    head,
    thinking.el,
    body,
    regen || speak ? h('footer', { class: 'msg-actions' }, regen ?? null, speak ?? null) : null,
  );
  return { el, head, body, thinking, regen, speak };
}

/** Scrollable conversation timeline. In-place streaming updates, smooth auto-scroll. */
export function createChatView(
  store: Store,
  backend: Backend,
  onRegenerate?: (id: string) => void,
): HTMLElement {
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

  const nodes = new Map<
    string,
    {
      el: HTMLElement;
      head: HTMLElement;
      body: HTMLElement;
      thinking: ThinkingNode;
      regen?: HTMLButtonElement;
      speak?: HTMLButtonElement;
      msg: ChatMessage;
    }
  >();
  const queued = new Set<string>();
  let frame = 0;
  let pinnedBottom = true;

  const paint = (id: string) => {
    const node = nodes.get(id);
    if (!node) return;
    const st = node.msg.status || (node.msg.pending ? 'streaming' : 'complete');
    node.el.classList.toggle('is-pending', !!node.msg.pending);
    node.el.classList.toggle('is-interrupted', !node.msg.pending && st === 'interrupted');
    node.el.classList.toggle('is-failed', !node.msg.pending && st === 'failed');
    node.el.dataset.status = st;
    syncStatusBadge(node.head, node.msg);
    renderThinking(node.thinking, node.msg);
    if (node.regen) node.regen.disabled = !!node.msg.pending || store.get().isGenerating;
    if (node.speak) {
      const active = store.get().speakingId === node.msg.id;
      node.speak.hidden = !!node.msg.pending;
      node.speak.replaceChildren(icon(active ? 'stop' : 'speaker', 'size-3'));
      node.speak.setAttribute('aria-label', active ? 'Stop speaking' : 'Speak this reply');
      node.speak.title = active ? 'Stop speaking' : 'Speak this reply';
      node.speak.classList.toggle('is-active', active);
    }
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
    const convSwitched = s.activeConversationId !== prev.activeConversationId;
    if (convSwitched) {
      pinnedBottom = true;
    }
    if (s.messages === prev.messages && s.speakingId === prev.speakingId && nodes.size) return;
    if (s.messages === prev.messages) {
      if (s.speakingId !== prev.speakingId) {
        if (prev.speakingId) paint(prev.speakingId);
        if (s.speakingId) paint(s.speakingId);
      }
      return;
    }
    const stick =
      scroller.clientHeight <= 0 ||
      scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < NEAR_BOTTOM_PX;
    const seen = new Set<string>();
    let anchor: Element | null = null;
    let addedNew = false;

    for (const m of s.messages) {
      seen.add(m.id);
      const cached = nodes.get(m.id);
      let el: HTMLElement;
      if (!cached) {
        const created = createBubble(store, m, backend, onRegenerate);
        el = created.el;
        nodes.set(m.id, {
          el,
          head: created.head,
          body: created.body,
          thinking: created.thinking,
          regen: created.regen,
          speak: created.speak,
          msg: m,
        });
        addedNew = true;
      } else {
        el = cached.el;
        const changed =
          cached.msg.text !== m.text ||
          !!cached.msg.pending !== !!m.pending ||
          cached.msg.status !== m.status ||
          cached.msg.thinking !== m.thinking ||
          !!cached.msg.thinkingDone !== !!m.thinkingDone ||
          cached.msg.thinkingTokens !== m.thinkingTokens;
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
    if (stick || pinnedBottom || convSwitched) {
      pinnedBottom = true;
      scrollToBottom(addedNew && !convSwitched);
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
