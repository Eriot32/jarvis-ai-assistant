import type { Backend } from '../types';
import { MockBackend } from './mock-backend';

/**
 * Backend selection. Phase 1 always uses the mock adapter.
 * Phase 2 adds PywebviewBackend, chosen after the `pywebviewready` event.
 * `?mock=1` forces the mock even inside PyWebView (design review).
 */
export async function createBackend(): Promise<Backend> {
  return new MockBackend();
}
