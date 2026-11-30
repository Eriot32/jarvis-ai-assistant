"""Centralized Permission & Policy Engine for J.A.R.V.I.S.

Three permission tiers:
- Tier 0 (`READ_ONLY`): Safe read/query operations
- Tier 1 (`REVERSIBLE_ACTION`): Bounded local/browser actions & workspace file writes
- Tier 2 (`PRIVILEGED_OR_DESTRUCTIVE`): Shell execution, system power, process kill,
  desktop typing, executable launch, and file writes outside approved workspaces

Enforced directly inside `execute_tool()` independent of LLM prompts.
"""

from dataclasses import dataclass
from enum import IntEnum
import logging
import threading
import uuid

from jarvis.security.approval import (
    ApprovalManager,
    DEFAULT_APPROVAL_TIMEOUT_SECONDS,
)
from jarvis.security.audit import AuditLogger, redact_arguments, utc_iso_now
from jarvis.security.paths import PathPolicy

logger = logging.getLogger('jarvis.security.policy')


class PermissionTier(IntEnum):
    READ_ONLY = 0
    REVERSIBLE_ACTION = 1
    PRIVILEGED_OR_DESTRUCTIVE = 2


# Explicit base tier classification for all 28 registered tools.
# Argument-sensitive tools (`manage_process`, `clipboard`, file tools, `open_file`,
# `take_screenshot`) are dynamically refined — never downgraded below safe bounds —
# inside `classify_tool_call()`.
TOOL_BASE_TIERS: dict[str, PermissionTier] = {
    # Tier 0: Read-only
    'system_info': PermissionTier.READ_ONLY,
    'get_datetime': PermissionTier.READ_ONLY,
    'search_web': PermissionTier.READ_ONLY,
    'fetch_page': PermissionTier.READ_ONLY,
    'read_url': PermissionTier.READ_ONLY,
    'recall': PermissionTier.READ_ONLY,
    'read_file': PermissionTier.READ_ONLY,
    'list_directory': PermissionTier.READ_ONLY,
    'scan_files': PermissionTier.READ_ONLY,
    # Tier 1: Reversible / bounded actions (some escalate to Tier 2 based on args)
    'open_application': PermissionTier.REVERSIBLE_ACTION,
    'open_url': PermissionTier.REVERSIBLE_ACTION,
    'play_youtube': PermissionTier.REVERSIBLE_ACTION,
    'open_whatsapp_contact': PermissionTier.REVERSIBLE_ACTION,
    'open_discord_channel': PermissionTier.REVERSIBLE_ACTION,
    'get_volume': PermissionTier.READ_ONLY,
    'set_volume': PermissionTier.REVERSIBLE_ACTION,
    'remember': PermissionTier.REVERSIBLE_ACTION,
    'update_app_catalog': PermissionTier.REVERSIBLE_ACTION,
    'set_reminder': PermissionTier.REVERSIBLE_ACTION,
    'clipboard': PermissionTier.REVERSIBLE_ACTION,
    'open_file': PermissionTier.REVERSIBLE_ACTION,
    'write_file': PermissionTier.REVERSIBLE_ACTION,
    'edit_file': PermissionTier.REVERSIBLE_ACTION,
    'append_file': PermissionTier.REVERSIBLE_ACTION,
    'take_screenshot': PermissionTier.REVERSIBLE_ACTION,
    'get_active_window': PermissionTier.READ_ONLY,
    'inspect_window': PermissionTier.READ_ONLY,
    'inspect_ui_elements': PermissionTier.READ_ONLY,
    'get_ui_element_value': PermissionTier.READ_ONLY,
    'click_ui_element': PermissionTier.REVERSIBLE_ACTION,
    'set_ui_text': PermissionTier.REVERSIBLE_ACTION,
    'select_ui_element': PermissionTier.REVERSIBLE_ACTION,
    'browser_inspect_page': PermissionTier.READ_ONLY,
    'browser_read': PermissionTier.READ_ONLY,
    'browser_start': PermissionTier.REVERSIBLE_ACTION,
    'browser_close': PermissionTier.REVERSIBLE_ACTION,
    'browser_navigate': PermissionTier.REVERSIBLE_ACTION,
    'browser_click': PermissionTier.REVERSIBLE_ACTION,
    'browser_fill': PermissionTier.REVERSIBLE_ACTION,
    'browser_select': PermissionTier.REVERSIBLE_ACTION,
    'browser_tabs': PermissionTier.REVERSIBLE_ACTION,
    'browser_screenshot': PermissionTier.REVERSIBLE_ACTION,
    'list_reminders': PermissionTier.READ_ONLY,
    'inspect_reminder': PermissionTier.READ_ONLY,
    'create_reminder': PermissionTier.REVERSIBLE_ACTION,
    'reschedule_reminder': PermissionTier.REVERSIBLE_ACTION,
    'edit_reminder': PermissionTier.REVERSIBLE_ACTION,
    'cancel_reminder': PermissionTier.REVERSIBLE_ACTION,
    'complete_reminder': PermissionTier.REVERSIBLE_ACTION,
    'run_cross_app_workflow': PermissionTier.REVERSIBLE_ACTION,
    # Tier 2: Privileged or destructive
    'run_command': PermissionTier.PRIVILEGED_OR_DESTRUCTIVE,
    'shutdown_system': PermissionTier.PRIVILEGED_OR_DESTRUCTIVE,
    'manage_process': PermissionTier.PRIVILEGED_OR_DESTRUCTIVE,
    'close_application': PermissionTier.PRIVILEGED_OR_DESTRUCTIVE,
    'type_text': PermissionTier.PRIVILEGED_OR_DESTRUCTIVE,
}

