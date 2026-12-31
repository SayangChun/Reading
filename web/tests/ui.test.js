'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const pubDir = path.join(__dirname, '..', 'public');
let R;
let T;

test.before(async () => {
  R = await import('../public/js/render.js');
  T = await import('../public/js/theme.js');
});

test('todayIsoCn 按东八区切日，不受浏览器本地时区影响', () => {
  // UTC 2026-12-30 16:30 = 北京 2026-12-31 00:30
  assert.equal(R.todayIsoCn(Date.UTC(2026, 11, 30, 16, 30)), '2026-12-31');
  // UTC 2026-12-30 15:59:59 = 北京 2026-12-30 23:59:59
  assert.equal(R.todayIsoCn(Date.UTC(2026, 11, 30, 15, 59, 59)), '2026-12-30');
});

test('热力图只渲染已到达日期：未来格子与未来月份标签均不出现', () => {
  // 2026-12-30 是周三（周一为一周起点则 row = 2）
  const dayMap = { '2026-12-26': 1637, '2026-12-31': 9999 };
  const model = R.buildHeatmapModel(2026, dayMap, '2026-12-30');
  assert.ok(model.cells.length > 300);
  assert.equal(model.cells[model.cells.length - 1].iso, '2026-12-30');
  assert.ok(model.cells.every((c) => c.iso <= '2026-12-30' && c.iso.startsWith('2026-')));
  const lastCell = model.cells[model.cells.length - 1];
  assert.equal(lastCell.row, 2);
  assert.equal(lastCell.col, model.visibleWeeks - 1);

  // 未来 12-31 虽然 dayMap 有值也不画
  const wrap = { innerHTML: '', scrollWidth: 0, clientWidth: 1000, scrollLeft: 0 };
  const els = { title: {}, sub: {}, readout: { dataset: {} }, wrap };
  R.renderHeatmap(els, {}, dayMap, 2026, '2026-12-30');
  assert.ok(!wrap.innerHTML.includes('2026-12-31'));
  assert.ok(wrap.innerHTML.includes('>12月<'));
  assert.ok(els.sub.textContent.includes('截至今日'));

  // 年中（4 月 30 日周四，5 月 1 日周五同属一周）：5 月 1 号未到达，5月 标签也不应出现
  const apr = R.buildHeatmapModel(2026, {}, '2026-04-30');
  const labels = apr.months.map((m) => m.text);
  assert.ok(labels.includes('4月'));
  assert.ok(!labels.includes('5月'), `不应出现尚未到来的 5月 标签：${labels.join(',')}`);
  assert.equal(apr.cells[apr.cells.length - 1].iso, '2026-04-30');
  assert.equal(apr.cells.filter((c) => c.iso >= '2026-05-01').length, 0);

  // 过去的完整年份完整渲染（2020 闰年 366 天，12 个月标签全有）
  const full = R.buildHeatmapModel(2020, {}, '2026-12-30');
  assert.equal(full.cells.length, 366);
  assert.equal(full.visibleWeeks, full.totalWeeks);
  assert.equal(full.months.length, 12);
});

test('月度图对尚未到来的月份弱化标注而非画空 0 轨道', () => {
  const el = { innerHTML: '' };
  R.renderMonthly(el, { monthlySeconds: new Array(12).fill(3600) }, 2026, '2026-06-15');
  assert.equal((el.innerHTML.match(/mb-col is-future/g) || []).length, 6);
  assert.equal((el.innerHTML.match(/尚未到来/g) || []).length, 6);

  R.renderMonthly(el, { monthlySeconds: new Array(12).fill(3600) }, 2025, '2026-06-15');
  assert.equal((el.innerHTML.match(/mb-col is-future/g) || []).length, 0);
});

