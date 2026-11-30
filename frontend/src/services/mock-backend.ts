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
  StatusKey,
  WindowRectInput,
} from '../types';
import { DEFAULT_APPEARANCE, normalizeAppearance } from '../state/appearance';

const APPEARANCE_STORAGE_KEY = 'jarvis.mock.appearance.v1';
const VOICE_STORAGE_KEY = 'jarvis.mock.voice_enabled.v1';
const HISTORY_STORAGE_KEY = 'jarvis.mock.history.v1';

const PROVIDERS = [
  { id: 'openai', label: 'OpenAI' },
  { id: 'gemini', label: 'Google Gemini' },
  { id: 'groq', label: 'Groq' },
  { id: 'openrouter', label: 'OpenRouter' },
];

const LANGUAGES = [
  { id: 'auto', label: 'Auto (follow my message)' },
  { id: 'id', label: 'Indonesian' },
  { id: 'en', label: 'English' },
];

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
let seq = 0;
const nextId = () => `m${Date.now().toString(36)}${(seq++).toString(36)}`;

function deriveTitle(text: string): string {
  const clean = text.replace(/\s+/g, ' ').trim();
  if (!clean) return 'New conversation';
  return clean.length <= 48 ? clean : `${clean.slice(0, 47).trimEnd()}…`;
}

/**
 * Typed stand-in for the Python bridge. Simulates timing, state transitions,
 * and localStorage-persisted chat history for browser dev & visual QA.
 */
export class MockBackend implements Backend {
  readonly kind = 'mock' as const;
  private handlers = new Set<(e: BackendEvent) => void>();
  private voiceEnabled = true;
  private muted = false;
  private generating = false;
  private cancel = false;
  private speechTimer: ReturnType<typeof setTimeout> | null = null;
  private windowMaximized = false;
  private activeConversationId: string | null = null;
  private conversations: ConversationDetail[] = [];
  private settings: ServiceSettings = {
    provider: 'openrouter',
    model: 'nvidia/nemotron-3-ultra-550b-a55b:free',
    endpoint: '',
    language: 'auto',
    languages: LANGUAGES,
    hasApiKey: true,
    providers: PROVIDERS,
    dataDir: 'C:\\Users\\Master\\AppData\\Local\\Jarvis\\data',
    searchKeys: {
      tavily: { set: false, source: '' },
      serper: { set: false, source: '' },
    },
    approvalMode: 'ask',
  };

  constructor() {
    this.conversations = this.loadHistory();
    try {
      const savedVoice = localStorage.getItem(VOICE_STORAGE_KEY);
      if (savedVoice === 'false') this.voiceEnabled = false;
    } catch {
      // ignore storage errors
    }
  }

  on(handler: (e: BackendEvent) => void): () => void {
    this.handlers.add(handler);
    return () => this.handlers.delete(handler);
  }

  private emit(e: BackendEvent): void {
    for (const h of this.handlers) h(e);
  }

  private status(s: StatusKey): void {
    this.emit({ type: 'status', status: s });
  }

  private restingStatus(): StatusKey {
    if (!this.voiceEnabled) return 'VOICE_OFF';
    return this.muted ? 'MIC_MUTED' : 'IDLE_LISTENING';
  }

  private defaultGreeting(): ChatMessage[] {
    return [{ id: nextId(), role: 'jarvis', text: "Hi, Master. I'm here and ready whenever you are." }];
  }

  private loadHistory(): ConversationDetail[] {
    try {
      const raw = localStorage.getItem(HISTORY_STORAGE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (Array.isArray(parsed)) return parsed;
      }
    } catch {
      // ignore storage errors
    }
    return [];
  }

  private saveHistory(): void {
    try {
      localStorage.setItem(HISTORY_STORAGE_KEY, JSON.stringify(this.conversations));
    } catch {
      // ignore storage errors
    }
  }

