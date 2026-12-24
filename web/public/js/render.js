/**
 * 渲染层：只把公开脱敏数据变成 DOM。这里没有任何书评 / 想法 / 划线展示逻辑。
 */

import { categoriesOf } from './store.js';

const esc = (value) => String(value ?? '').replace(/[&<>"']/g, (c) => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
}[c]));

export function fmtHoursValue(seconds) {
  const h = (Number(seconds) || 0) / 3600;
  return h >= 100 ? String(Math.round(h)) : h.toFixed(1);
}

export function fmtDuration(seconds) {
  const sec = Number(seconds) || 0;
  if (sec <= 0) return '—';
  if (sec < 3600) return `${Math.max(1, Math.round(sec / 60))} 分钟`;
  const h = Math.floor(sec / 3600);
  const m = Math.round((sec % 3600) / 60);
  return m ? `${h} 小时 ${m} 分` : `${h} 小时`;
}

export function fmtCount(n) {
  const v = Number(n) || 0;
  if (v >= 10000) return `${(v / 10000).toFixed(1).replace(/\.0$/, '')} 万`;
  return String(v);
}

const TAG_HUES = ['sage', 'sky', 'apricot', 'lavender', 'rose', 'teal'];
function hueForCategory(cat) {
  if (!cat) return 'sage';
  let h = 0;
  for (const ch of String(cat)) h = (h * 31 + ch.codePointAt(0)) >>> 0;
  return TAG_HUES[h % TAG_HUES.length];
}

function coverSrc(book) {
  if (book.coverLocal) return book.coverLocal; // 相对路径 covers/xxx.jpg，根路径与子路径托管均兼容
  if (book.cover) return book.cover;
  return null;
}

function coverHtml(book, cls = '') {
  const url = coverSrc(book);
  if (!url) return `<div class="cover-fallback ${cls}">${esc(book.title.slice(0, 1))}</div>`;
  return `<img class="${cls}" src="${esc(url)}" alt="《${esc(book.title)}》封面" loading="lazy">`;
}

export function renderSkeleton(el, count = 12) {
  el.innerHTML = Array.from({ length: count }, () => `
    <div class="skeleton-card"><div class="sk-cover"></div>
      <div class="sk-line"></div><div class="sk-line short"></div></div>`).join('');
}

/* ---------- stats & filters ---------- */
export function renderStats(el, data, state) {
  const stats = data.stats;
  if (!stats) { el.innerHTML = ''; return; }
  const ov = data.overview || { totalReadSeconds: 0, readDays: 0 };
  const items = [
    { key: '全部', value: stats.total, unit: '本', label: '收录书目', clickable: true },
    { key: '已读完', value: stats.finished, unit: '本', label: '已读完', clickable: true },
    { key: '在读', value: stats.reading, unit: '本', label: '在读', clickable: true },
    { key: '闲置', value: stats.idle, unit: '本', label: '闲置', clickable: true },
    { key: 'hours', value: fmtHoursValue(ov.totalReadSeconds), unit: '小时', label: `累计阅读 · 共 ${ov.readDays} 天`, clickable: false },
    { key: 'days', value: ov.readDays, unit: '天', label: '阅读天数（微信读书）', clickable: false },
  ];
  el.innerHTML = items.map((it) => {
    const active = it.clickable && state.status === it.key;
    return `<div class="stat-card ${it.clickable ? 'clickable' : ''} ${active ? 'active' : ''}"
                 ${it.clickable ? `data-status="${esc(it.key)}" role="button" tabindex="0"` : ''}>
      <div class="stat-value">${esc(it.value)}<small>${esc(it.unit)}</small></div>
      <div class="stat-label">${esc(it.label)}</div>
    </div>`;
  }).join('');
}

export function renderYearTabs(el, years, selectedYear) {
  el.innerHTML = years.map((y) => `
    <button type="button" class="year-tab ${Number(y.year) === Number(selectedYear) ? 'active' : ''}"
            data-year="${esc(y.year)}">${esc(y.year)}</button>`).join('');
}

export function renderChips(el, stats, state) {
  if (!stats) return;
  const counts = { 全部: stats.total, 在读: stats.reading, 闲置: stats.idle, 已读完: stats.finished };
  el.innerHTML = Object.entries(counts).map(([name, n]) => `
    <button type="button" class="chip ${state.status === name ? 'active' : ''}"
            data-status="${esc(name)}">${esc(name)}<span class="chip-count">${n}</span></button>`).join('');
}

