import type { AppearanceSettings, ChatMessage, ConversationSummary, Placement, StatusKey } from '../types';
import { DEFAULT_APPEARANCE } from './appearance';

export type ConnectionStatus = 'unknown' | 'testing' | 'connected' | 'error';
export type ViewTab = 'home' | 'chat';

export interface AppState {
  ready: boolean;
  view: ViewTab;
  status: StatusKey;
  micMuted: boolean;
  micBusy: boolean;
  speakers: string[];
  selectedSpeaker: string;
  placement: Placement;
  isGenerating: boolean;
  speakingId: string | null;
  messages: ChatMessage[];
  settingsOpen: boolean;
  connection: ConnectionStatus;
  configured: boolean;
  appearance: AppearanceSettings;
  conversations: ConversationSummary[];
  activeConversationId: string | null;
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
    micMuted: false,
    micBusy: false,
    speakers: ['Windows Default'],
    selectedSpeaker: 'Windows Default',
    placement: 'center',
    isGenerating: false,
    speakingId: null,
    messages: [],
    settingsOpen: false,
    connection: 'unknown',
    configured: true,
    appearance: { ...DEFAULT_APPEARANCE },
    conversations: [],
    activeConversationId: null,
  };
}
