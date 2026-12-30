/**
 * 主题管理：默认跟随系统（prefers-color-scheme），实时响应系统深浅色切换。
 * 手动模式循环：跟随系统(auto) → 浅色(light) → 深色(dark) → 跟随系统(auto)，并持久化到 localStorage。
 */

export const THEME_MODES = ['auto', 'light', 'dark'];
export const THEME_STORAGE_KEY = 'reading-theme-mode';
const LEGACY_THEME_KEY = 'reading-theme-v2';

const SUN_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41"/></svg>';
const MOON_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>';
const AUTO_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="8.5"/><path d="M12 3.5a8.5 8.5 0 0 1 0 17z" fill="currentColor" stroke="none"/></svg>';

const MODE_META = {
  auto: { icon: AUTO_SVG, label: '跟随系统' },
  light: { icon: SUN_SVG, label: '浅色' },
  dark: { icon: MOON_SVG, label: '深色' },
};

export function resolveTheme(mode, prefersDark) {
  if (mode === 'dark' || mode === 'light') return mode;
  return prefersDark ? 'dark' : 'light';
}

export function nextThemeMode(mode) {
  const i = THEME_MODES.indexOf(mode);
  return THEME_MODES[(i + 1) % THEME_MODES.length];
}

function getStorage(win) {
  try {
    return win && win.localStorage ? win.localStorage : null;
  } catch {
    return null;
  }
}

export function readThemeMode(storage) {
  if (!storage) return 'auto';
  try {
    // 旧版只存 light/dark 且没有“跟随系统”状态，清掉让默认行为回到与系统同步
    storage.removeItem(LEGACY_THEME_KEY);
    const v = storage.getItem(THEME_STORAGE_KEY);
    return THEME_MODES.includes(v) ? v : 'auto';
  } catch {
    return 'auto';
  }
}

export function writeThemeMode(storage, mode) {
  if (!storage || !THEME_MODES.includes(mode)) return;
  try {
    storage.setItem(THEME_STORAGE_KEY, mode);
  } catch {
    /* 隐私模式等场景忽略持久化失败，仅本次会话生效 */
  }
}

export function initTheme({ toggle = null, doc = globalThis.document, win = globalThis.window } = {}) {
  const storage = getStorage(win);
  const root = doc.documentElement;
  const metaTheme = doc.querySelector('meta[name="theme-color"]');
  const media = typeof win.matchMedia === 'function'
    ? win.matchMedia('(prefers-color-scheme: dark)')
    : { matches: false };

  function apply() {
    const mode = readThemeMode(storage);
    const systemDark = Boolean(media.matches);
    const theme = resolveTheme(mode, systemDark);
    root.dataset.theme = theme;
    if (root.style) root.style.colorScheme = theme;
    if (metaTheme) metaTheme.setAttribute('content', theme === 'dark' ? '#0e0e10' : '#f4f5f7');

    if (toggle) {
      const next = nextThemeMode(mode);
      let title = `主题：${MODE_META[mode].label}`;
      if (mode === 'auto') {
        title += `（当前${systemDark ? '深色' : '浅色'}）· 点击切换${MODE_META[next].label}`;
      } else if (mode === 'light') {
        title += ` · 点击切换深色`;
      } else {
        title += ` · 点击恢复跟随系统`;
      }
      toggle.innerHTML = MODE_META[mode].icon;
      toggle.title = title;
      if (typeof toggle.setAttribute === 'function') {
        toggle.setAttribute('aria-label', title);
        toggle.dataset.themeMode = mode;
      }
    }
  }

  if (toggle && typeof toggle.addEventListener === 'function') {
    toggle.addEventListener('click', () => {
      writeThemeMode(storage, nextThemeMode(readThemeMode(storage)));
      apply();
    });
  }

  if (typeof media.addEventListener === 'function') {
    media.addEventListener('change', apply);
  } else if (typeof media.addListener === 'function') {
    media.addListener(apply);
  }

  if (typeof doc.addEventListener === 'function') {
    doc.addEventListener('visibilitychange', () => {
      if (!doc.hidden) apply();
    });
  }
  if (win && typeof win.addEventListener === 'function') {
    win.addEventListener('storage', (e) => {
      if (!e.key || e.key === THEME_STORAGE_KEY) apply();
    });
  }

  apply();
  return { apply, getMode: () => readThemeMode(storage) };
}