function makeThemeEnv(initialDark = true) {
  const map = new Map();
  const storage = {
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => map.set(k, String(v)),
    removeItem: (k) => map.delete(k),
  };
  const mediaListeners = new Set();
  const media = {
    matches: initialDark,
    addEventListener: (type, fn) => { if (type === 'change') mediaListeners.add(fn); },
    addListener: (fn) => mediaListeners.add(fn),
  };
  const meta = { content: '', setAttribute(k, v) { if (k === 'content') this.content = v; } };
  const doc = {
    hidden: false,
    documentElement: { dataset: {}, style: {} },
    querySelector: (sel) => (sel === 'meta[name="theme-color"]' ? meta : null),
    addEventListener: () => {},
  };
  const win = {
    localStorage: storage,
    matchMedia: () => media,
    addEventListener: () => {},
  };
  const btnListeners = {};
  const toggle = {
    innerHTML: '', title: '', attrs: {}, dataset: {},
    setAttribute(k, v) { this.attrs[k] = v; },
    addEventListener(type, fn) { (btnListeners[type] ||= []).push(fn); },
    click() { (btnListeners.click || []).forEach((fn) => fn({})); },
  };
  return {
    map, storage, doc, win, toggle, meta,
    setSystemDark(v) {
      media.matches = v;
      mediaListeners.forEach((fn) => fn({ matches: v }));
    },
  };
}

test('深色模式默认跟随系统并实时响应系统切换，手动切换后独立，循环回自动后恢复同步', () => {
  const env = makeThemeEnv(true);
  // 旧版 localStorage 里的固定主题不应再阻止跟随系统
  env.map.set('reading-theme-v2', 'dark');
  T.initTheme({ toggle: env.toggle, doc: env.doc, win: env.win });

  assert.equal(env.doc.documentElement.dataset.theme, 'dark');
  assert.equal(env.doc.documentElement.style.colorScheme, 'dark');
  assert.equal(env.meta.content, '#0e0e10');
  assert.equal(env.toggle.dataset.themeMode, 'auto');

  env.setSystemDark(false);
  assert.equal(env.doc.documentElement.dataset.theme, 'light');
  assert.equal(env.meta.content, '#f4f5f7');

  // 手动切浅色 → 系统再切深色也不跟随
  env.toggle.click();
  assert.equal(env.storage.getItem('reading-theme-mode'), 'light');
  env.setSystemDark(true);
  assert.equal(env.doc.documentElement.dataset.theme, 'light');

  // 再点 → 深色 → 再点 → 恢复跟随系统
  env.toggle.click();
  assert.equal(env.doc.documentElement.dataset.theme, 'dark');
  env.setSystemDark(false);
  assert.equal(env.doc.documentElement.dataset.theme, 'dark');

  env.toggle.click();
  assert.equal(env.storage.getItem('reading-theme-mode'), 'auto');
  assert.equal(env.doc.documentElement.dataset.theme, 'light');
  env.setSystemDark(true);
  assert.equal(env.doc.documentElement.dataset.theme, 'dark');
});

test('index.html 内置首屏防闪脚本与 color-scheme 声明', () => {
  const html = fs.readFileSync(path.join(pubDir, 'index.html'), 'utf8');
  assert.ok(html.includes('name="color-scheme"'));
  assert.ok(html.includes('prefers-color-scheme: dark'));
  assert.ok(html.indexOf('reading-theme-mode') < html.indexOf('styles.css'));
});

test('品牌 Logo 使用彩色独角兽、书与地球，并覆盖页头、图表与空状态', () => {
  const html = fs.readFileSync(path.join(pubDir, 'index.html'), 'utf8');
  const logo = fs.readFileSync(path.join(pubDir, 'assets', 'logo.svg'), 'utf8');
  const mark = fs.readFileSync(path.join(pubDir, 'assets', 'logo-mark.svg'), 'utf8');

  assert.ok(html.includes('<link rel="icon" type="image/svg+xml" href="./assets/logo.svg">'));
  assert.ok((html.match(/src="\.\/assets\/logo\.svg"/g) || []).length >= 3);
  assert.ok(html.includes('class="overview-watermark"'));
  assert.ok(html.includes('class="empty-logo"'));
  assert.ok(logo.includes('id="unicorn"'));
  assert.ok(logo.includes('id="globe"'));
  assert.ok(logo.includes('M24 77c15-3'));
  assert.ok(mark.includes('id="unicorn"'));
  assert.ok(logo.includes('#f6a8c9'));
  assert.ok(logo.includes('#80d8e8'));
  assert.ok(logo.includes('#ffd166'));
});