  private toSummary(c: ConversationDetail, matchExcerpt?: string): ConversationSummary {
    const last = c.messages[c.messages.length - 1];
    return {
      id: c.id,
      title: c.title,
      createdAt: c.createdAt,
      updatedAt: c.updatedAt,
      lastMessageAt: c.lastMessageAt,
      isPinned: c.isPinned,
      isArchived: c.isArchived,
      mode: c.mode,
      messageCount: c.messages.length,
      preview: last?.text ?? '',
      ...(matchExcerpt !== undefined ? { matchExcerpt } : {}),
    };
  }

  private sortedSummaries(): ConversationSummary[] {
    return [...this.conversations]
      .sort((a, b) => {
        if (a.isPinned !== b.isPinned) return a.isPinned ? -1 : 1;
        return (b.lastMessageAt || b.updatedAt).localeCompare(a.lastMessageAt || a.updatedAt);
      })
      .map((c) => this.toSummary(c));
  }

  private emitConversations(): void {
    this.emit({
      type: 'conversations',
      conversations: this.sortedSummaries(),
      activeConversationId: this.activeConversationId,
    });
  }

  async getInitialState(): Promise<InitialState> {
    await wait(80);
    return {
      status: this.restingStatus(),
      voiceEnabled: this.voiceEnabled,
      micMuted: this.muted,
      speakers: ['Windows Default', 'Speakers (Realtek Audio)', 'Headphones (USB Audio)'],
      selectedSpeaker: 'Windows Default',
      placement: 'center',
      configured: true,
      messages: this.defaultGreeting(),
      appearance: this.loadSavedAppearance(),
      conversations: this.sortedSummaries(),
      activeConversationId: this.activeConversationId,
      windowMaximized: this.windowMaximized,
    };
  }

  async sendMessage(text: string, _viaVoice = false): Promise<OpResult> {
    const clean = text.trim();
    if (!clean) return { ok: false, message: 'Empty instruction.' };
    if (this.generating) return { ok: false, message: 'A response is already running.' };
    this.generating = true;
    this.cancel = false;

    const now = new Date().toISOString();
    let conv = this.conversations.find((c) => c.id === this.activeConversationId);
    if (!conv) {
      conv = {
        id: `conv_${nextId()}`,
        title: deriveTitle(clean),
        createdAt: now,
        updatedAt: now,
        lastMessageAt: now,
        isPinned: false,
        messageCount: 0,
        preview: clean,
        messages: [],
      };
      this.conversations.unshift(conv);
      this.activeConversationId = conv.id;
    } else if (conv.title === 'New conversation') {
      conv.title = deriveTitle(clean);
    }

    const userMsg: ChatMessage = { id: nextId(), role: 'master', text: clean, status: 'complete', createdAt: now };
    conv.messages.push(userMsg);
    conv.updatedAt = now;
    conv.lastMessageAt = now;
    this.saveHistory();

    this.emit({ type: 'message', message: userMsg });
    this.emit({ type: 'generating', active: true });
    this.status('AGENT_THINKING');

    const id = nextId();
    const pending: ChatMessage = { id, role: 'jarvis', text: '', pending: true, status: 'streaming', createdAt: now };
    conv.messages.push(pending);
    this.saveHistory();
    this.emit({ type: 'message', message: pending });
    this.emitConversations();

    void this.stream(conv.id, id, this.fakeReply(clean));
    return { ok: true, message: 'Sent.' };
  }

  private fakeReply(prompt: string): string {
    if (/code|typescript|snippet|hello|markdown/i.test(prompt)) {
      return `## TypeScript Overview\nHere is a reference link to [MDN Web Docs](https://developer.mozilla.org) and a quick snippet:\n\`\`\`ts\nconst greet = (name: string) => \`Hello, \${name}!\`;\nconsole.log(greet('Master'));\n\`\`\``;
    }
    return `Right away, Master. I received "${prompt.slice(0, 80)}" and saved it to your local conversation history.`;
  }

