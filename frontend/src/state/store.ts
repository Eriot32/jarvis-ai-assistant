import type {
  AppearanceSettings,
  ChatMessage,
  ConversationSummary,
  ExecutionMode,
  Placement,
  StatusKey,
  ToolApprovalRequest,
} from '../types';
import { DEFAULT_APPEARANCE } from './appearance';

export type ConnectionStatus = 'unknown' | 'testing' | 'connected' | 'error';
export type ViewTab = 'home' | 'chat';

export interface AppState {
  ready: boolean;
  view: ViewTab;
  status: StatusKey;
  voiceEnabled: boolean;
  micMuted: boolean;
  micBusy: boolean;
  speakers: string[];
  selectedSpeaker: string;
  placement: Placement;
  mode: ExecutionMode;
  isGenerating: boolean;
  messages: ChatMessage[];
  settingsOpen: boolean;
  connection: ConnectionStatus;
  configured: boolean;
  appearance: AppearanceSettings;
  conversations: ConversationSummary[];
  activeConversationId: string | null;
  windowMaximized: boolean;
  windowMaxHovered: boolean;
  pendingApproval: ToolApprovalRequest | null;
}

type Listener = (state: AppState, prev: AppState) => void;

/** Minimal observable store. Backend-confirmed values are the source of truth. */
export class Store {
  private state: AppState;
  private listeners = new Set<Listener>();

  constructor(initial: AppState) {
    this.state = initial;
  }

  get(): AppState {
    return this.state;
  }

  set(patch: Partial<AppState>): void {
    const prev = this.state;
    this.state = { ...prev, ...patch };
    for (const l of this.listeners) l(this.state, prev);
  }

  subscribe(l: Listener): () => void {
    this.listeners.add(l);
    l(this.state, this.state);
    return () => this.listeners.delete(l);
  }
}

export function initialAppState(): AppState {
  return {
    ready: false,
    view: 'home',
    status: 'IDLE_LISTENING',
    voiceEnabled: true,
    micMuted: false,
    micBusy: false,
    speakers: ['Windows Default'],
    selectedSpeaker: 'Windows Default',
    placement: 'center',
    mode: 'agent',
    isGenerating: false,
    messages: [],
    settingsOpen: false,
    connection: 'unknown',
    configured: true,
    appearance: { ...DEFAULT_APPEARANCE },
    conversations: [],
    activeConversationId: null,
    windowMaximized: false,
    windowMaxHovered: false,
    pendingApproval: null,
  };
}
