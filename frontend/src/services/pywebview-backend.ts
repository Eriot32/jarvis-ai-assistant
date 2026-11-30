import type {
  AppearanceResult,
  AppearanceSettings,
  Backend,
  BackendEvent,
  ChatMessage,
  ConversationDetail,
  ConversationSummary,
  InitialState,
  OpResult,
  Placement,
  SearchKeyStatus,
  SearchProviderId,
  ServiceSettings,
  ServiceSettingsInput,
} from '../types';

interface RawPywebviewApi {
  get_initial_state(): Promise<InitialState>;
  send_message(text: string, viaVoice?: boolean): Promise<OpResult>;
  stop_generation(): Promise<OpResult>;
  regenerate_message(messageId?: string): Promise<OpResult>;
  push_to_talk(): Promise<OpResult>;
  speak_text(text: string, messageId?: string | null): Promise<OpResult>;
  stop_speech(): Promise<OpResult>;
  set_mic_muted(muted: boolean): Promise<OpResult & { muted: boolean }>;
  test_microphone(): Promise<OpResult>;
  set_speaker(name: string): Promise<OpResult>;
  test_voice(): Promise<OpResult>;
  set_placement(placement: Placement): Promise<OpResult>;
  activate_dashboard(): Promise<OpResult>;
  get_service_settings(): Promise<ServiceSettings>;
  save_service_settings(input: ServiceSettingsInput): Promise<OpResult>;
  save_language(language: string): Promise<OpResult & { language?: string }>;
  test_connection(input: ServiceSettingsInput): Promise<OpResult>;
  save_search_keys(
    keys: Partial<Record<SearchProviderId, string | null>>,
  ): Promise<OpResult & { searchKeys?: Record<SearchProviderId, SearchKeyStatus> }>;
  test_search_key(
    provider: SearchProviderId,
  ): Promise<OpResult & { state?: 'valid' | 'invalid' | 'quota' | 'network' }>;
  scan_apps(): Promise<OpResult>;
  get_appearance(): Promise<AppearanceSettings>;
  preview_appearance(input: AppearanceSettings): Promise<AppearanceResult>;
  save_appearance(input: AppearanceSettings): Promise<AppearanceResult>;
  reset_appearance(): Promise<AppearanceResult>;
  create_conversation(): Promise<OpResult & { conversationId?: string | null; messages?: ChatMessage[] }>;
  list_conversations(query?: string): Promise<ConversationSummary[]>;
  get_conversation(conversationId: string): Promise<OpResult & { conversation?: ConversationDetail }>;
  rename_conversation(conversationId: string, title: string): Promise<OpResult & { conversation?: ConversationSummary }>;
  pin_conversation(conversationId: string, pinned: boolean): Promise<OpResult & { conversation?: ConversationSummary }>;
  delete_conversation(conversationId: string): Promise<OpResult>;
  search_conversations(query: string): Promise<ConversationSummary[]>;
}

declare global {
  interface Window {
    pywebview?: { api?: RawPywebviewApi };
    __jarvisDispatch?: (event: BackendEvent) => void;
  }
}

/**
 * PyWebView bridge adapter. Calls exposed Python API methods and receives
 * asynchronous events pushed from Python via window.__jarvisDispatch(event).
 */
export class PywebviewBackend implements Backend {
  readonly kind = 'pywebview' as const;
  private handlers = new Set<(e: BackendEvent) => void>();

  constructor(private api: RawPywebviewApi) {
    window.__jarvisDispatch = (event: BackendEvent) => {
      for (const h of this.handlers) {
        try {
          h(event);
        } catch {
          // Isolate subscriber errors so one bad handler never breaks others.
        }
      }
    };
  }

  on(handler: (e: BackendEvent) => void): () => void {
    this.handlers.add(handler);
    return () => this.handlers.delete(handler);
  }

  getInitialState(): Promise<InitialState> {
    return this.api.get_initial_state();
  }

  sendMessage(text: string, viaVoice?: boolean): Promise<OpResult> {
    return this.api.send_message(text, !!viaVoice);
  }

  stopGeneration(): Promise<OpResult> {
    return this.api.stop_generation();
  }

  regenerateMessage(messageId?: string): Promise<OpResult> {
    return this.api.regenerate_message(messageId);
  }

  pushToTalk(): Promise<OpResult> {
    return this.api.push_to_talk();
  }

  speakText(text: string, messageId?: string | null): Promise<OpResult> {
    return this.api.speak_text(text, messageId ?? null);
  }

