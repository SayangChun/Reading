'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const pubDir = path.join(__dirname, '..', 'public');
let R;
let T;
let D;

test.before(async () => {
  R = await import('../public/js/render.js');
  T = await import('../public/js/theme.js');
  D = await import('../public/js/daily.js');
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

/* ---------- 每日一句：确定性随机、日更、新条目自动入池、HTML 转义 ---------- */
function makeQuotes(n, tag = '') {
  return Array.from({ length: n }, (_, i) => ({
    id: `q${String(i + 1).padStart(3, '0')}`,
    kind: i % 2 === 0 ? '划线' : '想法',
    text: `${tag}第${i + 1}句原文内容`,
    passage: i % 2 === 1 ? `${tag}第${i + 1}句的划线原文` : null,
    bookId: String(3300047367 + (i % 4)),
    bookTitle: `测试书名${i % 4}`,
    author: `作者${i % 4}`,
    chapter: `第${i + 1}章`,
    date: '2025-07-11',
    bookUrl: `https://weread.qq.com/book-detail?type=1&v=${3300047367 + (i % 4)}`,
  }));
}

test('每日一句按东八区日期抽取：同天不变、不与昨天重复、覆盖整个池', () => {
  const quotes = makeQuotes(30);
  // 北京时间 2026-12-31 00:00:00 与 23:59:59
  const startOfDay = Date.UTC(2026, 11, 30, 16, 0, 0);
  const endOfDay = Date.UTC(2026, 11, 31, 15, 59, 59);
  const a = D.selectDailyQuote(quotes, { nowMs: startOfDay });
  const b = D.selectDailyQuote(quotes, { nowMs: endOfDay });
  assert.equal(a.dateIso, '2026-12-31');
  assert.equal(a.index, b.index);
  assert.equal(a.quote.id, b.quote.id);

  let prevIdx = -1;
  const seen = new Set();
  for (let day = 0; day < 120; day += 1) {
    const nowMs = startOfDay + day * 86400000;
    const pick = D.selectDailyQuote(quotes, { nowMs });
    assert.ok(pick && pick.index >= 0 && pick.index < 30);
    assert.notEqual(pick.index, prevIdx, `第 ${day} 天不应与前一天重复`);
    prevIdx = pick.index;
    seen.add(pick.index);
  }
  assert.equal(seen.size, 30, '120 天内应覆盖全部 30 条候选');
});

test('之后新增公开想法/划线进入候选池后，会立即参与随机抽取', () => {
  const base = makeQuotes(30, '旧-');
  const enlarged = [...base, ...makeQuotes(8, '新').map((q, i) => ({ ...q, id: `new${i}` }))];
  const start = Date.UTC(2027, 0, 1, 4, 0, 0);
  const seen = new Set();
  for (let day = 0; day < 300; day += 1) {
    const pick = D.selectDailyQuote(enlarged, { nowMs: start + day * 86400000 });
    assert.ok(pick.total === 38 && pick.index >= 0 && pick.index < 38);
    seen.add(pick.index);
  }
  const newHitCount = [...seen].filter((i) => i >= 30).length;
  assert.ok(newHitCount >= 4, `新增的 8 条候选应被随机抽到（300 天实际抽到其中 ${newHitCount} 个不同位置）`);
  assert.ok(seen.size >= 32, `扩充后的池子应被充分覆盖（实际覆盖 ${seen.size}/38）`);
});

test('每日一句空池、非法条目兜底与「换一句」偏移', () => {
  assert.equal(D.selectDailyQuote([]), null);
  assert.equal(D.selectDailyQuote(null), null);
  assert.equal(D.selectDailyQuote([{ kind: '想法', text: '' }, { kind: '私密', text: 'x' }]), null);

  const quotes = makeQuotes(10);
  const nowMs = Date.UTC(2026, 11, 31, 4, 0, 0);
  const base = D.selectDailyQuote(quotes, { nowMs });
  const plus1 = D.selectDailyQuote(quotes, { nowMs, offset: 1 });
  const minus1 = D.selectDailyQuote(quotes, { nowMs, offset: -1 });
  assert.equal(plus1.index, (base.index + 1) % 10);
  assert.equal(minus1.index, (base.index - 1 + 10) % 10);
});

test('renderDailyQuote 对想法/划线出处正确渲染并彻底转义 HTML 与非法链接', () => {
  const sectionEl = { hidden: true };
  const cardEl = { innerHTML: '' };

  R.renderDailyQuote(sectionEl, cardEl, null, []);
  assert.equal(sectionEl.hidden, true);
  assert.equal(cardEl.innerHTML, '');

  const evilQuote = {
    id: 'q001', kind: '想法',
    text: '<script>alert(1)</script>\n第二行想法',
    passage: '原文里的 <b>标签</b> 也应转义',
    bookId: '3300047367', bookTitle: '雪国 <img src=x>',
    author: '川端康成', chapter: '第一章', date: '2025-07-11',
    bookUrl: 'javascript:alert(1)',
  };
  R.renderDailyQuote(sectionEl, cardEl, { quote: evilQuote, dateIso: '2026-12-31' }, [{ id: '3300047367' }]);
  assert.equal(sectionEl.hidden, false);
  assert.ok(!cardEl.innerHTML.includes('<script>') && !cardEl.innerHTML.includes('<img'));
  assert.ok(cardEl.innerHTML.includes('&lt;script&gt;'));
  assert.ok(cardEl.innerHTML.includes('&lt;b&gt;'));
  assert.ok(!cardEl.innerHTML.includes('javascript:'));
  assert.ok(cardEl.innerHTML.includes('data-open-book="3300047367"'));
  assert.ok(cardEl.innerHTML.includes('划线原文'));
  assert.ok(cardEl.innerHTML.includes('今日 · 12月31日'));

  const hlQuote = { ...evilQuote, id: 'q002', kind: '划线', text: '纯划线展示', passage: null, bookId: '999', bookUrl: 'https://weread.qq.com/book-detail?type=1&v=999' };
  R.renderDailyQuote(sectionEl, cardEl, { quote: hlQuote, dateIso: '2026-12-31' }, []);
  assert.ok(cardEl.innerHTML.includes('纯划线展示'));
  assert.ok(!cardEl.innerHTML.includes('daily-passage-tag'), '划线类不重复显示原文块');
  assert.ok(cardEl.innerHTML.includes('href="https://weread.qq.com/book-detail?type=1&amp;v=999"'));

  const html = fs.readFileSync(path.join(pubDir, 'index.html'), 'utf8');
  assert.ok(html.includes('id="daily"') && html.includes('id="dailyCard"') && html.includes('id="dailyShuffle"'));
});