_IMPACT_DESCRIPTIONS = {
    'run_command': 'Executes an arbitrary PowerShell command on Windows with your user account privileges.',
    'shutdown_system': 'Changes Windows system power or session state (shutdown, restart, sleep, or lock).',
    'manage_process': 'Terminates one or more running Windows processes and may cause unsaved work to be lost.',
    'close_application': 'Closes running desktop application processes and may lose unsaved changes.',
    'type_text': 'Focuses an external desktop window, modifies the clipboard, and sends simulated keystrokes.',
    'open_file': 'Launches an executable, script, or installer file via the Windows shell.',
    'write_file': 'Creates or overwrites a file outside your approved J.A.R.V.I.S. workspace directory.',
    'edit_file': 'Modifies an existing file outside your approved J.A.R.V.I.S. workspace directory.',
    'append_file': 'Appends data to a file outside your approved J.A.R.V.I.S. workspace directory.',
    'take_screenshot': 'Saves a full desktop screenshot outside your approved J.A.R.V.I.S. workspace directory.',
}


_SENSITIVE_APP_EXES = frozenset({
    # Messaging / email / external comms
    'whatsapp.exe', 'discord.exe', 'telegram.exe', 'slack.exe', 'teams.exe',
    'ms-teams.exe', 'outlook.exe', 'olk.exe', 'thunderbird.exe', 'signal.exe',
    # Shells, admin, registry, settings, installers
    'powershell.exe', 'pwsh.exe', 'cmd.exe', 'wt.exe', 'windowsterminal.exe',
    'regedit.exe', 'mmc.exe', 'taskmgr.exe', 'systemsettings.exe', 'control.exe',
    'msiexec.exe',
    # Everyday browsers & credential managers
    'chrome.exe', 'msedge.exe', 'brave.exe', 'firefox.exe',
    '1password.exe', 'bitwarden.exe', 'keepass.exe', 'keepassxc.exe',
})

_SENSITIVE_LAUNCH_TOKENS = (
    'powershell', 'pwsh', 'cmd', 'terminal', 'wt', 'regedit', 'registry',
    'mmc', 'taskmgr', 'task manager', 'msiexec', 'install', 'uninstall',
    'setup', 'settings', 'control panel',
)


def _resolve_hwnd_app_context(hwnd) -> tuple[str, str]:
    """Safely resolve (exe_name_lower, window_title_lower) for an HWND without raising."""
    try:
        if not hwnd:
            return '', ''
        import psutil
        import win32gui
        import win32process
        h = int(hwnd)
        if not win32gui.IsWindow(h):
            return '', ''
        title = (win32gui.GetWindowText(h) or '').strip().lower()
        _, pid = win32process.GetWindowThreadProcessId(h)
        exe = (psutil.Process(pid).name() or '').strip().lower() if pid else ''
        return exe, title
    except Exception:
        return '', ''