  private async stream(convId: string, id: string, full: string): Promise<void> {
    await wait(320);
    if (this.cancel) return;
    this.status('SPEAKING');
    let acc = '';
    for (const word of full.split(' ')) {
      if (this.cancel) return;
      acc += (acc ? ' ' : '') + word;
      const conv = this.conversations.find((c) => c.id === convId);
      const msg = conv?.messages.find((m) => m.id === id);
      if (msg) msg.text = acc;
      if (this.activeConversationId === convId) {
        this.emit({ type: 'message_delta', id, text: acc });
      }
      await wait(32);
    }
    const conv = this.conversations.find((c) => c.id === convId);
    const msg = conv?.messages.find((m) => m.id === id);
    if (msg) {
      msg.text = acc;
      msg.pending = false;
      msg.status = 'complete';
    }
    if (conv) {
      conv.updatedAt = new Date().toISOString();
      conv.lastMessageAt = conv.updatedAt;
    }
    this.saveHistory();
    if (this.activeConversationId === convId) {
      this.emit({ type: 'message_done', id });
    }
    this.generating = false;
    this.emit({ type: 'generating', active: false });
    this.emitConversations();
    await wait(450);
    if (!this.generating) this.status(this.restingStatus());
  }

  async stopGeneration(): Promise<OpResult> {
    if (!this.generating) return { ok: false, message: 'Nothing to stop.' };
    this.cancel = true;
    this.generating = false;
    this.status('AGENT_STOPPED');
    this.emit({ type: 'generating', active: false });
    const conv = this.conversations.find((c) => c.id === this.activeConversationId);
    if (conv) {
      for (const m of conv.messages) {
        if (m.pending) {
          m.pending = false;
          m.status = 'interrupted';
          this.emit({ type: 'message_done', id: m.id });
        }
      }
      const stopMsg: ChatMessage = { id: nextId(), role: 'jarvis', text: 'Task stopped, Master.', status: 'interrupted' };
      conv.messages.push(stopMsg);
      this.saveHistory();
      this.emit({ type: 'message', message: stopMsg });
    }
    this.emitConversations();
    await wait(300);
    this.status(this.restingStatus());
    return { ok: true, message: 'Stopped.' };
  }

  async regenerateMessage(messageId?: string): Promise<OpResult> {
    if (this.generating) return { ok: false, message: 'Wait for this reply to finish first.' };
    const conv = this.conversations.find((c) => c.id === this.activeConversationId);
    if (!conv) return { ok: false, message: 'Nothing to regenerate.' };
    const target = messageId
      ? conv.messages.findIndex((m) => m.id === messageId)
      : conv.messages.length - 1;
    if (target < 0) return { ok: false, message: 'That message is no longer here.' };
    let index = target;
    while (index >= 0 && conv.messages[index].role !== 'master') index -= 1;
    if (index < 0) return { ok: false, message: 'Nothing to regenerate.' };
    const prompt = conv.messages[index].text;
    conv.messages = conv.messages.slice(0, index);
    this.saveHistory();
    this.emit({
      type: 'conversation_loaded',
      conversationId: conv.id,
      messages: conv.messages,
      view: 'chat',
    });
    return this.sendMessage(prompt);
  }

  async createConversation(): Promise<OpResult & { conversationId?: string | null; messages?: ChatMessage[] }> {
    if (this.generating) await this.stopGeneration();
    this.activeConversationId = null;
    const greeting = this.defaultGreeting();
    this.emit({ type: 'conversation_loaded', conversationId: null, messages: greeting, view: 'home' });
    this.emitConversations();
    return { ok: true, message: 'New conversation.', conversationId: null, messages: greeting };
  }

  async listConversations(query?: string): Promise<ConversationSummary[]> {
    if (query && query.trim()) return this.searchConversations(query);
    return this.sortedSummaries();
  }