export function renderCategorySelect(el, books, selected) {
  const cats = categoriesOf(books);
  el.innerHTML = `<option value="">全部分类</option>` + cats.map((c) =>
    `<option value="${esc(c)}" ${c === selected ? 'selected' : ''}>${esc(c)}</option>`).join('');
  el.value = selected || '';
}

export function renderSelectOptions(el, options, selected) {
  el.innerHTML = options.map((o) =>
    `<option value="${esc(o.value)}" ${String(o.value) === String(selected) ? 'selected' : ''}>${esc(o.label)}</option>`).join('');
  el.value = String(selected);
}

/* ---------- charts ---------- */
export function renderHeatmap(els, yearObj, dayMap, selectedYear) {
  const year = Number(selectedYear);
  els.title.textContent = `${year} 年阅读热力图`;
  const hours = (Number(yearObj?.seconds || 0) / 3600).toFixed(1);
  els.sub.textContent = `全年阅读 ${hours} 小时 · ${yearObj?.days || 0} 天有阅读记录`;
  els.readout.textContent = '悬停查看单日时长';
  els.readout.dataset.defaultText = els.readout.textContent;

  const cell = 11, gap = 3, step = cell + gap, leftPad = 28, topPad = 22;
  const dayMs = 86400000;
  const jan1 = Date.UTC(year, 0, 1);
  const dec31 = Date.UTC(year, 11, 31);
  // 周一为一周起点（东八区日历日，直接用 UTC 午夜构造日期避免浏览器本地时区干扰）
  const mondayOffset = (d) => (new Date(d).getUTCDay() + 6) % 7;
  const startMs = jan1 - mondayOffset(jan1) * dayMs;
  const endMs = dec31 + (6 - mondayOffset(dec31)) * dayMs;
  const totalDays = Math.round((endMs - startMs) / dayMs) + 1;
  const weeks = totalDays / 7;

  const svgW = leftPad + weeks * step + 6;
  const svgH = topPad + 7 * step + 2;
  const parts = [];

  // 月份标签：每月 1 号所在的周列
  let lastLabelCol = -10;
  for (let m = 0; m < 12; m += 1) {
    const firstOfMonth = Date.UTC(year, m, 1);
    const col = Math.floor((firstOfMonth - startMs) / dayMs / 7);
    if (col - lastLabelCol >= 2 || m === 0) {
      parts.push(`<text x="${leftPad + col * step}" y="13" class="hm-month-label">${m + 1}月</text>`);
      lastLabelCol = col;
    }
  }

  const dows = ['一', '', '三', '', '五', '', '日'];
  dows.forEach((label, r) => {
    if (label) parts.push(`<text x="0" y="${topPad + r * step + 9}" class="hm-dow-label">${label}</text>`);
  });

  const map = dayMap || {};
  for (let w = 0; w < weeks; w += 1) {
    for (let r = 0; r < 7; r += 1) {
      const ts = startMs + (w * 7 + r) * dayMs;
      const d = new Date(ts);
      if (d.getUTCFullYear() !== year) continue;
      const iso = d.toISOString().slice(0, 10);
      const sec = Number(map[iso] || 0);
      const level = sec <= 0 ? 0 : sec < 900 ? 1 : sec < 1800 ? 2 : sec < 3600 ? 3 : 4;
      const mins = Math.round(sec / 60);
      const tip = sec > 0 ? `${iso} · 阅读 ${mins} 分钟` : `${iso} · 无阅读时长记录`;
      parts.push(
        `<rect x="${leftPad + w * step}" y="${topPad + r * step}" width="${cell}" height="${cell}" rx="2.5" ` +
        `class="hm-cell" data-level="${level}" data-tip="${esc(tip)}"><title>${esc(tip)}</title></rect>`
      );
    }
  }

  els.wrap.innerHTML =
    `<svg class="heatmap-svg" viewBox="0 0 ${svgW} ${svgH}" width="${svgW}" height="${svgH}" role="img" aria-label="${year} 年每日阅读时长热力图">${parts.join('')}</svg>`;
}

