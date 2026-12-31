/**
 * 渲染层：只把公开脱敏数据变成 DOM。
 * 「每日一句」渲染的是后端三道自检通过的 dailyQuotes（仅所有人可见的公开想法与关联划线），
 * 所有文本一律经 esc() 转义后插入，绝不注入 HTML。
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
export function renderStats(el, data) {
  const stats = data.stats;
  if (!stats) { el.innerHTML = ''; return; }
  const ov = data.overview || { totalReadSeconds: 0, readDays: 0 };
  const items = [
    { value: fmtHoursValue(ov.totalReadSeconds), unit: '小时', label: '累计阅读时长' },
    { value: ov.readDays, unit: '天', label: '累计阅读天数' },
    { value: stats.total, unit: '本', label: '公开书目' },
    { value: stats.finished, unit: '本', label: '已读完' },
  ];
  el.innerHTML = items.map((it) => `
    <div class="stat-item">
      <div class="stat-value">${esc(it.value)}<span class="stat-unit">${esc(it.unit)}</span></div>
      <div class="stat-label">${esc(it.label)}</div>
    </div>`).join('');
}

export function renderYearTabs(el, years, selectedYear) {
  el.innerHTML = years.map((y) => `
    <button type="button" class="year-tab ${Number(y.year) === Number(selectedYear) ? 'active' : ''}"
            data-year="${esc(y.year)}">${esc(y.year)}</button>`).join('');
}

export function renderChips(el, stats, state) {
  if (!stats) return;
  const counts = { 全部: stats.total, 在读: stats.reading, 已读完: stats.finished };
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
/** 东八区（UTC+8）今天的日历日 YYYY-MM-DD，与后端 ts_date / 热力图日戳口径一致 */
export function todayIsoCn(nowMs = Date.now()) {
  return new Date(nowMs + 8 * 3600 * 1000).toISOString().slice(0, 10);
}

/**
 * 计算热力图可见窗口：只包含已经到达的日期（<= todayIso），未来日期与未到来的月份标签一律不生成。
 * 所有日期都按东八区日历日转成 UTC 午夜处理，不受访问者本地时区影响。
 */
export function buildHeatmapModel(year, dayMap, todayIso = todayIsoCn()) {
  year = Number(year);
  const dayMs = 86400000;
  const jan1 = Date.UTC(year, 0, 1);
  const dec31 = Date.UTC(year, 11, 31);
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(todayIso || ''));
  const todayMs = m ? Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3])) : dec31;
  // 周一为一周起点（与 GitHub / 微信读书热力图一致）
  const mondayOffset = (d) => (new Date(d).getUTCDay() + 6) % 7;
  const startMs = jan1 - mondayOffset(jan1) * dayMs;
  const fullEndMs = dec31 + (6 - mondayOffset(dec31)) * dayMs;
  const totalWeeks = Math.round((fullEndMs - startMs) / (dayMs * 7));

  const visibleEndMs = Math.min(dec31, todayMs);
  const visibleWeeks = visibleEndMs < jan1
    ? 0
    : Math.floor((visibleEndMs - startMs) / (dayMs * 7)) + 1;

  // 月份标签：只标 1 号已经到来的月份（即使月末与下月 1 号落在同一周，只要 1 号还没到就不标）
  const months = [];
  let lastLabelCol = -10;
  for (let mIdx = 0; mIdx < 12; mIdx += 1) {
    const firstOfMonth = Date.UTC(year, mIdx, 1);
    if (firstOfMonth > visibleEndMs) continue;
    const col = Math.floor((firstOfMonth - startMs) / dayMs / 7);
    if (col - lastLabelCol >= 2 || mIdx === 0) {
      months.push({ text: `${mIdx + 1}月`, col });
      lastLabelCol = col;
    }
  }

  const cells = [];
  const map = dayMap || {};
  for (let ts = startMs; ts <= visibleEndMs; ts += dayMs) {
    const d = new Date(ts);
    if (d.getUTCFullYear() !== year) continue; // 首列跨年的上一年尾巴不画
    const iso = d.toISOString().slice(0, 10);
    const col = Math.floor((ts - startMs) / (dayMs * 7));
    const row = Math.round((ts - startMs) / dayMs) % 7;
    const sec = Number(map[iso] || 0);
    const level = sec <= 0 ? 0 : sec < 900 ? 1 : sec < 1800 ? 2 : sec < 3600 ? 3 : 4;
    const mins = Math.round(sec / 60);
    const tip = sec > 0 ? `${iso} · 阅读 ${mins} 分钟` : `${iso} · 无阅读时长记录`;
    cells.push({ iso, col, row, sec, level, tip });
  }

  return {
    year,
    visibleEndMs,
    visibleWeeks,
    totalWeeks,
    months,
    cells,
    isCurrentYear: year === Number(String(todayIso).slice(0, 4)),
  };
}