  async searchConversations(query: string): Promise<ConversationSummary[]> {
    const q = query.trim().toLowerCase();
    if (!q) return this.sortedSummaries();
    const out: ConversationSummary[] = [];
    for (const c of this.conversations) {
      const titleHit = c.title.toLowerCase().includes(q);
      const msgHit = [...c.messages].reverse().find((m) => m.text.toLowerCase().includes(q));
      if (titleHit || msgHit) {
        out.push(this.toSummary(c, msgHit ? msgHit.text.slice(0, 72) : undefined));
      }
    }
    return out;
  }

  async getConversation(conversationId: string): Promise<OpResult & { conversation?: ConversationDetail }> {
    const conv = this.conversations.find((c) => c.id === conversationId);
    if (!conv) return { ok: false, message: 'Conversation not found.' };
    if (this.generating) await this.stopGeneration();
    this.activeConversationId = conv.id;
    const msgs = conv.messages.map((m) => ({ ...m }));
    this.emit({
      type: 'conversation_loaded',
      conversationId: conv.id,
      messages: msgs,
      view: msgs.length ? 'chat' : 'home',
    });
    this.emitConversations();
    return { ok: true, message: 'Loaded.', conversation: { ...conv, messages: msgs } };
  }

  async renameConversation(
    conversationId: string,
    title: string,
  ): Promise<OpResult & { conversation?: ConversationSummary }> {
    const conv = this.conversations.find((c) => c.id === conversationId);
    if (!conv) return { ok: false, message: 'Conversation not found.' };
    conv.title = deriveTitle(title);
    conv.updatedAt = new Date().toISOString();
    this.saveHistory();
    this.emitConversations();
    return { ok: true, message: 'Renamed.', conversation: this.toSummary(conv) };
  }

  async pinConversation(
    conversationId: string,
    pinned: boolean,
  ): Promise<OpResult & { conversation?: ConversationSummary }> {
    const conv = this.conversations.find((c) => c.id === conversationId);
    if (!conv) return { ok: false, message: 'Conversation not found.' };
    conv.isPinned = pinned;
    conv.updatedAt = new Date().toISOString();
    this.saveHistory();
    this.emitConversations();
    return { ok: true, message: pinned ? 'Pinned.' : 'Unpinned.', conversation: this.toSummary(conv) };
  }

  async deleteConversation(conversationId: string): Promise<OpResult> {
    const idx = this.conversations.findIndex((c) => c.id === conversationId);
    if (idx < 0) return { ok: false, message: 'Conversation not found.' };
    const wasActive = this.activeConversationId === conversationId;
    if (wasActive && this.generating) await this.stopGeneration();
    this.conversations.splice(idx, 1);
    this.saveHistory();
    if (wasActive) {
      this.activeConversationId = null;
      this.emit({ type: 'conversation_loaded', conversationId: null, messages: this.defaultGreeting(), view: 'home' });
    }
    this.emitConversations();
    return { ok: true, message: 'Deleted.' };
  }

  async pushToTalk(): Promise<OpResult> {
    if (!this.voiceEnabled) return { ok: false, message: 'Voice Assistant is turned off.' };
    if (this.generating) return { ok: false, message: 'Busy, Master.' };
    this.status('LISTENING_COMMAND');
    await wait(1400);
    this.status(this.restingStatus());
    return { ok: true, message: 'No speech detected (mock).' };
  }

  async setVoiceEnabled(enabled: boolean): Promise<OpResult & { enabled: boolean }> {
    await wait(80);
    this.voiceEnabled = Boolean(enabled);
    try {
      localStorage.setItem(VOICE_STORAGE_KEY, String(this.voiceEnabled));
    } catch {
      // ignore storage errors
    }
    this.emit({ type: 'voice_enabled', enabled: this.voiceEnabled });
    if (!this.generating) this.status(this.restingStatus());
    return {
      ok: true,
      enabled: this.voiceEnabled,
      message: this.voiceEnabled ? 'Voice Assistant enabled.' : 'Voice Assistant disabled.',
    };
  }

