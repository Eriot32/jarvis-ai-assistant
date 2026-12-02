import { h, icon } from '../dom';
import type {
  AppearanceSettings,
  ApprovalMode,
  Backend,
  BackgroundMode,
  MotionPreference,
  SearchKeyStatus,
  SearchProviderId,
  ServiceSettings,
  ServiceSettingsInput,
} from '../types';
import type { Store } from '../state/store';
import {
  APPEARANCE_PRESETS,
  DEFAULT_APPEARANCE,
  applyAppearanceToDom,
  normalizeAppearance,
} from '../state/appearance';
import { toast, withBusy } from './toast';

const NOT_CONFIGURED = '';

function field(id: string, label: string, control: HTMLElement, help?: string, badge?: HTMLElement): HTMLElement {
  return h(
    'div',
    { class: 'field' },
    badge
      ? h('div', { class: 'field-head' }, h('label', { class: 'field-label', for: id }, label), badge)
      : h('label', { class: 'field-label', for: id }, label),
    control,
    help ? h('p', { class: 'field-help', id: `${id}-help` }, help) : null,
  );
}

/**
 * Right-side slide-over for Appearance, AI Service Settings, Language, and Apps.
 * Hybrid persistence model (Decision 3):
 * - Appearance: auto-saves immediately + displays "Auto-saved" badge.
 * - Language: auto-saves immediately on change + displays "Saved" badge.
 * - AI Provider (Provider, Model, Endpoint, API Key): explicit "Save Provider" action,
 *   tracks dirty state, shows "Unsaved changes" badge, highlights button, and warns before closing.
 */
