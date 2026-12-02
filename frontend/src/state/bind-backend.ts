import type { Backend, BackendEvent, ChatMessage } from '../types';
import type { Store } from './store';

/** Applies backend events to the store. Single place where events land. */
export function bindBackend(store: Store, backend: Backend): () => void {
  return backend.on((e: BackendEvent) => {
    const s = store.get();
    switch (e.type) {
      case 'status':
        store.set({ status: e.status });
        break;
      case 'generating':
        store.set({ isGenerating: e.active, ...(e.active ? { view: 'chat' } : {}) });
        break;
      case 'message':
        store.set({
          messages: [...s.messages, e.message],
          ...(e.message.role === 'master' ? { view: 'chat' } : {}),
        });
        break;
      case 'message_delta':
        store.set({ messages: patch(s.messages, e.id, { text: e.text, pending: true }) });
        break;
      case 'message_thinking':
        store.set({
          messages: patch(s.messages, e.id, {
            thinking: e.text,
            thinkingDone: e.done,
            ...(e.done ? { thinkingTokens: e.tokens ?? null } : {}),
          }),
        });
        break;
      case 'message_done': {
        const done = patch(s.messages, e.id, { pending: false });
        // Drop an empty placeholder (e.g. stopped before any text arrived).
        store.set({ messages: done.filter((m) => m.id !== e.id || m.text || m.thinking) });
        break;
      }
      case 'speech':
        store.set({ speakingId: e.active ? e.id : null });
        break;
      case 'mic_muted':
        store.set({ micMuted: e.muted });
        break;
      case 'voice_enabled':
        store.set({ voiceEnabled: e.enabled });
        break;
      case 'appearance':
        store.set({ appearance: e.appearance });
        break;
      case 'placement':
        store.set({ placement: e.placement });
        break;
      case 'navigate':
        store.set({ view: e.view });
        break;
      case 'conversations':
        store.set({
          conversations: e.conversations,
          activeConversationId: e.activeConversationId,
        });
        break;
      case 'conversation_loaded':
        store.set({
          activeConversationId: e.conversationId,
          messages: e.messages,
          view: e.view,
          pendingApproval: null,
        });
        break;
      case 'window_state':
        store.set({
          ...(typeof e.maximized === 'boolean' ? { windowMaximized: e.maximized } : {}),
          ...(typeof e.maxHover === 'boolean' ? { windowMaxHovered: e.maxHover } : {}),
        });
        break;
      case 'approval_request':
        store.set({ pendingApproval: e.request });
        break;
      case 'approval_resolved':
        if (s.pendingApproval?.requestId === e.requestId) {
          store.set({ pendingApproval: null });
        }
        break;
      case 'toast':
        // Routed by main.ts; kept here for exhaustiveness.
        break;
    }
  });
}

function patch(list: ChatMessage[], id: string, p: Partial<ChatMessage>): ChatMessage[] {
  return list.map((m) => (m.id === id ? { ...m, ...p } : m));
}