export function renderMonthly(el, yearObj, selectedYear) {
  const year = Number(selectedYear);
  const arr = (yearObj && yearObj.monthlySeconds) || new Array(12).fill(0);
  const maxSec = Math.max(...arr, 1);
  el.innerHTML = arr.map((sec, i) => {
    const hVal = (sec / 3600);
    const pct = sec > 0 ? Math.max(3, Math.round((sec / maxSec) * 100)) : 0;
    const tip = `${year} 年 ${i + 1} 月 · ${hVal.toFixed(1)} 小时（${fmtDuration(sec) === '—' ? '0 分钟' : fmtDuration(sec)}）`;
    const label = hVal >= 0.05 ? hVal.toFixed(1) : (sec > 0 ? '' : '');
    return `<div class="mb-col" title="${esc(tip)}">
      <div class="mb-val">${esc(label)}</div>
      <div class="mb-track"><div class="mb-bar ${sec > 0 ? 'has-value' : ''}" style="height:${pct}%"></div></div>
      <div class="mb-label">${i + 1}月</div>
    </div>`;
  }).join('');
}

export function renderCategoryBars(el, catStats) {
  if (!catStats || !catStats.length) {
    el.innerHTML = '<p class="panel-empty">暂无分类统计数据。</p>';
    return;
  }
  const maxSec = Math.max(...catStats.map((c) => c.readingSeconds), 1);
  el.innerHTML = catStats.map((c) => {
    const pct = Math.max(2, Math.round((c.readingSeconds / maxSec) * 100));
    return `<div class="cat-row">
      <div class="cat-top"><span class="cat-name">${esc(c.name)}</span><span class="cat-val">${esc(fmtHoursValue(c.readingSeconds))} 小时 · ${esc(c.bookCount)} 本</span></div>
      <div class="cat-track"><div class="cat-fill" style="width:${pct}%"></div></div>
    </div>`;
  }).join('');
}

/* ---------- bookshelf ---------- */
function progressBlock(b) {
  if (b.status === '在读') {
    const p = b.progress != null ? b.progress : 0;
    return `<div class="prog-wrap">
      <div class="prog-track"><div class="prog-fill" style="width:${Math.min(100, Math.max(0, p))}%"></div></div>
      <div class="prog-meta"><span>进度 ${esc(p)}%</span><span>${b.readingSeconds > 0 ? `读了 ${esc(fmtDuration(b.readingSeconds))}` : ''}</span></div>
    </div>`;
  }
  if (b.status === '已读完') {
    return `<div class="finish-meta">
      <div class="finish-date">✓ ${b.finishDate ? `${esc(b.finishDate)} 读完` : '已读完'}</div>
      ${b.readingSeconds > 0 ? `<div class="sub-meta">用时 ${esc(fmtDuration(b.readingSeconds))}</div>` : ''}
    </div>`;
  }
  if (b.progress != null && b.progress > 0) {
    return `<div class="pending-meta">书架闲置中 · 曾翻至 ${esc(b.progress)}%</div>`;
  }
  return `<div class="pending-meta">书架闲置中 · 暂未开读</div>`;
}

export function renderBooks(el, books, view, animate = false) {
  el.classList.toggle('list-view', view === 'list');
  el.innerHTML = books.map((b, index) => `
    <article class="book-card ${animate ? '' : 'no-anim'}" data-id="${esc(b.id)}" tabindex="0" role="button"
             ${animate ? `style="animation-delay:${Math.min(index, 12) * 20}ms"` : ''}
             aria-label="查看《${esc(b.title)}》详情">
      <div class="cover-wrap">
        <span class="status-badge" data-status="${esc(b.status)}">${esc(b.status)}</span>
        ${coverHtml(b)}
      </div>
      <div class="book-body">
        <div class="book-info-wrap">
          <div class="book-title" title="${esc(b.title)}">${esc(b.title)}</div>
          <div class="book-author" title="${esc(b.author || '')}">${esc(b.author || '作者未记录')}</div>
        </div>
        <div class="book-progress-box">${progressBlock(b)}</div>
        <div class="card-bottom">
          <span class="category-tag" data-hue="${hueForCategory(b.category)}">${esc(b.category || '未分类')}</span>
          ${b.recommend != null ? `<span class="recommend-tag" title="微信读书公开推荐值">推荐 ${esc(b.recommend)}%</span>` : '<span></span>'}
        </div>
      </div>
      <span class="row-arrow" aria-hidden="true">›</span>
    </article>`).join('');
}

export function renderResult(el, state, total, allCount) {
  const filtered = Boolean(
    state.q || state.status !== '全部' || state.category || state.minRecommend || state.sort !== 'default'
  );
  el.innerHTML = `显示 <b>${total}</b> / ${allCount} 本${filtered ? ' · 已筛选' : ''}`;
}