export function renderHeatmap(els, yearObj, dayMap, selectedYear, todayIso = todayIsoCn()) {
  const model = buildHeatmapModel(selectedYear, dayMap, todayIso);
  const year = model.year;
  els.title.textContent = `${year} 年阅读热力图`;
  const totalSec = model.cells.reduce((sum, c) => sum + c.sec, 0);
  const activeDays = model.cells.reduce((n, c) => n + (c.sec > 0 ? 1 : 0), 0);
  const hours = (totalSec / 3600).toFixed(1);
  els.sub.textContent = model.isCurrentYear
    ? `截至今日已阅读 ${hours} 小时 · ${activeDays} 天有阅读记录`
    : `全年阅读 ${hours} 小时 · ${activeDays} 天有阅读记录`;
  els.readout.textContent = '悬停查看单日时长';
  els.readout.dataset.defaultText = els.readout.textContent;

  if (!model.visibleWeeks) {
    els.wrap.innerHTML = '<p class="panel-empty">该年份尚未到来。</p>';
    return;
  }

  const cell = 12, gap = 3, step = cell + gap, leftPad = 28, topPad = 22;
  const svgW = leftPad + model.visibleWeeks * step + 6;
  const svgH = topPad + 7 * step + 2;
  const parts = [];

  for (const mo of model.months) {
    parts.push(`<text x="${leftPad + mo.col * step}" y="13" class="hm-month-label">${esc(mo.text)}</text>`);
  }

  const dows = ['一', '', '三', '', '五', '', '日'];
  dows.forEach((label, r) => {
    if (label) parts.push(`<text x="0" y="${topPad + r * step + 10}" class="hm-dow-label">${label}</text>`);
  });

  for (const c of model.cells) {
    parts.push(
      `<rect x="${leftPad + c.col * step}" y="${topPad + c.row * step}" width="${cell}" height="${cell}" rx="2.5" ` +
      `class="hm-cell" data-level="${c.level}" data-tip="${esc(c.tip)}"><title>${esc(c.tip)}</title></rect>`
    );
  }

  const ariaLabel = model.isCurrentYear ? `${year} 年截至今日每日阅读时长热力图` : `${year} 年每日阅读时长热力图`;
  els.wrap.innerHTML =
    `<svg class="heatmap-svg" viewBox="0 0 ${svgW} ${svgH}" style="width:${svgW}px" role="img" aria-label="${esc(ariaLabel)}">${parts.join('')}</svg>`;
  // 窄屏横向滚动时默认定位到最近的月份（右端），避免首屏全是上半年空白
  const raf = typeof requestAnimationFrame === 'function' ? requestAnimationFrame : (fn) => fn();
  raf(() => {
    if (els.wrap.scrollWidth > els.wrap.clientWidth) {
      els.wrap.scrollLeft = els.wrap.scrollWidth;
    }
  });
}

