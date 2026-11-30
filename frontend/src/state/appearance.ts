import type { AppearanceSettings, BackgroundMode, MotionPreference } from '../types';

export const DEFAULT_APPEARANCE: AppearanceSettings = {
  mode: 'transparent',
  opacity: 50,
  blur: 26,
  ambientGlow: true,
  glassBorder: true,
  gradientIntensity: 100,
  motion: 'full',
  dashboardAvatarSize: 140,
  floatingCompanionSize: 140,
};

export interface AppearancePreset {
  id: string;
  name: string;
  description: string;
  settings: Omit<AppearanceSettings, 'dashboardAvatarSize' | 'floatingCompanionSize'>;
}

export const APPEARANCE_PRESETS: AppearancePreset[] = [
  {
    id: 'obsidian',
    name: 'Obsidian',
    description: 'Dark solid · 100% · 0px',
    settings: {
      mode: 'solid',
      opacity: 100,
      blur: 0,
      ambientGlow: true,
      glassBorder: true,
      gradientIntensity: 65,
      motion: 'full',
    },
  },
  {
    id: 'frosted-aurora',
    name: 'Frosted Aurora',
    description: 'Deep purple glass · 82% · 18px',
    settings: {
      mode: 'frosted',
      opacity: 82,
      blur: 18,
      ambientGlow: true,
      glassBorder: true,
      gradientIntensity: 85,
      motion: 'full',
    },
  },
  {
    id: 'midnight-glass',
    name: 'Midnight Glass',
    description: 'Deep indigo · 68% · 26px',
    settings: {
      mode: 'transparent',
      opacity: 68,
      blur: 26,
      ambientGlow: true,
      glassBorder: true,
      gradientIntensity: 55,
      motion: 'full',
    },
  },
];

export function normalizeAppearance(raw?: Partial<AppearanceSettings> | null): AppearanceSettings {
  const base = { ...DEFAULT_APPEARANCE };
  if (!raw || typeof raw !== 'object') return base;
  if (raw.mode === 'solid' || raw.mode === 'frosted' || raw.mode === 'transparent') {
    base.mode = raw.mode as BackgroundMode;
  }
  if (typeof raw.opacity === 'number' && Number.isFinite(raw.opacity)) {
    base.opacity = Math.max(50, Math.min(100, Math.round(raw.opacity)));
  }
  if (typeof raw.blur === 'number' && Number.isFinite(raw.blur)) {
    base.blur = Math.max(0, Math.min(30, Math.round(raw.blur)));
  }
  if (typeof raw.ambientGlow === 'boolean') base.ambientGlow = raw.ambientGlow;
  if (typeof raw.glassBorder === 'boolean') base.glassBorder = raw.glassBorder;
  if (typeof raw.gradientIntensity === 'number' && Number.isFinite(raw.gradientIntensity)) {
    base.gradientIntensity = Math.max(0, Math.min(100, Math.round(raw.gradientIntensity)));
  }
  if (raw.motion === 'full' || raw.motion === 'reduced' || raw.motion === 'minimal') {
    base.motion = raw.motion as MotionPreference;
  }
  if (typeof raw.dashboardAvatarSize === 'number' && Number.isFinite(raw.dashboardAvatarSize)) {
    base.dashboardAvatarSize = Math.max(70, Math.min(140, Math.round(raw.dashboardAvatarSize)));
  }
  if (typeof raw.floatingCompanionSize === 'number' && Number.isFinite(raw.floatingCompanionSize)) {
    base.floatingCompanionSize = Math.max(70, Math.min(140, Math.round(raw.floatingCompanionSize)));
  }
  return base;
}

/** Combine OS prefers-reduced-motion with user's explicit motion setting. */
export function resolveEffectiveMotion(pref: MotionPreference): MotionPreference {
  const osReduced =
    typeof window !== 'undefined' &&
    typeof window.matchMedia === 'function' &&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (pref === 'minimal') return 'minimal';
  if (pref === 'reduced' || osReduced) return 'reduced';
  return 'full';
}

