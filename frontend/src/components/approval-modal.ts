import { h, icon } from '../dom';
import type { Backend, ToolApprovalRequest } from '../types';
import type { Store } from '../state/store';
import { toast } from './toast';

/**
 * Accessible Tier 2 Human Approval dialog (`role="alertdialog"`).
 * - Displays exact tool name, impact explanation, and requested arguments.
 * - Counts down to the 60s automatic Deny deadline.
 * - Defaults focus to Deny; Escape denies immediately.
 */
export function createApprovalModal(store: Store, backend: Backend): HTMLElement {
  const badge = h('span', { class: 'approval-tier-badge' }, 'TIER 2 · PRIVILEGED ACTION');
  const countdown = h('span', { class: 'approval-timer', 'aria-live': 'off' }, 'Auto-denies in 60s');

  const titleEl = h('h2', { class: 'approval-title', id: 'approval-dialog-title' }, 'Approve privileged action?');
  const toolCode = h('code', { class: 'approval-tool-name' }, '');
  const impactEl = h('p', { class: 'approval-impact', id: 'approval-dialog-desc' }, '');
  const argsPre = h('pre', { class: 'approval-args' }, '');

  const btnCancelSwitch = h(
    'button',
    { class: 'btn btn-secondary approval-btn-switch', type: 'button', 'data-action': 'cancel-switch-chat' },
    'Cancel & Switch Chat',
  );
  const btnDeny = h(
    'button',
    { class: 'btn btn-secondary approval-btn-deny', type: 'button', 'data-action': 'deny-tool' },
    icon('close', 'size-4'),
    'Deny (Default)',
  );
  const btnApprove = h(
    'button',
    { class: 'btn btn-stop approval-btn-approve', type: 'button', 'data-action': 'approve-tool' },
    icon('check', 'size-4'),
    'Approve & Run',
  );

  const card = h(
    'div',
    {
      class: 'approval-card',
      role: 'alertdialog',
      'aria-modal': 'true',
      'aria-labelledby': 'approval-dialog-title',
      'aria-describedby': 'approval-dialog-desc',
    },
    h(
      'div',
      { class: 'approval-head' },
      h('div', { class: 'approval-head-left' }, h('span', { class: 'approval-shield' }, icon('shield', 'size-4')), badge),
      countdown,
    ),
    titleEl,
    h('div', { class: 'approval-meta-row' }, h('span', { class: 'approval-label' }, 'Tool'), toolCode),
    impactEl,
    h('div', { class: 'approval-args-wrap' }, h('span', { class: 'approval-label' }, 'Requested Arguments'), argsPre),
    h('div', { class: 'approval-actions' }, btnCancelSwitch, btnDeny, btnApprove),
  );

  const backdrop = h('div', { class: 'approval-backdrop', hidden: true }, card);

  let activeRequestId: string | null = null;
  let submitting = false;
  let timerId = 0;

  const stopTimer = () => {
    if (timerId) {
      window.clearInterval(timerId);
      timerId = 0;
    }
  };

  const decide = async (approved: boolean, switchChat = false) => {
    const req = store.get().pendingApproval;
    if (!req || submitting) return;
    submitting = true;
    btnApprove.disabled = true;
    btnDeny.disabled = true;
    btnCancelSwitch.disabled = true;
    try {
      const res = await backend.resolveToolApproval(req.requestId, approved === true).catch(() => null);
      store.set({ pendingApproval: null });
      if (switchChat) {
        await backend.createConversation().catch(() => null);
      } else if (res && !res.ok) {
        toast(res.message, 'info');
      }
    } finally {
      submitting = false;
      btnApprove.disabled = false;
      btnDeny.disabled = false;
      btnCancelSwitch.disabled = false;
    }
  };

  btnCancelSwitch.addEventListener('click', () => void decide(false, true));
  btnDeny.addEventListener('click', () => void decide(false));
  btnApprove.addEventListener('click', () => void decide(true));

  document.addEventListener(
    'keydown',
    (e) => {
      if (e.key === 'Escape' && store.get().pendingApproval && !submitting) {
        e.preventDefault();
        e.stopPropagation();
        void decide(false);
      }
    },
    { capture: true },
  );

  const renderRequest = (req: ToolApprovalRequest | null) => {
    if (!req) {
      activeRequestId = null;
      stopTimer();
      backdrop.hidden = true;
      return;
    }
    if (activeRequestId === req.requestId) return;
    activeRequestId = req.requestId;

    toolCode.textContent = req.toolName;
    impactEl.textContent = req.impact || 'This operation requires explicit user approval before execution.';
    try {
      argsPre.textContent = JSON.stringify(req.arguments ?? {}, null, 2);
    } catch {
      argsPre.textContent = '{}';
    }

    const timeoutSec = Math.max(1, Math.round(req.timeoutSeconds || 60));
    const mountedAt = Date.now();
    const updateClock = () => {
      const elapsed = Math.floor((Date.now() - mountedAt) / 1000);
      const left = Math.max(0, timeoutSec - elapsed);
      countdown.textContent = left > 0 ? `Auto-denies in ${left}s` : 'Denying…';
    };
    updateClock();
    stopTimer();
    timerId = window.setInterval(updateClock, 500);

    backdrop.hidden = false;
    setTimeout(() => btnDeny.focus(), 20);
  };

  store.subscribe((s) => renderRequest(s.pendingApproval));

  return backdrop;
}
