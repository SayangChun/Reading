/** 入口：连接数据层、状态层与渲染层，绑定全部交互。 */

import { fetchDataset } from './api.js';
import { createStore, select, SORT_OPTIONS, RECOMMEND_OPTIONS } from './store.js';
import * as R from './render.js';

const $ = (id) => document.getElementById(id);
const els = {
  stats: $('stats'), yearTabs: $('yearTabs'), chips: $('statusChips'), grid: $('bookGrid'), empty: $('empty'),
  errorBox: $('errorBox'), search: $('search'), clearSearch: $('clearSearch'),
  category: $('categoryFilter'), recommend: $('recommendFilter'), sort: $('sortBy'),
  result: $('resultCount'), origin: $('dataOrigin'),
  hmTitle: $('heatmapTitle'), hmSub: $('heatmapSub'), hmWrap: $('heatmapWrap'), hmReadout: $('hmReadout'),
  monthlyChart: $('monthlyChart'), categoryBars: $('categoryBars'),
  footerMeta: $('footerMeta'), themeToggle: $('themeToggle'), refreshBtn: $('refreshBtn'),
  drawer: $('drawer'), backdrop: $('drawerBackdrop'), toast: $('toast'),
};

const store = createStore();
let firstPaint = true;
let loading = false;
let lastFocus = null;

/* ---------- theme ---------- */
const THEME_KEY = 'reading-theme-v2';
const SUN_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41"/></svg>';
const MOON_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>';
function applyTheme(theme, persist = true) {
  document.documentElement.dataset.theme = theme;
  els.themeToggle.innerHTML = theme === 'dark' ? SUN_SVG : MOON_SVG;
  els.themeToggle.title = theme === 'dark' ? '切换到浅色' : '切换到深色';
  els.themeToggle.setAttribute('aria-label', els.themeToggle.title);
  const metaTheme = document.querySelector('meta[name="theme-color"]');
  if (metaTheme) metaTheme.setAttribute('content', theme === 'dark' ? '#0e0e10' : '#f4f5f7');
  if (persist) {
    try { localStorage.setItem(THEME_KEY, theme); } catch { /* ignore */ }
  }
}
function initTheme() {
  let saved = null;
  try { saved = localStorage.getItem(THEME_KEY); } catch { /* ignore */ }
  applyTheme(saved === 'light' || saved === 'dark' ? saved : 'light', false);
}

/* ---------- render ---------- */
function renderCharts(data, state) {
  const years = data.years || [];
  if (!years.length) {
    els.hmTitle.textContent = '年度阅读热力图';
    els.hmSub.textContent = '暂无年度日阅读数据';
    els.hmWrap.innerHTML = '';
    els.monthlyChart.innerHTML = '';
    return;
  }
  const activeYear = years.some((y) => Number(y.year) === Number(state.year)) ? Number(state.year) : Number(years[0].year);
  const yearObj = years.find((y) => Number(y.year) === activeYear);
  R.renderYearTabs(els.yearTabs, years, activeYear);
  R.renderHeatmap({ title: els.hmTitle, sub: els.hmSub, wrap: els.hmWrap, readout: els.hmReadout },
    yearObj, (data.heatmaps || {})[String(activeYear)], activeYear);
  R.renderMonthly(els.monthlyChart, yearObj, activeYear);
}

function renderAll({ animate = false } = {}) {
  const state = store.getState();
  const data = store.getData();
  const books = data.books || [];
  const list = select(state, books);

  R.renderStats(els.stats, data, state);
  renderCharts(data, state);
  R.renderCategoryBars(els.categoryBars, data.categoryStats);
  R.renderChips(els.chips, data.stats, state);
  R.renderCategorySelect(els.category, books, state.category);

  if (els.search.value !== state.q) els.search.value = state.q;
  els.clearSearch.hidden = !state.q;
  els.recommend.value = String(state.minRecommend);
  els.sort.value = state.sort;
  document.querySelectorAll('.view-switch button').forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.view === state.view);
  });

  R.renderResult(els.result, state, list.length, books.length);
  R.renderOrigin(els.origin, data.meta);
  R.renderFooterMeta(els.footerMeta, data.meta, data.generatedAt);
  R.renderBooks(els.grid, list, state.view, animate);
  R.showEmpty(els.grid, els.empty, list.length === 0);
}