export function renderMonthly(el, yearObj, selectedYear, todayIso = todayIsoCn()) {
  const year = Number(selectedYear);
  const isCurrentYear = year === Number(String(todayIso).slice(0, 4));
  const curMonthIdx = Number(String(todayIso).slice(5, 7)) - 1;
  const arr = (yearObj && yearObj.monthlySeconds) || new Array(12).fill(0);
  const maxSec = Math.max(...arr, 1);
  el.innerHTML = arr.map((rawSec, i) => {
    const future = isCurrentYear && i > curMonthIdx;
    const sec = future ? 0 : Number(rawSec || 0);
    if (future) {
      return `<div class="mb-col is-future" title="${year} 年 ${i + 1} 月 · 尚未到来">
      <div class="mb-val"></div>
      <div class="mb-track"></div>
      <div class="mb-label">${i + 1}月</div>
    </div>`;
    }
    const hVal = sec / 3600;
    const pct = sec > 0 ? Math.max(3, Math.round((sec / maxSec) * 100)) : 0;
    const tip = `${year} 年 ${i + 1} 月 · ${hVal.toFixed(1)} 小时（${fmtDuration(sec) === '—' ? '0 分钟' : fmtDuration(sec)}）`;
    const label = hVal >= 0.05 ? hVal.toFixed(1) : '';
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
  const top = catStats.slice(0, 6);
  const maxSec = Math.max(...top.map((c) => c.readingSeconds), 1);
  el.innerHTML = top.map((c, i) => {
    const pct = Math.max(2, Math.round((c.readingSeconds / maxSec) * 100));
    return `<div class="cat-row">
      <div class="cat-top"><span class="cat-name"><i class="cat-rank">${String(i + 1).padStart(2, '0')}</i>${esc(c.name)}</span><span class="cat-val">${esc(fmtHoursValue(c.readingSeconds))} 小时 · ${esc(c.bookCount)} 本</span></div>
      <div class="cat-track"><div class="cat-fill" style="width:${pct}%"></div></div>
    </div>`;
  }).join('');
}

/* ---------- bookshelf ---------- */
function progressBlock(b) {
  if (b.status === '在读') {
    const p = Math.min(100, Math.max(0, b.progress != null ? b.progress : 0));
    return `
      <div class="state-line accent">在读 · ${p}%</div>
      <div class="prog-track"><div class="prog-fill" style="width:${p}%"></div></div>`;
  }
  if (b.status === '已读完') {
    return `
      <div class="state-line">已读完</div>
      <div class="state-sub">${b.finishDate ? `${esc(b.finishDate)} 读完` : '已完成阅读'}</div>`;
  }
  const sub = b.progress != null && b.progress > 0 ? `曾读至 ${b.progress}%` : '暂未开读';
  return `
    <div class="state-line muted">闲置</div>
    <div class="state-sub faint">${esc(sub)}</div>`;
}

export function renderBooks(el, books, view, animate = false) {
  el.classList.toggle('list-view', view === 'list');
  el.innerHTML = books.map((b, index) => `
    <article class="book-card ${animate ? '' : 'no-anim'}" data-id="${esc(b.id)}" tabindex="0" role="button"
             ${animate ? `style="animation-delay:${Math.min(index, 12) * 20}ms"` : ''}
             aria-label="查看《${esc(b.title)}》详情">
      <div class="cover-wrap">${coverHtml(b)}</div>
      <div class="book-body">
        <div class="book-info-wrap">
          <div class="book-title" title="${esc(b.title)}">${esc(b.title)}</div>
          <div class="book-author" title="${esc(b.author || '')}">${esc(b.author || '作者未记录')}</div>
        </div>
        <div class="book-progress-box">${progressBlock(b)}</div>
        <div class="card-bottom">
          <span class="cat-text">${esc(b.category || '未分类')}</span>
          ${b.recommend != null ? `<span class="recommend-inline" title="微信读书公开推荐值">推荐值 ${esc(b.recommend)}%</span>` : ''}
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

/* ---------- 每日一句（仅公开池） ---------- */
export function renderDailyQuote(sectionEl, cardEl, pick, books = []) {
  if (!sectionEl || !cardEl) return;
  if (!pick || !pick.quote) {
    sectionEl.hidden = true;
    cardEl.innerHTML = '';
    return;
  }
  const q = pick.quote;
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(pick.dateIso || ''));
  const todayLabel = m ? `${Number(m[2])}月${Number(m[3])}日` : '';

  const passageHtml = (q.kind === '想法' && q.passage)
    ? `<div class="daily-passage"><span class="daily-passage-tag">划线原文</span><p>${esc(q.passage)}</p></div>`
    : '';

  const subParts = [];
  if (q.chapter) subParts.push(esc(q.chapter));
  if (q.date) subParts.push(`写于 ${esc(q.date)}`);

  const bookInShelf = (books || []).find((b) => String(b.id) === String(q.bookId));
  let actionHtml = '';
  if (bookInShelf) {
    actionHtml = `<button type="button" class="daily-book-link" data-open-book="${esc(bookInShelf.id)}">查看这本书 ›</button>`;
  } else if (/^https:\/\/weread\.qq\.com\//i.test(String(q.bookUrl || ''))) {
    actionHtml = `<a class="daily-book-link" href="${esc(q.bookUrl)}" target="_blank" rel="noopener noreferrer">微信读书 ↗</a>`;
  }

  cardEl.innerHTML = `
    <div class="daily-card-top">
      <span class="daily-kind">${esc(q.kind)}</span>
      ${todayLabel ? `<time class="daily-date" datetime="${esc(pick.dateIso)}">今日 · ${esc(todayLabel)}</time>` : ''}
    </div>
    <blockquote class="daily-text">${esc(q.text)}</blockquote>
    ${passageHtml}
    <div class="daily-source">
      <div class="daily-source-info">
        <div class="daily-source-main">—— 《${esc(q.bookTitle)}》${q.author ? `<span class="daily-author">${esc(q.author)}</span>` : ''}</div>
        ${subParts.length ? `<div class="daily-source-sub">${subParts.join(' · ')}</div>` : ''}
      </div>
      ${actionHtml}
    </div>`;
  sectionEl.hidden = false;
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
    book.publishDate ? ['出版时间', book.publishDate] : null,
    book.isbn ? ['ISBN', book.isbn] : null,
    book.categoryFull ? ['分类', book.categoryFull] : null,
    ['书架位置', book.onShelf ? '在当前书架中' : '已移出书架（保留阅读记录）'],
  ].filter(Boolean);

  el.innerHTML = `
    <div class="drawer-head">
      <span class="drawer-head-title">书籍详情</span>
      <button type="button" class="drawer-close" aria-label="关闭详情" title="关闭">×</button>
    </div>
    <div class="drawer-body">
      <div class="detail-hero">
        ${cover}
        <div class="detail-hero-info">
          <span class="detail-status" data-status="${esc(book.status)}">${esc(book.status)}</span>
          <h2 class="detail-title">${esc(book.title)}</h2>
          <p class="detail-author">${esc(book.author || '作者未记录')}${book.translator ? ` · ${esc(book.translator)} 译` : ''}</p>
          ${book.publisher ? `<p class="detail-publisher">${esc(book.publisher)}</p>` : ''}
        </div>
      </div>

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
        ${book.url ? `<a class="primary-link" href="${esc(book.url)}" target="_blank" rel="noopener noreferrer">在微信读书中查看 ↗</a>` : ''}
      </div>
      <p class="drawer-privacy-note">书籍详情仅展示公开书目信息；「每日一句」卡片仅选自微信读书所有人可见的公开内容。</p>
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
