import type {
  AppearanceResult,
  AppearanceSettings,
  ApprovalMode,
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
  WindowRectInput,
} from '../types';

interface RawPywebviewApi {
  get_initial_state(): Promise<InitialState>;
  send_message(text: string, viaVoice?: boolean): Promise<OpResult>;
  stop_generation(): Promise<OpResult>;
  regenerate_message(messageId?: string): Promise<OpResult>;
  push_to_talk(): Promise<OpResult>;
  speak_text(text: string, messageId?: string | null): Promise<OpResult>;
  stop_speech(): Promise<OpResult>;
  set_voice_enabled?(enabled: boolean): Promise<OpResult & { enabled: boolean }>;
  set_mic_muted(muted: boolean): Promise<OpResult & { muted: boolean }>;
  test_microphone(): Promise<OpResult>;
  set_speaker(name: string): Promise<OpResult>;
  test_voice(): Promise<OpResult>;
  set_placement(placement: Placement): Promise<OpResult>;
  activate_dashboard(): Promise<OpResult>;
  get_service_settings(): Promise<ServiceSettings>;
  save_service_settings(input: ServiceSettingsInput): Promise<OpResult>;
  set_approval_mode(mode: ApprovalMode): Promise<OpResult & { mode?: ApprovalMode }>;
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
  open_external_url?(url: string): Promise<OpResult>;
  window_minimize?(): Promise<OpResult>;
  window_toggle_maximize?(): Promise<OpResult & { maximized?: boolean }>;
  window_close?(): Promise<OpResult>;
  window_set_max_button_rect?(rect: WindowRectInput): Promise<OpResult>;
  resolve_tool_approval?(requestId: string, approved: boolean): Promise<OpResult>;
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

  setVoiceEnabled(enabled: boolean): Promise<OpResult & { enabled: boolean }> {
    if (typeof this.api.set_voice_enabled === 'function') {
      return this.api.set_voice_enabled(enabled);
    }
    return Promise.resolve({ ok: true, enabled, message: enabled ? 'Voice Assistant enabled.' : 'Voice Assistant disabled.' });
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

  setApprovalMode(mode: ApprovalMode): Promise<OpResult & { mode?: ApprovalMode }> {
    return this.api.set_approval_mode(mode);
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

  openExternalUrl(url: string): Promise<OpResult> {
    if (typeof this.api.open_external_url === 'function') {
      return this.api.open_external_url(url);
    }
    window.open(url, '_blank', 'noopener,noreferrer');
    return Promise.resolve({ ok: true, message: 'Opened in external browser.' });
  }

  windowMinimize(): Promise<OpResult> {
    if (typeof this.api.window_minimize === 'function') {
      return this.api.window_minimize();
    }
    return Promise.resolve({ ok: true, message: 'Window minimized.' });
  }

  windowToggleMaximize(): Promise<OpResult & { maximized?: boolean }> {
    if (typeof this.api.window_toggle_maximize === 'function') {
      return this.api.window_toggle_maximize();
    }
    return Promise.resolve({ ok: true, message: 'Window toggled.' });
  }

  windowClose(): Promise<OpResult> {
    if (typeof this.api.window_close === 'function') {
      return this.api.window_close();
    }
    return Promise.resolve({ ok: true, message: 'Closing window.' });
  }

  windowSetMaxButtonRect(rect: WindowRectInput): Promise<OpResult> {
    if (typeof this.api.window_set_max_button_rect === 'function') {
      return this.api.window_set_max_button_rect(rect);
    }
    return Promise.resolve({ ok: true, message: 'Rect updated.' });
  }

  resolveToolApproval(requestId: string, approved: boolean): Promise<OpResult> {
    if (typeof this.api.resolve_tool_approval === 'function') {
      return this.api.resolve_tool_approval(requestId, approved === true);
    }
    return Promise.resolve({ ok: false, message: 'Approval bridge unavailable.' });
  }
}

/**
 * Wait briefly for PyWebView to inject `window.pywebview.api`.
 * Returns the raw API object when running inside PyWebView, or null in a browser.
 */
export function waitForPywebviewApi(timeoutMs = 4000): Promise<RawPywebviewApi | null> {
  const isApiReady = (): boolean =>
    typeof window.pywebview?.api?.get_initial_state === 'function';

  if (isApiReady()) return Promise.resolve(window.pywebview!.api!);
  const inWebViewHost = Boolean(
    window.pywebview ||
      (window as unknown as { chrome?: { webview?: unknown } }).chrome?.webview,
  );
  const effectiveTimeout = inWebViewHost ? timeoutMs : Math.min(timeoutMs, 350);
  return new Promise((resolve) => {
    let settled = false;
    const finish = (api: RawPywebviewApi | null) => {
      if (settled) return;
      settled = true;
      window.removeEventListener('pywebviewready', onReady);
      resolve(api);
    };
    const onReady = () => finish(isApiReady() ? window.pywebview!.api! : null);
    window.addEventListener('pywebviewready', onReady, { once: true });
    // Poll briefly in case the event fired before our listener attached.
    const poll = window.setInterval(() => {
      if (isApiReady()) {
        window.clearInterval(poll);
        finish(window.pywebview!.api!);
      }
    }, 25);
    window.setTimeout(() => {
      window.clearInterval(poll);
      finish(isApiReady() ? window.pywebview!.api! : null);
    }, effectiveTimeout);
  });
}