/* ---------- data ---------- */
async function load({ manual = false } = {}) {
  if (loading) return;
  loading = true;
  if (manual) els.refreshBtn.classList.add('spinning');
  try {
    const payload = await fetchDataset();
    store.setData(payload);
    els.errorBox.hidden = true;
    renderAll({ animate: firstPaint });
    firstPaint = false;
    if (manual) {
      R.toast(els.toast, `已重新加载 ${payload.books.length} 本公开书目 · 备份于 ${payload.meta?.backupAt || '未知'}`);
    }
    const match = window.location.hash.match(/^#book=(.+)$/);
    if (match) openDrawer(decodeURIComponent(match[1]), false);
  } catch (err) {
    els.grid.hidden = true;
    els.empty.hidden = true;
    R.showError(els.errorBox, `数据加载失败：${err.message}。服务仍在运行，可稍后重试。`);
  } finally {
    loading = false;
    els.refreshBtn.classList.remove('spinning');
  }
}

/* ---------- drawer ---------- */
function openDrawer(id, updateHash = true) {
  const book = store.getData().books.find((b) => b.id === id);
  if (!book) return;
  lastFocus = document.activeElement;
  R.renderDrawer(els.drawer, book);
  els.drawer.hidden = false;
  els.backdrop.hidden = false;
  document.body.classList.add('drawer-open');
  els.drawer.querySelector('.drawer-close')?.focus();
  if (updateHash) {
    window.history.replaceState(null, '', `${location.pathname}${location.search}#book=${encodeURIComponent(id)}`);
  }
}

function closeDrawer(updateHash = true) {
  if (els.drawer.hidden) return;
  els.drawer.hidden = true;
  els.backdrop.hidden = true;
  document.body.classList.remove('drawer-open');
  if (updateHash && location.hash.startsWith('#book=')) {
    window.history.replaceState(null, '', `${location.pathname}${location.search}`);
  }
  if (lastFocus instanceof HTMLElement) lastFocus.focus();
}

/* ---------- events ---------- */
function bindEvents() {
  let debounceTimer = null;
  els.search.addEventListener('input', (e) => {
    const value = e.target.value;
    clearTimeout(debounceTimer);
    debounceTimer = setTimeout(() => store.setState({ q: value }), 120);
  });
  els.clearSearch.addEventListener('click', () => {
    els.search.value = '';
    store.setState({ q: '' });
    els.search.focus();
  });

  const onStatusClick = (e) => {
    const target = e.target.closest('[data-status]');
    if (target) store.setState({ status: target.dataset.status });
  };
  els.chips.addEventListener('click', onStatusClick);

  els.yearTabs.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-year]');
    if (btn) store.setState({ year: Number(btn.dataset.year) });
  });

  els.hmWrap.addEventListener('mouseover', (e) => {
    const cell = e.target.closest('.hm-cell[data-tip]');
    if (cell) els.hmReadout.textContent = cell.dataset.tip;
  });
  els.hmWrap.addEventListener('mouseleave', () => {
    els.hmReadout.textContent = els.hmReadout.dataset.defaultText || '悬停查看单日时长';
  });

  els.category.addEventListener('change', (e) => store.setState({ category: e.target.value }));
  els.recommend.addEventListener('change', (e) => store.setState({ minRecommend: Number(e.target.value) }));
  els.sort.addEventListener('change', (e) => store.setState({ sort: e.target.value }));
  document.querySelectorAll('.view-switch button').forEach((btn) => {
    btn.addEventListener('click', () => store.setState({ view: btn.dataset.view }));
  });
  $('resetFilters').addEventListener('click', () => store.reset());
  els.errorBox.addEventListener('click', (e) => {
    if (e.target.id === 'retryLoad') load({ manual: true });
  });

  els.themeToggle.addEventListener('click', () => {
    applyTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark');
  });
  els.refreshBtn.addEventListener('click', () => load({ manual: true }));

  const onCardActivate = (e) => {
    const card = e.target.closest('.book-card');
    if (card) openDrawer(card.dataset.id);
  };
  els.grid.addEventListener('click', onCardActivate);
  els.grid.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' || e.key === ' ') {
      const card = e.target.closest('.book-card');
      if (card) { e.preventDefault(); openDrawer(card.dataset.id); }
    }
  });

  els.drawer.addEventListener('click', (e) => {
    if (e.target.closest('.drawer-close')) closeDrawer();
  });
  els.backdrop.addEventListener('click', () => closeDrawer());
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') closeDrawer();
  });

  // 封面加载失败时换成书名首字占位，避免破图
  document.addEventListener('error', (e) => {
    const img = e.target;
    if (!(img instanceof HTMLImageElement)) return;
    if (!img.closest('.cover-wrap, .drawer-body')) return;
    const fallback = document.createElement('div');
    fallback.className = img.classList.contains('drawer-cover') ? 'drawer-cover-fallback' : 'cover-fallback';
    fallback.textContent = (img.alt || '书').replace(/^《/, '').slice(0, 1) || '书';
    img.replaceWith(fallback);
  }, true);

  window.addEventListener('popstate', () => store.syncFromUrl());
  window.addEventListener('hashchange', () => {
    const match = location.hash.match(/^#book=(.+)$/);
    if (match) openDrawer(decodeURIComponent(match[1]), false);
    else closeDrawer(false);
  });
}

/* ---------- boot ---------- */
initTheme();
R.renderSelectOptions(els.recommend, RECOMMEND_OPTIONS, store.getState().minRecommend);
R.renderSelectOptions(els.sort, SORT_OPTIONS, store.getState().sort);
R.renderSkeleton(els.grid);
bindEvents();
store.subscribe(() => renderAll());
load();