  async setMicMuted(muted: boolean): Promise<OpResult & { muted: boolean }> {
    await wait(120);
    this.muted = muted;
    this.emit({ type: 'mic_muted', muted });
    if (!this.generating) this.status(this.restingStatus());
    return { ok: true, message: muted ? 'Microphone muted.' : 'Microphone live.', muted };
  }

  async speakText(_text: string, messageId?: string | null): Promise<OpResult> {
    if (this.speechTimer) clearTimeout(this.speechTimer);
    const id = messageId ?? null;
    this.emit({ type: 'speech', id, active: true });
    this.speechTimer = setTimeout(() => {
      this.speechTimer = null;
      this.emit({ type: 'speech', id, active: false });
    }, 2500);
    return { ok: true, message: 'Speaking.' };
  }

  async stopSpeech(): Promise<OpResult> {
    if (this.speechTimer) clearTimeout(this.speechTimer);
    this.speechTimer = null;
    this.emit({ type: 'speech', id: null, active: false });
    return { ok: true, message: 'Speech stopped.' };
  }

  async testMicrophone(): Promise<OpResult> {
    if (this.muted) return { ok: false, message: 'Unmute the microphone first.' };
    this.status('LISTENING_COMMAND');
    await wait(1000);
    this.status(this.restingStatus());
    return { ok: true, message: 'Microphone OK — peak level 62% (mock).' };
  }

  async setSpeaker(name: string): Promise<OpResult> {
    await wait(80);
    return { ok: true, message: `Output set to ${name}.` };
  }

  async testVoice(): Promise<OpResult> {
    this.status('SPEAKING');
    await wait(1800);
    this.status(this.restingStatus());
    return { ok: true, message: 'Voice test played.' };
  }

  async setPlacement(placement: Placement): Promise<OpResult> {
    await wait(80);
    this.emit({ type: 'placement', placement });
    return { ok: true, message: placement === 'floating' ? 'Avatar moved to floating window.' : 'Avatar docked.' };
  }

  async activateDashboard(): Promise<OpResult> {
    await wait(50);
    this.emit({ type: 'navigate', view: 'home' });
    return { ok: true, message: 'Dashboard activated.' };
  }

  async getServiceSettings(): Promise<ServiceSettings> {
    await wait(60);
    return { ...this.settings, approvalMode: this.approvalMode };
  }

  async saveServiceSettings(input: ServiceSettingsInput): Promise<OpResult> {
    await wait(400);
    if (!input.provider) return { ok: false, message: 'Pick a provider first.' };
    if (!input.model.trim()) return { ok: false, message: 'Model ID is required.' };
    this.settings = {
      ...this.settings,
      provider: input.provider,
      model: input.model.trim(),
      endpoint: input.endpoint.trim(),
      language: input.language || this.settings.language || 'auto',
      hasApiKey: this.settings.hasApiKey || !!input.apiKey,
    };
    return { ok: true, message: 'Saved. Key stored in Windows Credential Manager.' };
  }

  async saveLanguage(language: string): Promise<OpResult & { language?: string }> {
    await wait(60);
    const valid = LANGUAGES.some((l) => l.id === language) ? language : 'auto';
    this.settings = { ...this.settings, language: valid };
    return { ok: true, message: 'Language saved.', language: valid };
  }

  async testConnection(input: ServiceSettingsInput): Promise<OpResult> {
    await wait(900);
    if (!input.model.trim()) return { ok: false, message: 'Model ID is required.' };
    return { ok: true, message: `Connected to ${input.provider} (mock).` };
  }

