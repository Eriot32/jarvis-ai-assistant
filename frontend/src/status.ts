import type { StatusKey, VisualState } from './types';

export interface StatusInfo {
  label: string;
  visual: VisualState;
}

/** Labels match the legacy avatar badge so the voice/wording stays familiar. */
export const STATUS: Record<string, StatusInfo> = {
  IDLE_LISTENING: { label: 'Here with you', visual: 'idle' },
  PROCESSING_AUDIO: { label: 'Processing', visual: 'thinking' },
  WAKE_TRIGGERED: { label: 'Ready', visual: 'listening' },
  LISTENING_COMMAND: { label: 'Listening', visual: 'listening' },
  MIC_MUTED: { label: 'Mic muted', visual: 'muted' },
  VOICE_OFF: { label: 'Voice off', visual: 'muted' },
  SPEAKING: { label: 'Speaking to Master', visual: 'speaking' },
  AGENT_THINKING: { label: 'Thinking', visual: 'thinking' },
  AGENT_WAITING_MODEL: { label: 'Waiting for model', visual: 'thinking' },
  AGENT_STOPPING: { label: 'Stopping', visual: 'thinking' },
  AGENT_STOPPED: { label: 'Task stopped', visual: 'idle' },
  AGENT_COMPLETE: { label: 'Task complete', visual: 'idle' },
  AGENT_FAILED: { label: 'Task failed', visual: 'error' },
  AGENT_ITERATION_LIMIT: { label: 'Iteration limit', visual: 'error' },
  AGENT_LOOP_DETECTED: { label: 'Loop stopped', visual: 'error' },
  OFFLINE: { label: 'Offline', visual: 'error' },
};

export function statusInfo(key: StatusKey): StatusInfo {
  if (key in STATUS) return STATUS[key];
  const raw = String(key);
  if (raw.startsWith('EXECUTING:')) {
    return { label: `Executing ${raw.slice(10).trim().replace(/_/g, ' ')}`, visual: 'thinking' };
  }
  return { label: raw.replace(/_/g, ' ').toLowerCase(), visual: 'idle' };
}
