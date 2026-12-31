/**
 * 状态层：筛选、排序、年份与视图状态集中管理，并与 URL query 双向同步。
 */

export const DEFAULTS = Object.freeze({
  q: '',
  status: '全部',
  category: '',
  minRecommend: 0,
  sort: 'default',
  view: 'grid',
  year: null, // null 表示跟随最新年份
});

const PARAM = {
  q: 'q',
  status: 'status',
  category: 'cat',
  minRecommend: 'rec',
  sort: 'sort',
  view: 'view',
  year: 'year',
};

export const SORT_OPTIONS = [
  { value: 'default', label: '默认排序' },
  { value: 'recent', label: '最近阅读' },
  { value: 'finish', label: '最近读完' },
  { value: 'duration', label: '时长最长' },
  { value: 'recommend', label: '推荐最高' },
  { value: 'title', label: '按书名' },
];

export const RECOMMEND_OPTIONS = [
  { value: 0, label: '全部推荐值' },
  { value: 80, label: '推荐 ≥80%' },
  { value: 70, label: '推荐 ≥70%' },
  { value: 60, label: '推荐 ≥60%' },
];

const VALID_STATUS = new Set(['全部', '已读完', '在读']);

function readUrl() {
  const p = new URLSearchParams(window.location.search);
  const state = { ...DEFAULTS };
  for (const [key, param] of Object.entries(PARAM)) {
    if (!p.has(param)) continue;
    const raw = p.get(param);
    if (key === 'minRecommend') state[key] = Number(raw) || 0;
    else if (key === 'year') state[key] = Number(raw) || null;
    else state[key] = raw;
  }
  if (!VALID_STATUS.has(state.status)) state.status = '全部';
  if (!SORT_OPTIONS.some((o) => o.value === state.sort)) state.sort = 'default';
  if (!['grid', 'list'].includes(state.view)) state.view = 'grid';
  return state;
}

function writeUrl(state) {
  const url = new URL(window.location.href);
  for (const [key, param] of Object.entries(PARAM)) {
    const value = state[key];
    const isDefault = value === DEFAULTS[key] || !value;
    if (isDefault) url.searchParams.delete(param);
    else url.searchParams.set(param, String(value));
  }
  const next = `${url.pathname}${url.search}${url.hash}`;
  if (next !== `${window.location.pathname}${window.location.search}${window.location.hash}`) {
    window.history.replaceState(null, '', next);
  }
}

const collator = new Intl.Collator('zh-CN');
const STATUS_RANK = { 在读: 0, 已读完: 1 };

/** 与后端 server.js queryBooks 保持一致的筛选 / 排序逻辑，本地即时执行 */
export function select(state, books) {
  const q = state.q.trim().toLowerCase();
  const minRec = Number(state.minRecommend || 0);
  const out = books.filter((b) => {
    if (state.status !== '全部' && b.status !== state.status) return false;
    if (state.category && b.category !== state.category) return false;
    if (minRec && (b.recommend == null || b.recommend < minRec)) return false;
    if (q) {
      const hay = [b.title, b.author, b.translator, b.publisher, b.category, b.categoryFull]
        .filter(Boolean).join(' ').toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  if (state.sort === 'recommend') {
    out.sort((a, b) => (b.recommend ?? -1) - (a.recommend ?? -1) || collator.compare(a.title, b.title));
  } else if (state.sort === 'title') {
    out.sort((a, b) => collator.compare(a.title, b.title));
  } else if (state.sort === 'finish') {
    out.sort((a, b) => String(b.finishDate || '').localeCompare(String(a.finishDate || '')));
  } else if (state.sort === 'recent') {
    out.sort((a, b) => String(b.lastReadDate || '').localeCompare(String(a.lastReadDate || '')));
  } else if (state.sort === 'duration') {
    out.sort((a, b) => (b.readingSeconds || 0) - (a.readingSeconds || 0));
  } else {
    out.sort((a, b) => {
      const r = (STATUS_RANK[a.status] ?? 9) - (STATUS_RANK[b.status] ?? 9);
      if (r !== 0) return r;
      if (a.status === '已读完') return String(b.finishDate || '').localeCompare(String(a.finishDate || ''));
      return String(b.lastReadDate || '').localeCompare(String(a.lastReadDate || ''));
    });
  }
  return out;
}

export function categoriesOf(books) {
  return [...new Set(books.map((b) => b.category).filter(Boolean))].sort(collator.compare);
}

export function createStore() {
  let state = readUrl();
  let data = { books: [], stats: null, overview: null, meta: null, years: [], categoryStats: [], heatmaps: {} };
  const listeners = new Set();
  const notify = () => listeners.forEach((fn) => fn(state, data));

  return {
    getState: () => ({ ...state }),
    getData: () => data,
    subscribe(fn) { listeners.add(fn); return () => listeners.delete(fn); },
    setState(patch, { syncUrl = true } = {}) {
      const next = { ...state, ...patch };
      if (JSON.stringify(next) === JSON.stringify(state)) return;
      state = next;
      if (syncUrl) writeUrl(state);
      notify();
    },
    setData(payload) {
      data = {
        books: payload.books || [],
        stats: payload.stats || null,
        overview: payload.overview || null,
        meta: payload.meta || null,
        generatedAt: payload.generatedAt || null,
        years: payload.years || [],
        categoryStats: payload.categoryStats || [],
        heatmaps: payload.heatmaps || {},
        dailyQuotes: payload.dailyQuotes || [],
      };
      if (!state.year && data.years.length) {
        state.year = data.years[0].year;
      }
    },
    reset() {
      state = { ...DEFAULTS, year: state.year };
      writeUrl(state);
      notify();
    },
    syncFromUrl() {
      state = readUrl();
      if (!state.year && data.years.length) state.year = data.years[0].year;
      notify();
    },
  };
}