export function renderOrigin(el, meta) {
  if (!meta) { el.textContent = ''; return; }
  el.className = 'origin-badge';
  el.textContent = `数据备份于 ${meta.backupAt || '未知'}`;
  el.title = `来源：微信读书私有备份 ${meta.sourceName || ''}（脱敏后生成于 ${meta.generatedAt || ''}）`;
}

export function renderFooterMeta(el, meta, generatedAt) {
  if (!meta) return;
  el.textContent = `备份于 ${meta.backupAt || '未知'} · 快照生成 ${generatedAt || '未知'}`;
}

/* ---------- drawer ---------- */
export function renderDrawer(el, book) {
  const url = coverSrc(book);
  const cover = url
    ? `<img class="drawer-cover" src="${esc(url)}" alt="《${esc(book.title)}》封面">`
    : `<div class="drawer-cover-fallback">${esc(book.title.slice(0, 1))}</div>`;

  const infoCells = [
    { label: '阅读状态', value: book.status },
    { label: '阅读进度', value: book.status === '已读完' ? '已完成' : (book.progress != null ? `${book.progress}%` : '—') },
    { label: '累计阅读时长', value: fmtDuration(book.readingSeconds) },
    { label: book.status === '已读完' ? '读完日期' : '最近阅读', value: (book.status === '已读完' ? book.finishDate : book.lastReadDate) || '—' },
  ];

  const metaRows = [
    book.publisher ? ['出版社', book.publisher] : null,
    book.publishDate ? ['出版时间', book.publishDate] : null,
    book.isbn ? ['ISBN', book.isbn] : null,
    book.categoryFull ? ['分类', book.categoryFull] : null,
    ['书架位置', book.onShelf ? '在当前书架中' : '已移出书架（保留阅读记录）'],
  ].filter(Boolean);

  el.innerHTML = `
    <div class="drawer-head"><button type="button" class="drawer-close" aria-label="关闭详情">×</button></div>
    <div class="drawer-body">
      ${cover}
      <h2 class="detail-title">${esc(book.title)}</h2>
      <p class="detail-author">${esc(book.author || '作者未记录')}${book.translator ? ` · ${esc(book.translator)} 译` : ''}</p>

      ${book.recommend != null ? `<div class="recommend-box">
        <div class="recommend-left">
          <span class="recommend-label-top">微信读书公开推荐值</span>
          <div class="recommend-big">${esc(book.recommend)}%${book.recommendTitle ? `<span class="recommend-badge">${esc(book.recommendTitle)}</span>` : ''}</div>
        </div>
        ${book.recommendCount ? `<div class="recommend-count">${esc(fmtCount(book.recommendCount))} 人点评</div>` : ''}
      </div>` : ''}

      <div class="detail-grid">
        ${infoCells.map((c) => `<div class="detail-item"><span class="detail-label">${esc(c.label)}</span><div class="detail-value">${esc(c.value)}</div></div>`).join('')}
      </div>

      <dl class="detail-meta-list">
        ${metaRows.map(([k, v]) => `<div class="meta-row"><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join('')}
      </dl>

      ${book.intro ? `<h3 class="detail-section-title">内容简介 <span class="src-tag">出版社公开简介</span></h3>
      <div class="detail-intro">${esc(book.intro)}</div>` : ''}

      <div class="detail-links">
        ${book.url ? `<a class="primary-link" href="${esc(book.url)}" target="_blank" rel="noopener noreferrer">在微信读书查看 ↗</a>` : ''}
      </div>
      <p class="drawer-privacy-note">个人书评、想法、划线与笔记不会在此展示。</p>
    </div>`;
}

export function showEmpty(el, emptyEl, isEmpty) {
  emptyEl.hidden = !isEmpty;
  el.hidden = isEmpty;
}

export function showError(el, message) {
  el.hidden = false;
  el.innerHTML = `<p>${esc(message)}</p><button type="button" id="retryLoad">重试</button>`;
}

let toastTimer = null;
export function toast(el, message) {
  clearTimeout(toastTimer);
  el.textContent = message;
  el.hidden = false;
  requestAnimationFrame(() => el.classList.add('show'));
  toastTimer = setTimeout(() => {
    el.classList.remove('show');
    setTimeout(() => { el.hidden = true; }, 260);
  }, 2600);
}