@dataclass(frozen=True)
class PolicyEvaluation:
    tool_name: str
    tier: PermissionTier
    allowed_by_policy: bool
    impact: str
    reason: str = ''


def classify_tool_call(
    name: str,
    args: dict | None,
    path_policy: PathPolicy | None = None,
) -> PolicyEvaluation:
    """Deterministically classify a tool call and enforce centralized path policy."""
    args = args if isinstance(args, dict) else {}
    policy = path_policy or PathPolicy()

    if name not in TOOL_BASE_TIERS:
        # Unknown/custom tool defaults fail-closed to Tier 2 unless unregistered
        return PolicyEvaluation(
            tool_name=name,
            tier=PermissionTier.PRIVILEGED_OR_DESTRUCTIVE,
            allowed_by_policy=False,
            impact='Unclassified tool.',
            reason=f'Unknown or unclassified tool "{name}".',
        )

    # 1. Process management: 'list' is read-only (Tier 0); 'kill' or anything else is Tier 2
    if name == 'manage_process':
        action = str(args.get('action') or '').strip().lower()
        if action in ('list', 'inspect'):
            return PolicyEvaluation(name, PermissionTier.READ_ONLY, True, 'Lists or inspects running processes.')
        return PolicyEvaluation(
            name,
            PermissionTier.PRIVILEGED_OR_DESTRUCTIVE,
            True,
            _IMPACT_DESCRIPTIONS['manage_process'],
        )

    # 2. Clipboard: 'get' is Tier 0; 'set' is Tier 1
    if name == 'clipboard':
        action = str(args.get('action') or '').strip().lower()
        if action == 'get':
            return PolicyEvaluation(name, PermissionTier.READ_ONLY, True, 'Reads plain text from clipboard.')
        return PolicyEvaluation(name, PermissionTier.REVERSIBLE_ACTION, True, 'Updates clipboard text.')

    # 3. Read-only path tools: enforce PathPolicy.validate_read
    if name == 'read_file':
        check = policy.validate_read(str(args.get('path') or ''))
        if not check.allowed:
            return PolicyEvaluation(name, PermissionTier.READ_ONLY, False, '', check.reason)
        return PolicyEvaluation(name, PermissionTier.READ_ONLY, True, 'Reads a local file.')

    if name in ('list_directory', 'scan_files'):
        key = 'path' if name == 'list_directory' else 'directory'
        raw_dir = str(args.get(key) or '').strip()
        resolved_alias = policy.resolve_directory_alias(raw_dir)
        check = policy.validate_read(resolved_alias)
        if not check.allowed:
            return PolicyEvaluation(name, PermissionTier.READ_ONLY, False, '', check.reason)
        return PolicyEvaluation(name, PermissionTier.READ_ONLY, True, 'Lists or searches directory metadata.')

    # 4. open_file: block sensitive/UNC paths; escalate executables/scripts to Tier 2
    if name == 'open_file':
        raw_path = str(args.get('path') or '')
        check = policy.validate_read(raw_path)
        if not check.allowed:
            return PolicyEvaluation(name, PermissionTier.REVERSIBLE_ACTION, False, '', check.reason)
        if policy.is_executable_path(check.resolved_path) or policy.is_executable_path(raw_path):
            return PolicyEvaluation(
                name,
                PermissionTier.PRIVILEGED_OR_DESTRUCTIVE,
                True,
                _IMPACT_DESCRIPTIONS['open_file'],
            )
        return PolicyEvaluation(name, PermissionTier.REVERSIBLE_ACTION, True, 'Opens a file in its default viewer.')

    # 5. Write / modify file tools + take_screenshot
    if name in ('write_file', 'edit_file', 'append_file', 'take_screenshot'):
        raw_path = str(args.get('path') or '').strip()
        if name == 'take_screenshot' and not raw_path:
            # Default screenshots land inside the primary approved workspace
            ws = policy.get_approved_workspaces()
            base_ws = ws[0]
            raw_path = f'{base_ws}\\screenshots\\jarvis_screenshot.png'

        check = policy.validate_write(raw_path)
        if not check.allowed:
            return PolicyEvaluation(
                name,
                PermissionTier.PRIVILEGED_OR_DESTRUCTIVE,
                False,
                _IMPACT_DESCRIPTIONS[name],
                check.reason,
            )
        if check.zone == 'workspace':
            return PolicyEvaluation(name, PermissionTier.REVERSIBLE_ACTION, True, 'Modifies a file inside approved workspace.')
        return PolicyEvaluation(
            name,
            PermissionTier.PRIVILEGED_OR_DESTRUCTIVE,
            True,
            _IMPACT_DESCRIPTIONS[name],
        )


    if name in ('click_ui_element', 'set_ui_text', 'select_ui_element'):
        exe_ctx, title_ctx = _resolve_hwnd_app_context(args.get('hwnd'))
        target_label = f"{args.get('name', '')} {args.get('automation_id', '')}".lower()
        sensitive_terms = (
            'send', 'kirim', 'submit', 'delete', 'hapus', 'remove', 'pay', 'bayar',
            'purchase', 'checkout', 'install', 'pasang', 'uninstall', 'confirm',
            'konfirmasi', 'password', 'sandi', 'credential', 'format disk',
            'format drive', 'overwrite',
        )
        sensitive_win_terms = (
            'security', 'password', 'credential', 'payment', 'checkout',
            'uninstall', 'setup', 'administrator', 'account',
        )
        if (
            exe_ctx in _SENSITIVE_APP_EXES
            or any(tok in exe_ctx for tok in ('setup', 'install', 'unins'))
            or any(wt in title_ctx for wt in sensitive_win_terms)
            or any(term in target_label for term in sensitive_terms)
        ):
            app_desc = f' in {exe_ctx}' if exe_ctx else ''
            return PolicyEvaluation(
                tool_name=name,
                tier=PermissionTier.PRIVILEGED_OR_DESTRUCTIVE,
                allowed_by_policy=True,
                impact=f'Sensitive UI automation ({name}) on "{args.get("name") or args.get("automation_id") or "control"}"{app_desc}.',
            )

    if name == 'browser_tabs':
        act = str(args.get('action') or 'list').strip().lower()
        if act == 'list':
            return PolicyEvaluation(name, PermissionTier.READ_ONLY, True, 'Lists open tabs in the isolated browser session.')
        return PolicyEvaluation(name, PermissionTier.REVERSIBLE_ACTION, True, f'Manages browser tab ({act}).')

    if name in ('browser_click', 'browser_fill', 'browser_select'):
        target_label = ' '.join(
            str(args.get(k) or '') for k in ('name', 'label', 'placeholder', 'text', 'test_id')
        ).lower()
        browser_sensitive_terms = (
            'send', 'submit', 'delete', 'remove', 'pay', 'purchase', 'checkout',
            'buy', 'order', 'transfer', 'confirm', 'password', 'passwd', 'cvv',
            'credit', 'card', 'credential', 'security', 'authorize', 'close account',
        )
        if any(term in target_label for term in browser_sensitive_terms):
            desc_target = (
                args.get('name') or args.get('label') or args.get('placeholder')
                or args.get('text') or args.get('test_id') or 'control'
            )
            return PolicyEvaluation(
                tool_name=name,
                tier=PermissionTier.PRIVILEGED_OR_DESTRUCTIVE,
                allowed_by_policy=True,
                impact=f'Sensitive browser interaction ({name}) targeting "{desc_target}".',
            )

    base = TOOL_BASE_TIERS[name]
    return PolicyEvaluation(
        tool_name=name,
        tier=base,
        allowed_by_policy=True,
        impact=_IMPACT_DESCRIPTIONS.get(name, f'Executes {name}.'),
    )


