/**
 * 每日一句：按东八区（UTC+8）日期从后端已校验的公开池里做「确定性随机抽取」。
 * - 候选池由后端每次从最新 weread_backup 同步时动态重建：之后新增的想法及其划线原文，
 *   只要满足公开口径（所有人可见、非私密书架电子书），下次同步后自动进入本池参与抽取。
 * - 同一东八区日历日 + 同一候选池，所有访问者抽到同一条；跨零点自动重抽，不依赖快照当天是否重推。
 * - 避免与昨天抽到同一条；offset 仅供「换一句」在当前会话临时顺延，刷新页面回到今日默认结果。
 */

const DAY_MS = 86400000;
const VALID_KINDS = new Set(['划线', '想法']);

export function todayIsoCn(nowMs = Date.now()) {
  return new Date(nowMs + 8 * 3600 * 1000).toISOString().slice(0, 10);
}

function msFromIso(iso) {
  const y = Number(iso.slice(0, 4));
  const m = Number(iso.slice(5, 7));
  const d = Number(iso.slice(8, 10));
  return Date.UTC(y, m - 1, d);
}

/** 稳定字符串哈希（FNV-1a 32bit），让日期散列到候选池任意位置；池子扩大后新条目立即有均等机会被抽中 */
export function hashSeed(text) {
  let h = 0x811c9dc5;
  const s = String(text || '');
  for (let i = 0; i < s.length; i += 1) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 0x01000193) >>> 0;
  }
  return h >>> 0;
}

export function isValidDailyQuote(q) {
  return Boolean(
    q && typeof q === 'object'
    && VALID_KINDS.has(q.kind)
    && typeof q.text === 'string' && q.text.trim().length > 0
    && typeof q.bookTitle === 'string' && q.bookTitle.trim().length > 0
  );
}

const _pickCache = new Map(); // `${poolSize}:${dateIso}` -> 当日实际选中的下标（避免连续重复）

function pickIndexForDate(dateIso, n) {
  const cacheKey = `${n}:${dateIso}`;
  if (_pickCache.has(cacheKey)) return _pickCache.get(cacheKey);

  const anchorMs = Date.UTC(2026, 0, 1); // 2026-01-01（东八区日历日对应的 UTC 午夜序列）
  const targetMs = msFromIso(dateIso);
  if (targetMs < anchorMs || (targetMs - anchorMs) / DAY_MS > 20000) {
    const fallback = hashSeed(`reading-daily:${dateIso}`) % n;
    _pickCache.set(cacheKey, fallback);
    return fallback;
  }

  let prev = -1;
  for (let t = anchorMs; t <= targetMs; t += DAY_MS) {
    const iso = new Date(t).toISOString().slice(0, 10);
    const k = `${n}:${iso}`;
    if (_pickCache.has(k)) {
      prev = _pickCache.get(k);
      continue;
    }
    let idx = hashSeed(`reading-daily:${iso}`) % n;
    if (n > 1 && idx === prev) idx = (idx + 1) % n;
    _pickCache.set(k, idx);
    prev = idx;
  }
  return prev;
}

export function selectDailyQuote(quotes, { nowMs = Date.now(), offset = 0 } = {}) {
  const list = (Array.isArray(quotes) ? quotes : []).filter(isValidDailyQuote);
  if (!list.length) return null;
  const dateIso = todayIsoCn(nowMs);
  const n = list.length;
  const baseIndex = pickIndexForDate(dateIso, n);

  const off = Number.isFinite(Number(offset)) ? Math.trunc(Number(offset)) : 0;
  const index = (((baseIndex + off) % n) + n) % n;
  return { quote: list[index], index, total: n, dateIso };
}
