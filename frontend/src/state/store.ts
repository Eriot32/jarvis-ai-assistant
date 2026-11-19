import type { ChatMessage, Mode, Placement, StatusKey } from '../types';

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
  mode: Mode;
  placement: Placement;
  isGenerating: boolean;
  messages: ChatMessage[];
  settingsOpen: boolean;
  connection: ConnectionStatus;
  configured: boolean;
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
    mode: 'Chat',
    placement: 'center',
    isGenerating: false,
    messages: [],
    settingsOpen: false,
    connection: 'unknown',
    configured: true,
  };
}
