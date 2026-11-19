/**
 * Shared UI contract. Mirrors existing Python behaviour (see jarvis/ui/*):
 * - status keys match avatar.set_status() keys
 * - mode matches the Chat/Agent segmented button
 * - placement matches the "Center panel"/"Floating window" dropdown
 */

export type StatusKey =
  | 'IDLE_LISTENING'
  | 'PROCESSING_AUDIO'
  | 'WAKE_TRIGGERED'
  | 'LISTENING_COMMAND'
  | 'MIC_MUTED'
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

export type Mode = 'Chat' | 'Agent';
export type Placement = 'center' | 'floating';
export type Role = 'jarvis' | 'master' | 'system';

export interface ChatMessage {
  id: string;
  role: Role;
  text: string;
  pending?: boolean;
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
  hasApiKey: boolean;
  providers: ProviderOption[];
  dataDir: string;
}

export interface ServiceSettingsInput {
  provider: string;
  model: string;
  endpoint: string;
  /** Only present when the user typed a new key. Empty = keep existing. */
  apiKey?: string;
}

export interface InitialState {
  status: StatusKey;
  micMuted: boolean;
  speakers: string[];
  selectedSpeaker: string;
  mode: Mode;
  placement: Placement;
  messages: ChatMessage[];
  configured: boolean;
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
  | { type: 'message_done'; id: string }
  | { type: 'mic_muted'; muted: boolean }
  | { type: 'placement'; placement: Placement }
  | { type: 'navigate'; view: 'home' | 'chat' }
  | { type: 'toast'; level: 'info' | 'success' | 'error'; text: string };

/** Thin bridge surface. Phase 2 maps each call onto existing Python methods. */
export interface Backend {
  readonly kind: 'mock' | 'pywebview';
  getInitialState(): Promise<InitialState>;
  sendMessage(text: string, mode: Mode): Promise<OpResult>;
  stopGeneration(): Promise<OpResult>;
  pushToTalk(): Promise<OpResult>;
  setMicMuted(muted: boolean): Promise<OpResult & { muted: boolean }>;
  testMicrophone(): Promise<OpResult>;
  setSpeaker(name: string): Promise<OpResult>;
  testVoice(): Promise<OpResult>;
  setMode(mode: Mode): Promise<OpResult>;
  setPlacement(placement: Placement): Promise<OpResult>;
  activateDashboard(): Promise<OpResult>;
  getServiceSettings(): Promise<ServiceSettings>;
  saveServiceSettings(input: ServiceSettingsInput): Promise<OpResult>;
  testConnection(input: ServiceSettingsInput): Promise<OpResult>;
  scanApps(): Promise<OpResult>;
  on(handler: (event: BackendEvent) => void): () => void;
}
