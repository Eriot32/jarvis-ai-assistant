/**
 * Shared UI contract. Mirrors existing Python behaviour (see jarvis/ui/*):
 * - status keys match avatar.set_status() keys
 * - placement matches the "Center panel"/"Floating window" dropdown
 */

export type StatusKey =
  | 'IDLE_LISTENING'
  | 'PROCESSING_AUDIO'
  | 'WAKE_TRIGGERED'
  | 'LISTENING_COMMAND'
  | 'MIC_MUTED'
  | 'VOICE_OFF'
  | 'SPEAKING'
  | 'AGENT_THINKING'
  | 'AGENT_WAITING_MODEL'
  | 'AGENT_STOPPING'
  | 'AGENT_STOPPED'
  | 'AGENT_COMPLETE'
  | 'AGENT_FAILED'
  | 'AGENT_ITERATION_LIMIT'
  | 'AGENT_LOOP_DETECTED'
  | 'OFFLINE'
  | `EXECUTING: ${string}`;

/** Visual family a status maps to; drives ring colour and motion. */
export type VisualState = 'idle' | 'listening' | 'thinking' | 'speaking' | 'muted' | 'error';

export type Placement = 'center' | 'floating';
export type Role = 'jarvis' | 'master' | 'system';
export type BackgroundMode = 'solid' | 'frosted' | 'transparent';
export type MotionPreference = 'full' | 'reduced' | 'minimal';

export interface AppearanceSettings {
  mode: BackgroundMode;
  opacity: number;
  blur: number;
  ambientGlow: boolean;
  glassBorder: boolean;
  gradientIntensity: number;
  motion: MotionPreference;
  dashboardAvatarSize: number;
  floatingCompanionSize: number;
}

export interface AppearanceResult extends OpResult {
  appearance: AppearanceSettings;
  nativeBackdrop?: boolean;
}

export interface ChatMessage {
  id: string;
  role: Role;
  text: string;
  pending?: boolean;
  status?: 'complete' | 'streaming' | 'interrupted' | 'failed';
  createdAt?: string;
  /** Display-only reasoning text. Never persisted, never sent back to the model. */
  thinking?: string;
  /** True once the answer has started, so the block can stop showing a live caret. */
  thinkingDone?: boolean;
  /** Rough token estimate for the collapsed header label. */
  thinkingTokens?: number | null;
}

export interface ConversationSummary {
  id: string;
  title: string;
  createdAt: string;
  updatedAt: string;
  lastMessageAt?: string | null;
  isPinned: boolean;
  isArchived?: boolean;
  mode?: string;
  messageCount: number;
  preview: string;
  matchExcerpt?: string;
}

export interface ConversationDetail extends ConversationSummary {
  messages: ChatMessage[];
}

export interface ProviderOption {
  id: string;
  label: string;
  hasKey?: boolean;
}

/** Non-secret settings. The stored API key is never sent to the UI. */
export interface ServiceSettings {
  provider: string;
  model: string;
  endpoint: string;
  language: string;
  languages: Array<{ id: string; label: string }>;
  hasApiKey: boolean;
  providers: ProviderOption[];
  dataDir: string;
  /** Presence and origin only — key material never leaves the backend. */
  searchKeys: Record<SearchProviderId, SearchKeyStatus>;
  approvalMode: ApprovalMode;
}

export type SearchProviderId = 'tavily' | 'serper';

/** Tier-2 (privileged or destructive) tool approval policy. */
export type ApprovalMode = 'ask' | 'allow' | 'deny';

export type SearchKeySource = 'env' | 'keyring' | 'config' | '';

export interface SearchKeyStatus {
  set: boolean;
  source: SearchKeySource;
}

export interface ServiceSettingsInput {
  provider: string;
  model: string;
  endpoint: string;
  language: string;
  /** Only present when the user typed a new key. Empty = keep existing. */
  apiKey?: string;
}

export interface ToolApprovalRequest {
  requestId: string;
  toolName: string;
  arguments: Record<string, unknown>;
  tier: string;
  impact: string;
  timeoutSeconds: number;
  createdAt: number;
  conversationId?: string | null;
}

export interface InitialState {
  status: StatusKey;
  voiceEnabled?: boolean;
  micMuted: boolean;
  speakers: string[];
  selectedSpeaker: string;
  placement: Placement;
  messages: ChatMessage[];
  configured: boolean;
  appearance?: AppearanceSettings;
  conversations?: ConversationSummary[];
  activeConversationId?: string | null;
  windowMaximized?: boolean;
  pendingApproval?: ToolApprovalRequest | null;
}

export interface WindowRectInput {
  left: number;
  top: number;
  right: number;
  bottom: number;
  dpr?: number;
}

export interface OpResult {
  ok: boolean;
  message: string;
}