  stopSpeech(): Promise<OpResult> {
    return this.api.stop_speech();
  }

  setMicMuted(muted: boolean): Promise<OpResult & { muted: boolean }> {
    return this.api.set_mic_muted(muted);
  }

  testMicrophone(): Promise<OpResult> {
    return this.api.test_microphone();
  }

  setSpeaker(name: string): Promise<OpResult> {
    return this.api.set_speaker(name);
  }

  testVoice(): Promise<OpResult> {
    return this.api.test_voice();
  }

  setPlacement(placement: Placement): Promise<OpResult> {
    return this.api.set_placement(placement);
  }

  activateDashboard(): Promise<OpResult> {
    return this.api.activate_dashboard();
  }

  getServiceSettings(): Promise<ServiceSettings> {
    return this.api.get_service_settings();
  }

  saveServiceSettings(input: ServiceSettingsInput): Promise<OpResult> {
    return this.api.save_service_settings(input);
  }

  saveLanguage(language: string): Promise<OpResult & { language?: string }> {
    if (typeof this.api.save_language === 'function') {
      return this.api.save_language(language);
    }
    return Promise.resolve({ ok: true, message: 'Language saved.', language });
  }

  testConnection(input: ServiceSettingsInput): Promise<OpResult> {
    return this.api.test_connection(input);
  }

  saveSearchKeys(
    keys: Partial<Record<SearchProviderId, string | null>>,
  ): Promise<OpResult & { searchKeys?: Record<SearchProviderId, SearchKeyStatus> }> {
    return this.api.save_search_keys(keys);
  }

  testSearchKey(
    provider: SearchProviderId,
  ): Promise<OpResult & { state?: 'valid' | 'invalid' | 'quota' | 'network' }> {
    return this.api.test_search_key(provider);
  }

  scanApps(): Promise<OpResult> {
    return this.api.scan_apps();
  }

  getAppearance(): Promise<AppearanceSettings> {
    return this.api.get_appearance();
  }

  previewAppearance(input: AppearanceSettings): Promise<AppearanceResult> {
    return this.api.preview_appearance(input);
  }

  saveAppearance(input: AppearanceSettings): Promise<AppearanceResult> {
    return this.api.save_appearance(input);
  }

  resetAppearance(): Promise<AppearanceResult> {
    return this.api.reset_appearance();
  }

  createConversation(): Promise<OpResult & { conversationId?: string | null; messages?: ChatMessage[] }> {
    return this.api.create_conversation();
  }

  listConversations(query?: string): Promise<ConversationSummary[]> {
    return this.api.list_conversations(query);
  }

  getConversation(conversationId: string): Promise<OpResult & { conversation?: ConversationDetail }> {
    return this.api.get_conversation(conversationId);
  }

  renameConversation(conversationId: string, title: string): Promise<OpResult & { conversation?: ConversationSummary }> {
    return this.api.rename_conversation(conversationId, title);
  }

  pinConversation(conversationId: string, pinned: boolean): Promise<OpResult & { conversation?: ConversationSummary }> {
    return this.api.pin_conversation(conversationId, pinned);
  }

  deleteConversation(conversationId: string): Promise<OpResult> {
    return this.api.delete_conversation(conversationId);
  }

  searchConversations(query: string): Promise<ConversationSummary[]> {
    return this.api.search_conversations(query);
  }
}

/**
 * Wait briefly for PyWebView to inject `window.pywebview.api`.
 * Returns the raw API object when running inside PyWebView, or null in a browser.
 */
export function waitForPywebviewApi(timeoutMs = 1500): Promise<RawPywebviewApi | null> {
  if (window.pywebview?.api) return Promise.resolve(window.pywebview.api);
  return new Promise((resolve) => {
    let settled = false;
    const finish = (api: RawPywebviewApi | null) => {
      if (settled) return;
      settled = true;
      window.removeEventListener('pywebviewready', onReady);
      resolve(api);
    };
    const onReady = () => finish(window.pywebview?.api ?? null);
    window.addEventListener('pywebviewready', onReady, { once: true });
    // Poll briefly in case the event fired before our listener attached.
    const poll = window.setInterval(() => {
      if (window.pywebview?.api) {
        window.clearInterval(poll);
        finish(window.pywebview.api);
      }
    }, 25);
    window.setTimeout(() => {
      window.clearInterval(poll);
      finish(window.pywebview?.api ?? null);
    }, timeoutMs);
  });
}
