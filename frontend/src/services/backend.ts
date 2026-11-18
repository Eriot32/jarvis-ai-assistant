import type { Backend } from '../types';
import { MockBackend } from './mock-backend';
import { PywebviewBackend, waitForPywebviewApi } from './pywebview-backend';

/**
 * Backend selection:
 * - `?mock=1` or `?demo=1` forces the mock adapter (for browser dev / design review).
 * - Inside PyWebView (`pywebviewready`), uses PywebviewBackend.
 * - Fallback in a regular browser tab: MockBackend.
 */
export async function createBackend(): Promise<Backend> {
  const params = new URLSearchParams(location.search);
  if (params.has('mock') || params.has('demo')) {
    return new MockBackend();
  }
  const api = await waitForPywebviewApi();
  if (api) {
    return new PywebviewBackend(api);
  }
  return new MockBackend();
}
