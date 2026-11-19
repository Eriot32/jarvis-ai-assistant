import type {
  Backend,
  BackendEvent,
  InitialState,
  Mode,
  OpResult,
  Placement,
  ServiceSettings,
  ServiceSettingsInput,
} from '../types';

interface RawPywebviewApi {
  get_initial_state(): Promise<InitialState>;
  send_message(text: string, mode: Mode): Promise<OpResult>;
  stop_generation(): Promise<OpResult>;
  push_to_talk(): Promise<OpResult>;
  set_mic_muted(muted: boolean): Promise<OpResult & { muted: boolean }>;
  test_microphone(): Promise<OpResult>;
  set_speaker(name: string): Promise<OpResult>;
  test_voice(): Promise<OpResult>;
  set_mode(mode: Mode): Promise<OpResult>;
  set_placement(placement: Placement): Promise<OpResult>;
  activate_dashboard(): Promise<OpResult>;
  get_service_settings(): Promise<ServiceSettings>;
  save_service_settings(input: ServiceSettingsInput): Promise<OpResult>;
  test_connection(input: ServiceSettingsInput): Promise<OpResult>;
  scan_apps(): Promise<OpResult>;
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

  sendMessage(text: string, mode: Mode): Promise<OpResult> {
    return this.api.send_message(text, mode);
  }

  stopGeneration(): Promise<OpResult> {
    return this.api.stop_generation();
  }

  pushToTalk(): Promise<OpResult> {
    return this.api.push_to_talk();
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

  setMode(mode: Mode): Promise<OpResult> {
    return this.api.set_mode(mode);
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

  testConnection(input: ServiceSettingsInput): Promise<OpResult> {
    return this.api.test_connection(input);
  }

  scanApps(): Promise<OpResult> {
    return this.api.scan_apps();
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