class PolicyEngine:
    """Centralized enforcement boundary invoked before every tool execution."""

    def __init__(
        self,
        path_policy: PathPolicy | None = None,
        approval_manager: ApprovalManager | None = None,
        audit_logger: AuditLogger | None = None,
    ):
        self.path_policy = path_policy or PathPolicy()
        self.approval_manager = approval_manager or ApprovalManager()
        self.audit_logger = audit_logger or AuditLogger()
        self._ctx = threading.local()

    def set_execution_context(
        self,
        *,
        cancel_event: threading.Event | None = None,
        conversation_id: str | None = None,
    ):
        self._ctx.cancel_event = cancel_event
        self._ctx.conversation_id = conversation_id

    def clear_execution_context(self):
        self._ctx.cancel_event = None
        self._ctx.conversation_id = None

    @staticmethod
    def _approval_mode() -> str:
        """Tier-2 policy from settings: 'ask' (default), 'allow', or 'deny'.

        Read per call so a settings change applies without a restart. Unknown
        or unreadable values fall back to 'ask'.
        """
        try:
            from jarvis.config import load_config, normalize_approval_mode

            return normalize_approval_mode(load_config().get('approval_mode'))
        except Exception:
            return 'ask'

    def execute(self, name: str, args: dict | None, tool_fn) -> str:
        """Validate policy, enforce Tier 2 approval, execute tool, and write audit record."""
        request_id = str(uuid.uuid4())
        started_at = utc_iso_now()
        clean_args = args if isinstance(args, dict) else {}

        evaluation = classify_tool_call(name, clean_args, path_policy=self.path_policy)
        if not evaluation.allowed_by_policy:
            msg = f'Security policy blocked {name}: {evaluation.reason}'
            self.audit_logger.record(
                request_id=request_id,
                tool_name=name,
                arguments=clean_args,
                tier=evaluation.tier.name,
                tier_level=int(evaluation.tier),
                approval_decision='policy_blocked',
                started_at=started_at,
                completed_at=utc_iso_now(),
                actual_result=msg,
                failure_reason=evaluation.reason,
            )
            return msg

        approval_decision = 'auto_allowed'
        if evaluation.tier == PermissionTier.PRIVILEGED_OR_DESTRUCTIVE:
            approval_mode = self._approval_mode()
            if approval_mode == 'deny':
                reason = 'approval policy is Deny All'
                msg = f'Permission denied for {name}: {reason}'
                self.audit_logger.record(
                    request_id=request_id,
                    tool_name=name,
                    arguments=clean_args,
                    tier=evaluation.tier.name,
                    tier_level=int(evaluation.tier),
                    approval_decision='blocked_by_approval_mode',
                    started_at=started_at,
                    completed_at=utc_iso_now(),
                    actual_result=msg,
                    failure_reason=reason,
                )
                return msg
            if approval_mode == 'allow':
                approval_decision = 'auto_allowed_by_setting'
            else:
                ui_args = redact_arguments(name, clean_args, for_ui=True)
                outcome = self.approval_manager.request_approval(
                    tool_name=name,
                    arguments=ui_args,
                    tier=evaluation.tier.name,
                    impact=evaluation.impact,
                    cancel_event=getattr(self._ctx, 'cancel_event', None),
                    conversation_id=getattr(self._ctx, 'conversation_id', None),
                )
                approval_decision = outcome.decision
                if not outcome.approved:
                    msg = f'Permission denied for {name}: {outcome.reason}'
                    self.audit_logger.record(
                        request_id=request_id,
                        tool_name=name,
                        arguments=clean_args,
                        tier=evaluation.tier.name,
                        tier_level=int(evaluation.tier),
                        approval_decision=approval_decision,
                        started_at=started_at,
                        completed_at=utc_iso_now(),
                        actual_result=msg,
                        failure_reason=outcome.reason,
                    )
                    return msg

        try:
            result = tool_fn(**clean_args)
            result_str = str(result)
            failed = result_str.startswith(('Error', 'Security policy blocked', 'Permission denied', 'Access denied', 'Failed'))
            self.audit_logger.record(
                request_id=request_id,
                tool_name=name,
                arguments=clean_args,
                tier=evaluation.tier.name,
                tier_level=int(evaluation.tier),
                approval_decision=approval_decision,
                started_at=started_at,
                completed_at=utc_iso_now(),
                actual_result=result_str,
                failure_reason=result_str if failed else None,
            )
            return result_str
        except Exception as exc:
            logger.exception('Tool %s raised', name)
            err_str = f'Error executing {name}: {str(exc)}'
            self.audit_logger.record(
                request_id=request_id,
                tool_name=name,
                arguments=clean_args,
                tier=evaluation.tier.name,
                tier_level=int(evaluation.tier),
                approval_decision=approval_decision,
                started_at=started_at,
                completed_at=utc_iso_now(),
                actual_result=err_str,
                failure_reason=str(exc),
            )
            return err_str