  async saveSearchKeys(
    keys: Partial<Record<SearchProviderId, string | null>>,
  ): Promise<OpResult & { searchKeys?: Record<SearchProviderId, SearchKeyStatus> }> {
    await wait(120);
    const next = { ...this.settings.searchKeys };
    for (const provider of ['tavily', 'serper'] as SearchProviderId[]) {
      if (!(provider in keys)) continue;
      const value = keys[provider];
      next[provider] = value === null ? { set: false, source: '' } : { set: true, source: 'keyring' };
    }
    this.settings = { ...this.settings, searchKeys: next };
    return { ok: true, message: 'Search key saved (mock).', searchKeys: next };
  }

  async testSearchKey(
    provider: SearchProviderId,
  ): Promise<OpResult & { state?: 'valid' | 'invalid' | 'quota' | 'network' }> {
    await wait(700);
    if (!this.settings.searchKeys[provider]?.set) {
      return { ok: false, state: 'invalid', message: `No ${provider} key is set yet.` };
    }
    return { ok: true, state: 'valid', message: `${provider} key works (mock).` };
  }

  async scanApps(): Promise<OpResult> {
    await wait(1500);
    return { ok: true, message: 'Indexed 214 apps (mock).' };
  }

  private loadSavedAppearance(): AppearanceSettings {
    try {
      const raw = localStorage.getItem(APPEARANCE_STORAGE_KEY);
      if (raw) return normalizeAppearance(JSON.parse(raw));
    } catch {
      // ignore storage errors
    }
    return { ...DEFAULT_APPEARANCE };
  }

  private approvalMode: ApprovalMode = 'ask';

  async setApprovalMode(mode: ApprovalMode): Promise<OpResult & { mode?: ApprovalMode }> {
    this.approvalMode = mode;
    return { ok: true, message: 'Approval mode updated.', mode };
  }

  async getAppearance(): Promise<AppearanceSettings> {
    return this.loadSavedAppearance();
  }

  async previewAppearance(input: AppearanceSettings): Promise<AppearanceResult> {
    return { ok: true, message: 'Preview updated.', appearance: normalizeAppearance(input), nativeBackdrop: false };
  }

  async saveAppearance(input: AppearanceSettings): Promise<AppearanceResult> {
    const clean = normalizeAppearance(input);
    try {
      localStorage.setItem(APPEARANCE_STORAGE_KEY, JSON.stringify(clean));
    } catch {
      // ignore storage errors
    }
    return { ok: true, message: 'Appearance saved.', appearance: clean, nativeBackdrop: false };
  }

  async resetAppearance(): Promise<AppearanceResult> {
    return this.saveAppearance({ ...DEFAULT_APPEARANCE });
  }

  async openExternalUrl(url: string): Promise<OpResult> {
    window.open(url, '_blank', 'noopener,noreferrer');
    return { ok: true, message: 'Opened in external browser.' };
  }

  async windowMinimize(): Promise<OpResult> {
    return { ok: true, message: 'Window minimized (mock).' };
  }

  async windowToggleMaximize(): Promise<OpResult & { maximized?: boolean }> {
    this.windowMaximized = !this.windowMaximized;
    this.emit({ type: 'window_state', maximized: this.windowMaximized });
    return {
      ok: true,
      maximized: this.windowMaximized,
      message: this.windowMaximized ? 'Window maximized.' : 'Window restored.',
    };
  }

  async windowClose(): Promise<OpResult> {
    return { ok: true, message: 'Window close requested (mock).' };
  }

  async windowSetMaxButtonRect(_rect: WindowRectInput): Promise<OpResult> {
    return { ok: true, message: 'Maximize button rect updated (mock).' };
  }

  async resolveToolApproval(requestId: string, approved: boolean): Promise<OpResult> {
    this.emit({
      type: 'approval_resolved',
      requestId,
      approved: approved === true,
      decision: approved === true ? 'approved' : 'denied',
      reason: approved === true ? 'Approved by user.' : 'Denied by user.',
    });
    return { ok: true, message: approved === true ? 'Operation approved (mock).' : 'Operation denied (mock).' };
  }
}
