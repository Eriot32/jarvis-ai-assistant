import type {
  Backend,
  BackendEvent,
  ChatMessage,
  InitialState,
  Mode,
  OpResult,
  Placement,
  ServiceSettings,
  ServiceSettingsInput,
  StatusKey,
} from '../types';

const PROVIDERS = [
  { id: 'openai', label: 'OpenAI' },
  { id: 'gemini', label: 'Google Gemini' },
  { id: 'anthropic', label: 'Anthropic Claude' },
  { id: 'groq', label: 'Groq' },
  { id: 'openrouter', label: 'OpenRouter' },
];

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
let seq = 0;
const nextId = () => `m${Date.now().toString(36)}${(seq++).toString(36)}`;

/**
 * Typed stand-in for the Python bridge. Simulates timing and state
 * transitions only; it never touches real audio, keys, or apps.
 */
export class MockBackend implements Backend {
  readonly kind = 'mock' as const;
  private handlers = new Set<(e: BackendEvent) => void>();
  private muted = false;
  private generating = false;
  private cancel = false;
  private settings: ServiceSettings = {
    provider: 'openrouter',
    model: 'nvidia/nemotron-3-ultra-550b-a55b:free',
    endpoint: '',
    hasApiKey: true,
    providers: PROVIDERS,
    dataDir: 'C:\\Users\\Master\\AppData\\Local\\Jarvis\\data',
  };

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
    return this.muted ? 'MIC_MUTED' : 'IDLE_LISTENING';
  }

  async getInitialState(): Promise<InitialState> {
    await wait(120);
    return {
      status: 'IDLE_LISTENING',
      micMuted: this.muted,
      speakers: ['Windows Default', 'Speakers (Realtek Audio)', 'Headphones (USB Audio)'],
      selectedSpeaker: 'Windows Default',
      mode: 'Chat',
      placement: 'center',
      configured: true,
      messages: [{ id: nextId(), role: 'jarvis', text: "Hi, Master. I'm here and ready whenever you are." }],
    };
  }

  async sendMessage(text: string, mode: Mode): Promise<OpResult> {
    const clean = text.trim();
    if (!clean) return { ok: false, message: 'Empty instruction.' };
    if (this.generating) return { ok: false, message: 'A response is already running.' };
    this.generating = true;
    this.cancel = false;
    this.emit({ type: 'message', message: { id: nextId(), role: 'master', text: clean } });
    this.emit({ type: 'generating', active: true });
    this.status(mode === 'Agent' ? 'AGENT_THINKING' : 'PROCESSING_AUDIO');

    const id = nextId();
    const pending: ChatMessage = { id, role: 'jarvis', text: '', pending: true };
    this.emit({ type: 'message', message: pending });
    void this.stream(id, this.fakeReply(clean, mode));
    return { ok: true, message: 'Sent.' };
  }

  private fakeReply(text: string, mode: Mode): string {
    if (/calc|[\d)]\s*[-+*/%]/i.test(text)) {
      return 'Certainly, Master. 450 % 60 is 30, and 60 × 50 is 3,000, so the result is 30 × 3,000 = 90,000.';
    }
    if (mode === 'Agent') {
      return 'On it, Master. I checked the system, opened the requested app, and everything is running smoothly.';
    }
    return `Understood, Master. This is a mock reply to “${text.slice(0, 60)}”. The real agent arrives in Phase 2.`;
  }

  private async stream(id: string, reply: string): Promise<void> {
    await wait(900);
    if (this.cancel) return this.finish(id, true);
    this.status('SPEAKING');
    const words = reply.split(' ');
    let acc = '';
    for (const w of words) {
      if (this.cancel) return this.finish(id, true);
      acc += (acc ? ' ' : '') + w;
      this.emit({ type: 'message_delta', id, text: acc });
      await wait(70 + Math.random() * 60);
    }
    await wait(600);
    this.finish(id, false);
  }

  private finish(id: string, stopped: boolean): void {
    this.emit({ type: 'message_done', id });
    this.generating = false;
    this.emit({ type: 'generating', active: false });
    this.status(stopped ? 'AGENT_STOPPED' : this.restingStatus());
    if (stopped) setTimeout(() => !this.generating && this.status(this.restingStatus()), 1500);
  }

  async stopGeneration(): Promise<OpResult> {
    if (!this.generating) return { ok: false, message: 'Nothing to stop.' };
    this.cancel = true;
    this.status('AGENT_STOPPING');
    return { ok: true, message: 'Stopping.' };
  }

  async pushToTalk(): Promise<OpResult> {
    if (this.muted) return { ok: false, message: 'Microphone is muted.' };
    this.status('LISTENING_COMMAND');
    await wait(2600);
    this.status('PROCESSING_AUDIO');
    await wait(700);
    this.status(this.restingStatus());
    return { ok: true, message: 'No speech detected (mock).' };
  }

  async setMicMuted(muted: boolean): Promise<OpResult & { muted: boolean }> {
    await wait(150);
    this.muted = muted;
    this.emit({ type: 'mic_muted', muted });
    if (!this.generating) this.status(this.restingStatus());
    return { ok: true, message: muted ? 'Microphone muted.' : 'Microphone live.', muted };
  }

  async testMicrophone(): Promise<OpResult> {
    if (this.muted) return { ok: false, message: 'Unmute the microphone first.' };
    this.status('LISTENING_COMMAND');
    await wait(1200);
    this.status(this.restingStatus());
    return { ok: true, message: 'Microphone OK — peak level 62% (mock).' };
  }

  async setSpeaker(name: string): Promise<OpResult> {
    await wait(100);
    return { ok: true, message: `Output set to ${name}.` };
  }

  async testVoice(): Promise<OpResult> {
    this.status('SPEAKING');
    await wait(2200);
    this.status(this.restingStatus());
    return { ok: true, message: 'Voice test played.' };
  }

  async setMode(mode: Mode): Promise<OpResult> {
    return { ok: true, message: `${mode} mode.` };
  }

  async setPlacement(placement: Placement): Promise<OpResult> {
    await wait(100);
    this.emit({ type: 'placement', placement });
    return { ok: true, message: placement === 'floating' ? 'Avatar moved to floating window.' : 'Avatar docked.' };
  }

  async activateDashboard(): Promise<OpResult> {
    await wait(60);
    this.emit({ type: 'navigate', view: 'home' });
    return { ok: true, message: 'Dashboard activated.' };
  }

  async getServiceSettings(): Promise<ServiceSettings> {
    await wait(80);
    return { ...this.settings };
  }

  async saveServiceSettings(input: ServiceSettingsInput): Promise<OpResult> {
    await wait(500);
    if (!input.provider) return { ok: false, message: 'Pick a provider first.' };
    if (!input.model.trim()) return { ok: false, message: 'Model ID is required.' };
    this.settings = {
      ...this.settings,
      provider: input.provider,
      model: input.model.trim(),
      endpoint: input.endpoint.trim(),
      hasApiKey: this.settings.hasApiKey || !!input.apiKey,
    };
    return { ok: true, message: 'Saved. Key stored in Windows Credential Manager.' };
  }

  async testConnection(input: ServiceSettingsInput): Promise<OpResult> {
    await wait(1400);
    if (!input.model.trim()) return { ok: false, message: 'Model ID is required.' };
    return { ok: true, message: `Connected to ${input.provider} (mock).` };
  }

  async scanApps(): Promise<OpResult> {
    await wait(2500);
    return { ok: true, message: 'Indexed 214 apps (mock).' };
  }
}