export function createSettingsDrawer(
  store: Store,
  backend: Backend,
): { el: HTMLElement; open: () => void; close: () => void } {
  const provider = h('select', { id: 'set-provider', class: 'select w-full' });
  const model = h('input', {
    id: 'set-model',
    class: 'input',
    type: 'text',
    autocomplete: 'off',
    spellcheck: 'false',
    placeholder: 'e.g. gpt-4.1-mini',
  });
  const key = h('input', {
    id: 'set-key',
    class: 'input pr-10',
    type: 'password',
    autocomplete: 'off',
    spellcheck: 'false',
    'aria-describedby': 'set-key-help',
  });
  const reveal = h(
    'button',
    { class: 'input-addon', type: 'button', 'aria-label': 'Show API key', 'aria-pressed': 'false' },
    icon('eye'),
  );
  reveal.addEventListener('click', () => {
    const show = key.type === 'password';
    key.type = show ? 'text' : 'password';
    reveal.replaceChildren(icon(show ? 'eyeOff' : 'eye'));
    reveal.setAttribute('aria-pressed', String(show));
    reveal.setAttribute('aria-label', show ? 'Hide API key' : 'Show API key');
  });
  const keyWrap = h('div', { class: 'relative' }, key, reveal);
  const endpoint = h('input', {
    id: 'set-endpoint',
    class: 'input',
    type: 'url',
    autocomplete: 'off',
    spellcheck: 'false',
    placeholder: "Leave blank to use the provider's default",
  });
  const language = h('select', { id: 'set-language', class: 'select w-full' });
  const langStatusBadge = h('span', { class: 'settings-badge is-saved', hidden: true, 'data-status': 'language-saved' }, 'Saved');
  const keyHelp = h('p', { class: 'field-help', id: 'set-key-help' });
  const connLine = h('p', { class: 'conn-line', role: 'status', 'aria-live': 'polite' });

  const btnSave = h('button', { class: 'btn btn-primary', type: 'button', 'data-action': 'save-provider' }, icon('check'), 'Save Provider');
  const btnTest = h('button', { class: 'btn btn-secondary', type: 'button' }, icon('plug'), 'Test connection');
  const btnScan = h('button', { class: 'btn btn-secondary', type: 'button' }, icon('apps'), 'Scan my apps');
  const dataDir = h('code', { class: 'data-path' });

  // Dirty-state tracking for AI Provider fields (Provider, Model, Endpoint, API Key)
  let baselineProvider = '';
  let baselineModel = '';
  let baselineEndpoint = '';
  let confirmingClose = false;

  const providerDirtyBadge = h(
    'span',
    { class: 'settings-badge is-dirty', hidden: true, 'data-status': 'provider-dirty' },
    'Unsaved changes',
  );

  const btnDiscardClose = h(
    'button',
    { class: 'btn btn-stop btn-sm', type: 'button', 'data-action': 'discard-close' },
    'Discard & close',
  );
  const btnKeepEditing = h(
    'button',
    { class: 'btn btn-secondary btn-sm', type: 'button', 'data-action': 'keep-editing' },
    'Keep editing',
  );
  const unsavedBanner = h(
    'div',
    { class: 'unsaved-banner', role: 'alert', hidden: true },
    h('span', { class: 'unsaved-banner-text' }, 'You have unsaved AI provider changes.'),
    h('div', { class: 'unsaved-banner-actions' }, btnDiscardClose, btnKeepEditing),
  );

  const isProviderDirty = (): boolean =>
    provider.value !== baselineProvider ||
    model.value.trim() !== baselineModel ||
    endpoint.value.trim() !== baselineEndpoint ||
    key.value.trim().length > 0;

  const syncDirtyUi = () => {
    const dirty = isProviderDirty();
    providerDirtyBadge.hidden = !dirty;
    btnSave.classList.toggle('is-dirty', dirty);
    if (!dirty && confirmingClose) {
      confirmingClose = false;
      unsavedBanner.hidden = true;
    }
  };

  for (const ctl of [provider, model, endpoint, key]) {
    ctl.addEventListener('input', syncDirtyUi);
    ctl.addEventListener('change', syncDirtyUi);
  }

  // Language auto-saves immediately on change
  let langBadgeTimer: ReturnType<typeof setTimeout> | null = null;
  language.addEventListener('change', async () => {
    const chosen = language.value || 'auto';
    const res = await backend.saveLanguage(chosen).catch(() => null);
    if (res?.ok) {
      langStatusBadge.textContent = 'Saved';
      langStatusBadge.hidden = false;
      if (langBadgeTimer) clearTimeout(langBadgeTimer);
      langBadgeTimer = setTimeout(() => {
        langStatusBadge.hidden = true;
      }, 2200);
    } else {
      toast(res?.message ?? 'Could not save language.', 'error');
    }
  });

  // --- Appearance -> Window Background (Auto-saved immediately) ---
  let saveTimer: ReturnType<typeof setTimeout> | null = null;
  const appearanceBadge = h(
    'span',
    { class: 'settings-badge is-saved', 'data-status': 'appearance-autosaved' },
    'Auto-saved',
  );

  const commitAppearance = (next: AppearanceSettings, persist: boolean) => {
    const clean = normalizeAppearance(next);
    applyAppearanceToDom(clean);
    store.set({ appearance: clean });
    void backend.previewAppearance(clean).catch(() => null);
    if (persist) {
      appearanceBadge.textContent = 'Saving...';
      if (saveTimer) clearTimeout(saveTimer);
      saveTimer = setTimeout(() => {
        void backend
          .saveAppearance(clean)
          .then(() => {
            appearanceBadge.textContent = 'Auto-saved';
          })
          .catch(() => {
            appearanceBadge.textContent = 'Auto-saved';
          });
      }, 120);
    }
  };

  const presetBtns = APPEARANCE_PRESETS.map((preset) => {
    const b = h(
      'button',
      { class: 'preset-btn', type: 'button', 'data-preset': preset.id },
      h('span', { class: `preset-swatch preset-swatch-${preset.id}`, 'aria-hidden': 'true' }),
      h(
        'span',
        { class: 'preset-meta' },
        h('span', { class: 'preset-name' }, preset.name),
        h('span', { class: 'preset-desc' }, preset.description),
      ),
    );
    b.addEventListener('click', () => {
      const cur = store.get().appearance;
      commitAppearance(
        {
          ...preset.settings,
          motion: cur.motion,
          dashboardAvatarSize: cur.dashboardAvatarSize,
          floatingCompanionSize: cur.floatingCompanionSize,
        },
        true,
      );
    });
    return { preset, btn: b };
  });
  const presetGrid = h(
    'div',
    { class: 'preset-grid', role: 'group', 'aria-label': 'Appearance presets' },
    ...presetBtns.map((p) => p.btn),
  );

  const MODES: { id: BackgroundMode; label: string }[] = [
    { id: 'solid', label: 'Solid' },
    { id: 'frosted', label: 'Frosted Glass' },
    { id: 'transparent', label: 'Transparent' },
  ];
  const modeBtns = MODES.map((m) => {
    const b = h(
      'button',
      { class: 'seg-btn', type: 'button', role: 'radio', 'aria-checked': 'false', 'data-bg-mode': m.id },
      m.label,
    );
    b.addEventListener('click', () => {
      const cur = store.get().appearance;
      let opacity = cur.opacity;
      let blur = cur.blur;
      if (m.id === 'solid') {
        opacity = 100;
        blur = 0;
      } else if (m.id === 'frosted') {
        if (opacity >= 98) opacity = 82;
        if (blur === 0) blur = 18;
      } else if (m.id === 'transparent') {
        if (opacity >= 95) opacity = 70;
      }
      commitAppearance({ ...cur, mode: m.id, opacity, blur }, true);
    });
    return { id: m.id, btn: b };
  });
  const modeSeg = h(
    'div',
    { class: 'seg seg-full', role: 'radiogroup', 'aria-label': 'Window background mode' },
    ...modeBtns.map((m) => m.btn),
  );

  const opacityVal = h('span', { class: 'slider-value' }, '100%');
  const opacityInput = h('input', {
    id: 'set-bg-opacity',
    class: 'range-slider',
    type: 'range',
    min: '50',
    max: '100',
    step: '1',
    value: '100',
  });
  opacityInput.addEventListener('input', () => {
    const val = Number(opacityInput.value);
    opacityVal.textContent = `${val}%`;
    commitAppearance({ ...store.get().appearance, opacity: val }, false);
  });
  opacityInput.addEventListener('change', () => {
    commitAppearance({ ...store.get().appearance, opacity: Number(opacityInput.value) }, true);
  });

  const blurVal = h('span', { class: 'slider-value' }, '0 px');
  const blurInput = h('input', {
    id: 'set-bg-blur',
    class: 'range-slider',
    type: 'range',
    min: '0',
    max: '30',
    step: '1',
    value: '0',
  });
  blurInput.addEventListener('input', () => {
    const val = Number(blurInput.value);
    blurVal.textContent = `${val} px`;
    commitAppearance({ ...store.get().appearance, blur: val }, false);
  });
  blurInput.addEventListener('change', () => {
    commitAppearance({ ...store.get().appearance, blur: Number(blurInput.value) }, true);
  });

  const gradVal = h('span', { class: 'slider-value' }, '70%');
  const gradInput = h('input', {
    id: 'set-bg-gradient',
    class: 'range-slider',
    type: 'range',
    min: '0',
    max: '100',
    step: '5',
    value: '70',
  });
  gradInput.addEventListener('input', () => {
    const val = Number(gradInput.value);
    gradVal.textContent = `${val}%`;
    commitAppearance({ ...store.get().appearance, gradientIntensity: val }, false);
  });
  gradInput.addEventListener('change', () => {
    commitAppearance({ ...store.get().appearance, gradientIntensity: Number(gradInput.value) }, true);
  });

  const makeToggleRow = (id: string, label: string, onChange: (checked: boolean) => void) => {
    const input = h('input', { id, class: 'toggle-input', type: 'checkbox' });
    input.addEventListener('change', () => onChange(input.checked));
    const row = h(
      'label',
      { class: 'toggle-row', for: id },
      h('span', { class: 'toggle-label' }, label),
      h('span', { class: 'toggle-switch' }, input, h('span', { class: 'toggle-track', 'aria-hidden': 'true' })),
    );
    return { row, input };
  };

  const glowToggle = makeToggleRow('set-bg-glow', 'Purple ambient glow', (checked) => {
    commitAppearance({ ...store.get().appearance, ambientGlow: checked }, true);
  });
  const borderToggle = makeToggleRow('set-bg-border', 'Subtle glass border', (checked) => {
    commitAppearance({ ...store.get().appearance, glassBorder: checked }, true);
  });

  const MOTIONS: { id: MotionPreference; label: string }[] = [
    { id: 'full', label: 'Full' },
    { id: 'reduced', label: 'Reduced' },
    { id: 'minimal', label: 'Minimal' },
  ];
  const motionBtns = MOTIONS.map((m) => {
    const b = h(
      'button',
      { class: 'seg-btn', type: 'button', role: 'radio', 'aria-checked': 'false', 'data-motion-pref': m.id },
      m.label,
    );
    b.addEventListener('click', () => {
      commitAppearance({ ...store.get().appearance, motion: m.id }, true);
    });
    return { id: m.id, btn: b };
  });
  const motionSeg = h(
    'div',
    { class: 'seg seg-full', role: 'radiogroup', 'aria-label': 'Animation motion preference' },
    ...motionBtns.map((m) => m.btn),
  );

  // --- Appearance -> Character Size (Independent Dashboard Avatar & Floating Companion) ---
  const dashSizeVal = h('span', { class: 'slider-value', 'data-readout': 'dashboard-avatar-size' }, '100%');
  const dashSizeInput = h('input', {
    id: 'set-dashboard-avatar-size',
    class: 'range-slider',
    type: 'range',
    min: '70',
    max: '140',
    step: '1',
    value: '100',
    'aria-label': 'Dashboard Avatar Size percentage',
  });
  dashSizeInput.addEventListener('input', () => {
    const val = Number(dashSizeInput.value);
    dashSizeVal.textContent = `${val}%`;
    commitAppearance({ ...store.get().appearance, dashboardAvatarSize: val }, false);
  });
  dashSizeInput.addEventListener('change', () => {
    commitAppearance({ ...store.get().appearance, dashboardAvatarSize: Number(dashSizeInput.value) }, true);
  });

  const floatSizeVal = h('span', { class: 'slider-value', 'data-readout': 'floating-companion-size' }, '100%');
  const floatSizeInput = h('input', {
    id: 'set-floating-companion-size',
    class: 'range-slider',
    type: 'range',
    min: '70',
    max: '140',
    step: '1',
    value: '100',
    'aria-label': 'Floating Companion Size percentage',
  });
  floatSizeInput.addEventListener('input', () => {
    const val = Number(floatSizeInput.value);
    floatSizeVal.textContent = `${val}%`;
    commitAppearance({ ...store.get().appearance, floatingCompanionSize: val }, false);
  });
  floatSizeInput.addEventListener('change', () => {
    commitAppearance({ ...store.get().appearance, floatingCompanionSize: Number(floatSizeInput.value) }, true);
  });

  const btnResetCharSize = h(
    'button',
    { class: 'btn btn-secondary btn-sm', type: 'button', 'data-action': 'reset-character-size' },
    'Restore Defaults',
  );
  btnResetCharSize.addEventListener('click', () => {
    commitAppearance(
      {
        ...store.get().appearance,
        dashboardAvatarSize: DEFAULT_APPEARANCE.dashboardAvatarSize,
        floatingCompanionSize: DEFAULT_APPEARANCE.floatingCompanionSize,
      },
      true,
    );
    toast('Character sizes restored to 100%.', 'info');
  });

  const btnResetAppearance = h('button', { class: 'btn btn-secondary', type: 'button' }, 'Restore default appearance');
  btnResetAppearance.addEventListener('click', async () => {
    const res = await backend.resetAppearance().catch(() => null);
    const next = normalizeAppearance(res?.appearance ?? DEFAULT_APPEARANCE);
    applyAppearanceToDom(next);
    store.set({ appearance: next });
    appearanceBadge.textContent = 'Auto-saved';
    toast('Appearance restored to default.', 'info');
  });

  const sliderField = (id: string, label: string, readout: HTMLElement, input: HTMLInputElement) =>
    h(
      'div',
      { class: 'field slider-field' },
      h('div', { class: 'slider-head' }, h('label', { class: 'field-label', for: id }, label), readout),
      input,
    );

  const characterSizeSection = h(
    'div',
    { class: 'appearance-subsection', 'data-section': 'character-size' },
    h(
      'div',
      { class: 'card-head' },
      h('h4', { class: 'card-subtitle' }, 'Character Size'),
      btnResetCharSize,
    ),
    sliderField('set-dashboard-avatar-size', 'Dashboard Avatar Size', dashSizeVal, dashSizeInput),
    sliderField('set-floating-companion-size', 'Floating Companion Size', floatSizeVal, floatSizeInput),
  );

  const appearanceCard = h(
    'section',
    { class: 'card appearance-card' },
    h(
      'div',
      { class: 'card-head' },
      h('h3', { class: 'card-title' }, 'Appearance · Window Background'),
      appearanceBadge,
    ),
    h('div', { class: 'field' }, h('span', { class: 'field-label' }, 'Presets'), presetGrid),
    h('div', { class: 'field' }, h('span', { class: 'field-label' }, 'Background mode'), modeSeg),
    sliderField('set-bg-opacity', 'Background opacity', opacityVal, opacityInput),
    sliderField('set-bg-blur', 'Glass blur', blurVal, blurInput),
    sliderField('set-bg-gradient', 'Ambient gradient intensity', gradVal, gradInput),
    h('div', { class: 'toggle-group' }, glowToggle.row, borderToggle.row),
    characterSizeSection,
    h('div', { class: 'field' }, h('span', { class: 'field-label' }, 'Motion & transitions'), motionSeg),
    h('div', { class: 'btn-row' }, btnResetAppearance),
  );

  // Lock appearance & character size controls to the configured Windows appearance preset.
  appearanceBadge.textContent = 'Locked';
  appearanceCard.setAttribute('aria-disabled', 'true');
  appearanceCard.querySelectorAll('input, button').forEach((el) => {
    (el as HTMLInputElement | HTMLButtonElement).disabled = true;
  });

  const syncAppearanceUi = (cfg: AppearanceSettings) => {
    opacityInput.value = String(cfg.opacity);
    opacityVal.textContent = `${cfg.opacity}%`;
    blurInput.value = String(cfg.blur);
    blurVal.textContent = `${cfg.blur} px`;
    gradInput.value = String(cfg.gradientIntensity);
    gradVal.textContent = `${cfg.gradientIntensity}%`;
    dashSizeInput.value = String(cfg.dashboardAvatarSize);
    dashSizeVal.textContent = `${cfg.dashboardAvatarSize}%`;
    floatSizeInput.value = String(cfg.floatingCompanionSize);
    floatSizeVal.textContent = `${cfg.floatingCompanionSize}%`;
    glowToggle.input.checked = cfg.ambientGlow;
    borderToggle.input.checked = cfg.glassBorder;

    for (const m of modeBtns) {
      const on = m.id === cfg.mode;
      m.btn.setAttribute('aria-checked', String(on));
      m.btn.classList.toggle('is-on', on);
    }
    for (const m of motionBtns) {
      const on = m.id === cfg.motion;
      m.btn.setAttribute('aria-checked', String(on));
      m.btn.classList.toggle('is-on', on);
    }
    for (const p of presetBtns) {
      const ps = p.preset.settings;
      const active =
        cfg.mode === ps.mode &&
        cfg.opacity === ps.opacity &&
        cfg.blur === ps.blur &&
        cfg.ambientGlow === ps.ambientGlow &&
        cfg.glassBorder === ps.glassBorder;
      p.btn.classList.toggle('is-active', active);
    }
  };

  const btnClose = h('button', { class: 'btn btn-icon', type: 'button', 'aria-label': 'Close settings' }, icon('close'));
  const overlay = h('div', { class: 'drawer-overlay', 'aria-hidden': 'true' });
  const keyField = h('div', { class: 'field' }, h('label', { class: 'field-label', for: 'set-key' }, 'API key'), keyWrap, keyHelp);

  const providerCard = h(
    'section',
    { class: 'card provider-card' },
    h(
      'div',
      { class: 'card-head' },
      h('h3', { class: 'card-title' }, 'AI provider'),
      providerDirtyBadge,
    ),
    field('set-provider', 'Provider', provider),
    field('set-model', 'Model', model),
    keyField,
    field('set-endpoint', 'Endpoint', endpoint, 'Only needed for self-hosted or proxy endpoints.'),
    field('set-language', 'Language', language, 'Auto-saved immediately when changed.', langStatusBadge),
    connLine,
    unsavedBanner,
    h('div', { class: 'btn-row' }, btnSave, btnTest),
  );

  // --- Web search keys (Tavily / Serper) ---
  const searchKeyState: Record<SearchProviderId, boolean> = { tavily: false, serper: false };
  const searchSetters: Partial<Record<SearchProviderId, (status?: SearchKeyStatus) => void>> = {};
  const noSearchKeyHint = h(
    'p',
    { class: 'field-help', 'data-status': 'search-key-hint' },
    'Search quality is limited without a key.',
  );
  const refreshSearchHint = () => {
    noSearchKeyHint.hidden = searchKeyState.tavily || searchKeyState.serper;
  };

  const searchKeyField = (providerId: SearchProviderId, label: string, linkHref: string): HTMLElement => {
    const input = h('input', {
      id: `set-${providerId}-key`,
      class: 'input',
      type: 'password',
      autocomplete: 'off',
      spellcheck: 'false',
      'aria-describedby': `set-${providerId}-help`,
    }) as HTMLInputElement;
    const badge = h('span', { class: 'settings-badge', 'data-status': `${providerId}-key` }, 'Not set');
    const line = h('p', { class: 'conn-line', role: 'status', 'aria-live': 'polite' });
    const btnSaveKey = h('button', { class: 'btn btn-secondary btn-sm', type: 'button' }, 'Save key');
    const btnTestKey = h('button', { class: 'btn btn-secondary btn-sm', type: 'button' }, 'Test');
    const btnRemoveKey = h('button', { class: 'btn btn-sm', type: 'button', hidden: true }, 'Remove');
    const help = h(
      'p',
      { class: 'field-help', id: `set-${providerId}-help` },
      h('a', { href: linkHref, target: '_blank', rel: 'noreferrer noopener' }, 'Get free key'),
      ' - Your key is saved securely, never as plain text.',
    );
    const payload = (value: string | null) =>
      providerId === 'tavily' ? { tavily: value } : { serper: value };
    const setStatus = (status?: SearchKeyStatus) => {
      const isSet = !!status?.set;
      searchKeyState[providerId] = isSet;
      badge.textContent = isSet ? 'Set' : 'Not set';
      badge.classList.toggle('is-saved', isSet);
      btnRemoveKey.hidden = !isSet;
      input.placeholder = isSet ? '******** (stored, type to replace)' : 'Paste your key';
      refreshSearchHint();
    };
    searchSetters[providerId] = setStatus;

    btnSaveKey.addEventListener('click', async () => {
      const value = input.value.trim();
      if (!value) {
        line.textContent = 'Type a key first.';
        line.className = 'conn-line is-err';
        return;
      }
      const res = await withBusy(btnSaveKey, () => backend.saveSearchKeys(payload(value)));
      input.value = '';
      line.textContent = res?.message ?? 'Could not save the key.';
      line.className = `conn-line ${res?.ok ? 'is-ok' : 'is-err'}`;
      if (res?.ok) setStatus(res.searchKeys?.[providerId]);
    });
    btnTestKey.addEventListener('click', async () => {
      line.textContent = 'Testing...';
      line.className = 'conn-line is-busy';
      const res = await withBusy(btnTestKey, () => backend.testSearchKey(providerId), { silentOk: true });
      line.textContent = res?.message ?? 'Test failed.';
      line.className = `conn-line ${res?.ok ? 'is-ok' : 'is-err'}`;
    });
    btnRemoveKey.addEventListener('click', async () => {
      const res = await withBusy(btnRemoveKey, () => backend.saveSearchKeys(payload(null)));
      line.textContent = res?.message ?? 'Could not remove the key.';
      line.className = `conn-line ${res?.ok ? 'is-ok' : 'is-err'}`;
      if (res?.ok) setStatus(res.searchKeys?.[providerId]);
    });

    return field(
      `set-${providerId}-key`,
      label,
      h(
        'div',
        { class: 'key-control' },
        h(
          'div',
          { class: 'key-input-row' },
          input,
          h('div', { class: 'key-actions' }, btnSaveKey, btnTestKey, btnRemoveKey),
        ),
        help,
        line,
      ),
      undefined,
      badge,
    );
  };

  const searchCard = h(
    'section',
    { class: 'card search-card' },
    h('div', { class: 'card-head' }, h('h3', { class: 'card-title' }, 'Web search')),
    h('p', { class: 'card-text' }, 'Optional. s1lf1 uses keyless search when these are empty.'),
    searchKeyField('tavily', 'Tavily API key', 'https://app.tavily.com'),
    searchKeyField('serper', 'Serper API key', 'https://serper.dev'),
    noSearchKeyHint,
  );

  const syncSearchKeys = (keys?: Record<SearchProviderId, SearchKeyStatus>) => {
    for (const providerId of ['tavily', 'serper'] as SearchProviderId[]) {
      searchSetters[providerId]?.(keys?.[providerId]);
    }
  };
  refreshSearchHint();

  const APPROVAL_MODES: { id: ApprovalMode; label: string }[] = [
    { id: 'ask', label: 'Ask' },
    { id: 'allow', label: 'Allow All' },
    { id: 'deny', label: 'Deny All' },
  ];
  const approvalBtns: Array<{ id: ApprovalMode; btn: HTMLElement }> = [];
  const syncApprovalUi = (mode: ApprovalMode) => {
    for (const item of approvalBtns) {
      const on = item.id === mode;
      item.btn.classList.toggle('is-on', on);
      item.btn.setAttribute('aria-checked', String(on));
    }
  };
  for (const m of APPROVAL_MODES) {
    const b = h(
      'button',
      { class: 'seg-btn', type: 'button', role: 'radio', 'aria-checked': 'false', 'data-approval-mode': m.id },
      m.label,
    );
    b.addEventListener('click', async () => {
      const res = await backend.setApprovalMode(m.id);
      if (res.ok) syncApprovalUi(m.id);
    });
    approvalBtns.push({ id: m.id, btn: b });
  }
  const approvalCard = h(
    'section',
    { class: 'card' },
    h('h3', { class: 'card-title' }, 'Tool approval'),
    h(
      'p',
      { class: 'card-text' },
      'Some actions need your OK first. Ask = confirm each time, Allow All = always allow, Deny All = always block.',
    ),
    h(
      'div',
      { class: 'seg seg-full', role: 'radiogroup', 'aria-label': 'Tier-2 tool approval mode' },
      ...approvalBtns.map((item) => item.btn),
    ),
  );

  const panel = h(
    'aside',
    { class: 'drawer', role: 'dialog', 'aria-modal': 'true', 'aria-labelledby': 'drawer-title', tabindex: '-1' },
    h(
      'header',
      { class: 'drawer-head' },
      h(
        'div',
        {},
        h('h2', { id: 'drawer-title', class: 'drawer-title' }, 'Settings'),
        h('p', { class: 'drawer-sub' }, 'Configure AI provider and apps.'),
      ),
      btnClose,
    ),
    h(
      'div',
      { class: 'drawer-body' },
      providerCard,
      searchCard,
      approvalCard,
      h(
        'section',
        { class: 'card' },
        h('h3', { class: 'card-title' }, 'Apps'),
        h('p', { class: 'card-text' }, 'Index installed apps so s1lf1 can open them by name.'),
        h('div', { class: 'btn-row' }, btnScan),
      ),
    ),
    h('footer', { class: 'drawer-foot' }, h('span', { class: 'drawer-foot-label' }, 'All data stays inside'), dataDir),
  );

  const el = h('div', { class: 'drawer-root' }, overlay, panel);
  let lastFocus: HTMLElement | null = null;

  const fill = (s: ServiceSettings) => {
    provider.replaceChildren(
      h('option', { value: NOT_CONFIGURED }, 'Not configured'),
      ...s.providers.map((p) => h('option', { value: p.id }, p.label)),
    );
    provider.value = s.provider || NOT_CONFIGURED;
    model.value = s.model;
    endpoint.value = s.endpoint;
    language.replaceChildren(...s.languages.map((l) => h('option', { value: l.id }, l.label)));
    language.value = s.language || 'auto';
    key.value = '';

    baselineProvider = provider.value;
    baselineModel = model.value.trim();
    baselineEndpoint = endpoint.value.trim();
    confirmingClose = false;
    unsavedBanner.hidden = true;
    syncDirtyUi();

    const updateKeyHint = () => {
      const sel = s.providers.find((p) => p.id === provider.value);
      const stored = sel ? !!sel.hasKey : s.hasApiKey;
      key.placeholder = stored ? '******** (stored, type to replace)' : 'Paste your API key';
      syncDirtyUi();
    };
    updateKeyHint();
    provider.onchange = updateKeyHint;
    keyHelp.textContent = 'Your key is saved securely, never as plain text.';
    dataDir.textContent = s.dataDir;
    syncSearchKeys(s.searchKeys);
    syncApprovalUi(s.approvalMode);
  };

  const collect = (): ServiceSettingsInput => ({
    provider: provider.value,
    model: model.value,
    endpoint: endpoint.value,
    language: language.value,
    ...(key.value ? { apiKey: key.value } : {}),
  });

  btnSave.addEventListener('click', async () => {
    const res = await withBusy(btnSave, () => backend.saveServiceSettings(collect()));
    if (res?.ok) {
      key.value = '';
      fill(await backend.getServiceSettings());
      store.set({ configured: true });
    }
  });
  btnTest.addEventListener('click', async () => {
    store.set({ connection: 'testing' });
    connLine.textContent = 'Testing connection...';
    connLine.className = 'conn-line is-busy';
    const res = await withBusy(btnTest, () => backend.testConnection(collect()), { silentOk: true });
    store.set({ connection: res?.ok ? 'connected' : 'error' });
    connLine.textContent = res?.message ?? 'Connection test failed.';
    connLine.className = `conn-line ${res?.ok ? 'is-ok' : 'is-err'}`;
  });
  btnScan.addEventListener('click', () => void withBusy(btnScan, () => backend.scanApps()));

  const busy = () => [btnSave, btnTest].some((b) => b.dataset.busy === '1');

  const forceClose = () => {
    if (!store.get().settingsOpen || busy()) return;
    key.value = '';
    confirmingClose = false;
    unsavedBanner.hidden = true;
    store.set({ settingsOpen: false });
    lastFocus?.focus();
  };

  const requestClose = () => {
    if (!store.get().settingsOpen || busy()) return;
    if (isProviderDirty()) {
      confirmingClose = true;
      unsavedBanner.hidden = false;
      unsavedBanner.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      btnDiscardClose.focus();
      return;
    }
    forceClose();
  };

  btnDiscardClose.addEventListener('click', () => {
    provider.value = baselineProvider;
    model.value = baselineModel;
    endpoint.value = baselineEndpoint;
    key.value = '';
    syncDirtyUi();
    forceClose();
  });

  btnKeepEditing.addEventListener('click', () => {
    confirmingClose = false;
    unsavedBanner.hidden = true;
    model.focus();
  });

  const open = async () => {
    if (store.get().settingsOpen) return;
    lastFocus = document.activeElement as HTMLElement | null;
    connLine.textContent = '';
    connLine.className = 'conn-line';
    confirmingClose = false;
    unsavedBanner.hidden = true;
    langStatusBadge.hidden = true;
    store.set({ settingsOpen: true });
    syncAppearanceUi(store.get().appearance);
    try {
      fill(await backend.getServiceSettings());
    } catch {
      connLine.textContent = 'Could not load settings.';
      connLine.className = 'conn-line is-err';
    }
    panel.focus();
  };

  btnClose.addEventListener('click', requestClose);
  overlay.addEventListener('click', requestClose);
  window.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && store.get().settingsOpen) {
      e.stopPropagation();
      requestClose();
    }
  });
  panel.addEventListener('keydown', (e) => {
    if (e.key === 'Tab') {
      const f = [...panel.querySelectorAll<HTMLElement>('button, input, select, [tabindex="0"]')].filter(
        (x) => !x.hasAttribute('disabled') && !x.closest('[hidden]'),
      );
      if (!f.length) return;
      const first = f[0];
      const last = f[f.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    }
  });

  store.subscribe((s) => {
    el.classList.toggle('is-open', s.settingsOpen);
    el.inert = !s.settingsOpen;
    syncAppearanceUi(s.appearance);
  });

  return { el, open: () => void open(), close: requestClose };
}