export interface AudioFrame {
  source: 'mic' | 'tts';
  /** Normalised 0..1 band magnitudes, low -> high frequency. */
  bands: number[];
}

export type BackendEvent =
  | { type: 'status'; status: StatusKey }
  | { type: 'generating'; active: boolean }
  | { type: 'message'; message: ChatMessage }
  | { type: 'message_delta'; id: string; text: string }
  | { type: 'message_thinking'; id: string; text: string; done: boolean; tokens?: number | null }
  | { type: 'message_done'; id: string }
  | { type: 'speech'; id: string | null; active: boolean }
  | { type: 'mic_muted'; muted: boolean }
  | { type: 'voice_enabled'; enabled: boolean }
  | { type: 'appearance'; appearance: AppearanceSettings }
  | { type: 'placement'; placement: Placement }
  | { type: 'navigate'; view: 'home' | 'chat' }
  | { type: 'conversations'; conversations: ConversationSummary[]; activeConversationId: string | null }
  | { type: 'conversation_loaded'; conversationId: string | null; messages: ChatMessage[]; view: 'home' | 'chat' }
  | { type: 'window_state'; maximized?: boolean; maxHover?: boolean }
  | { type: 'approval_request'; request: ToolApprovalRequest }
  | { type: 'approval_resolved'; requestId: string; approved: boolean; decision: string; reason: string }
  | { type: 'toast'; level: 'info' | 'success' | 'error'; text: string };

/** Thin bridge surface. Phase 2 maps each call onto existing Python methods. */
export interface Backend {
  readonly kind: 'mock' | 'pywebview';
  getInitialState(): Promise<InitialState>;
  sendMessage(text: string, viaVoice?: boolean): Promise<OpResult>;
  stopGeneration(): Promise<OpResult>;
  /** Re-run the instruction behind one reply and drop what followed it. */
  regenerateMessage(messageId?: string): Promise<OpResult>;
  pushToTalk(): Promise<OpResult>;
  /** Speak a completed reply on demand, stopping whatever was playing. */
  speakText(text: string, messageId?: string | null): Promise<OpResult>;
  stopSpeech(): Promise<OpResult>;
  setVoiceEnabled(enabled: boolean): Promise<OpResult & { enabled: boolean }>;
  setMicMuted(muted: boolean): Promise<OpResult & { muted: boolean }>;
  testMicrophone(): Promise<OpResult>;
  setSpeaker(name: string): Promise<OpResult>;
  testVoice(): Promise<OpResult>;
  setPlacement(placement: Placement): Promise<OpResult>;
  activateDashboard(): Promise<OpResult>;
  getServiceSettings(): Promise<ServiceSettings>;
  saveServiceSettings(input: ServiceSettingsInput): Promise<OpResult>;
  saveLanguage(language: string): Promise<OpResult & { language?: string }>;
  /** `null` removes a stored key; an omitted provider is left unchanged. */
  saveSearchKeys(
    keys: Partial<Record<SearchProviderId, string | null>>,
  ): Promise<OpResult & { searchKeys?: Record<SearchProviderId, SearchKeyStatus> }>;
  setApprovalMode(mode: ApprovalMode): Promise<OpResult & { mode?: ApprovalMode }>;
  testSearchKey(
    provider: SearchProviderId,
  ): Promise<OpResult & { state?: 'valid' | 'invalid' | 'quota' | 'network' }>;
  testConnection(input: ServiceSettingsInput): Promise<OpResult>;
  scanApps(): Promise<OpResult>;
  getAppearance(): Promise<AppearanceSettings>;
  previewAppearance(input: AppearanceSettings): Promise<AppearanceResult>;
  saveAppearance(input: AppearanceSettings): Promise<AppearanceResult>;
  resetAppearance(): Promise<AppearanceResult>;
  createConversation(): Promise<OpResult & { conversationId?: string | null; messages?: ChatMessage[] }>;
  listConversations(query?: string): Promise<ConversationSummary[]>;
  getConversation(conversationId: string): Promise<OpResult & { conversation?: ConversationDetail }>;
  renameConversation(conversationId: string, title: string): Promise<OpResult & { conversation?: ConversationSummary }>;
  pinConversation(conversationId: string, pinned: boolean): Promise<OpResult & { conversation?: ConversationSummary }>;
  deleteConversation(conversationId: string): Promise<OpResult>;
  searchConversations(query: string): Promise<ConversationSummary[]>;
  openExternalUrl?(url: string): Promise<OpResult>;
  windowMinimize(): Promise<OpResult>;
  windowToggleMaximize(): Promise<OpResult & { maximized?: boolean }>;
  windowClose(): Promise<OpResult>;
  windowSetMaxButtonRect(rect: WindowRectInput): Promise<OpResult>;
  resolveToolApproval(requestId: string, approved: boolean): Promise<OpResult>;
  on(handler: (event: BackendEvent) => void): () => void;
}