/**
 * Applies appearance settings via CSS custom properties and data attributes
 * on the document root so background layers stay cleanly separated from
 * foreground text, buttons, avatar, and chat messages (always 100% opaque).
 */
export function applyAppearanceToDom(raw: AppearanceSettings): void {
  const cfg = normalizeAppearance(raw);
  const root = document.documentElement;
  const effMotion = resolveEffectiveMotion(cfg.motion);

  root.dataset.bgMode = cfg.mode;
  root.dataset.motion = effMotion;
  root.dataset.glow = cfg.ambientGlow ? 'on' : 'off';
  root.dataset.glassBorder = cfg.glassBorder ? 'on' : 'off';

  const sliderAlpha = cfg.opacity / 100;
  let backdropAlpha: number;
  let shellAlpha: number;
  let workspaceAlpha: number;
  let sidebarAlpha: number;
  let cardAlpha: number;

  if (cfg.mode === 'solid') {
    backdropAlpha = 1;
    shellAlpha = 1;
    workspaceAlpha = Math.max(0.86, sliderAlpha);
    sidebarAlpha = Math.max(0.82, sliderAlpha * 0.92);
    cardAlpha = 0.78;
  } else if (cfg.mode === 'frosted') {
    backdropAlpha = Math.max(0.18, sliderAlpha * 0.42);
    shellAlpha = Math.max(0.42, sliderAlpha * 0.84);
    workspaceAlpha = Math.max(0.46, sliderAlpha * 0.86);
    sidebarAlpha = Math.max(0.50, sliderAlpha * 0.80);
    cardAlpha = Math.max(0.58, sliderAlpha * 0.78);
  } else {
    backdropAlpha = Math.max(0.06, (sliderAlpha - 0.35) * 0.35);
    shellAlpha = Math.max(0.28, sliderAlpha * 0.62);
    workspaceAlpha = Math.max(0.32, sliderAlpha * 0.66);
    sidebarAlpha = Math.max(0.38, sliderAlpha * 0.68);
    cardAlpha = Math.max(0.54, sliderAlpha * 0.74);
  }

  const glowScale = cfg.ambientGlow ? cfg.gradientIntensity / 100 : 0;
  const effectiveBlur = cfg.mode === 'solid' ? Math.min(cfg.blur, 14) : cfg.blur;

  root.style.setProperty('--bg-backdrop-alpha', backdropAlpha.toFixed(3));
  root.style.setProperty('--bg-shell-alpha', shellAlpha.toFixed(3));
  root.style.setProperty('--bg-workspace-alpha', workspaceAlpha.toFixed(3));
  root.style.setProperty('--bg-sidebar-alpha', sidebarAlpha.toFixed(3));
  root.style.setProperty('--bg-card-alpha', cardAlpha.toFixed(3));
  root.style.setProperty('--glass-blur', `${effectiveBlur}px`);
  root.style.setProperty('--glow-a1', (0.26 * glowScale).toFixed(3));
  root.style.setProperty('--glow-a2', (0.16 * glowScale).toFixed(3));
  root.style.setProperty('--glow-a3', (0.22 * glowScale).toFixed(3));
  root.style.setProperty('--island-glow-1', (0.18 * glowScale).toFixed(3));
  root.style.setProperty('--island-glow-2', (0.11 * glowScale).toFixed(3));
  root.style.setProperty('--glass-border-alpha', cfg.glassBorder ? '0.15' : '0.04');
  root.style.setProperty('--shell-border-alpha', cfg.glassBorder ? '0.16' : '0.05');
  root.style.setProperty('--dashboard-avatar-scale', (cfg.dashboardAvatarSize / 100).toFixed(3));
  root.style.setProperty('--floating-companion-scale', (cfg.floatingCompanionSize / 100).toFixed(3));
}
