'use strict';

/**
 * 读书无禁区 · 网站服务（零第三方依赖）
 *
 * 数据只来自本地脱敏快照 web/public/data/books.json（由 scripts/sync_weread.py 从
 * weread_backup 生成并做过隐私自检），封面来自本地 web/public/covers/。
 * 运行时绝不访问 GitHub 或任何外部接口，因此部署到任何单端口环境都能稳定工作。
 *
 * 同时前端保留静态回退（/data/books.json），所以 web/public/ 也能直接作为纯静态站点托管。
 */

const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');

const PORT = Number(process.env.PORT || 3000);
const ROOT = __dirname;
const PUBLIC_DIR = path.join(ROOT, 'public');
const DATA_FILE = path.join(PUBLIC_DIR, 'data', 'books.json');

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.png': 'image/png',
  '.webp': 'image/webp',
  '.ico': 'image/x-icon',
  '.woff2': 'font/woff2',
};

let memCache = null; // { mtimeMs, data }

function loadDataset() {
  const stat = fs.statSync(DATA_FILE);
  if (memCache && memCache.mtimeMs === stat.mtimeMs) return memCache.data;
  const raw = fs.readFileSync(DATA_FILE, 'utf8');
  const data = JSON.parse(raw);
  if (!data || !Array.isArray(data.books)) throw new Error('脱敏快照格式不正确');
  memCache = { mtimeMs: stat.mtimeMs, data };
  return data;
}

/** 与前端 store.js 相同的筛选排序逻辑，供直接调 API 的调用方使用 */
function queryBooks(books, query = {}) {
  const q = String(query.q || '').trim().toLowerCase();
  const status = String(query.status || '').trim();
  const category = String(query.category || '').trim();
  const minRecommend = Number(query.minRecommend || 0);
  const sort = String(query.sort || 'default');
  const collator = new Intl.Collator('zh-CN');

  let out = books.filter((b) => {
    if (status && status !== '全部' && b.status !== status) return false;
    if (category && b.category !== category) return false;
    if (minRecommend && (b.recommend == null || b.recommend < minRecommend)) return false;
    if (q) {
      const hay = [b.title, b.author, b.translator, b.publisher, b.category, b.categoryFull]
        .filter(Boolean).join(' ').toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  const rank = { 在读: 0, 已读完: 1, 闲置: 2 };
  if (sort === 'recommend') {
    out = out.slice().sort((a, b) => (b.recommend ?? -1) - (a.recommend ?? -1) || collator.compare(a.title, b.title));
  } else if (sort === 'title') {
    out = out.slice().sort((a, b) => collator.compare(a.title, b.title));
  } else if (sort === 'finish') {
    out = out.slice().sort((a, b) => String(b.finishDate || '').localeCompare(String(a.finishDate || '')));
  } else if (sort === 'recent') {
    out = out.slice().sort((a, b) => String(b.lastReadDate || '').localeCompare(String(a.lastReadDate || '')));
  } else if (sort === 'duration') {
    out = out.slice().sort((a, b) => (b.readingSeconds || 0) - (a.readingSeconds || 0));
  } else {
    out = out.slice().sort((a, b) => {
      const r = (rank[a.status] ?? 9) - (rank[b.status] ?? 9);
      if (r !== 0) return r;
      if (a.status === '已读完') return String(b.finishDate || '').localeCompare(String(a.finishDate || ''));
      return String(b.lastReadDate || '').localeCompare(String(a.lastReadDate || ''));
    });
  }
  return out;
}

function commonHeaders(extra = {}) {
  return {
    'X-Content-Type-Options': 'nosniff',
    'Referrer-Policy': 'no-referrer',
    'Access-Control-Allow-Origin': '*',
    ...extra,
  };
}

function sendJson(res, status, payload) {
  const body = JSON.stringify(payload);
  res.writeHead(status, commonHeaders({
    'Content-Type': MIME['.json'],
    'Content-Length': Buffer.byteLength(body),
    'Cache-Control': 'no-store',
  }));
  res.end(body);
}

function sendFile(res, filePath, cacheControl) {
  const ext = path.extname(filePath).toLowerCase();
  const stat = fs.statSync(filePath);
  res.writeHead(200, commonHeaders({
    'Content-Type': MIME[ext] || 'application/octet-stream',
    'Content-Length': stat.size,
    'Cache-Control': cacheControl || 'no-cache',
  }));
  fs.createReadStream(filePath).pipe(res);
}

function serveStatic(req, res, pathname) {
  let rel;
  try {
    rel = decodeURIComponent(pathname);
  } catch {
    res.writeHead(400, commonHeaders()); res.end('Bad request'); return;
  }
  if (rel === '/' || rel === '') rel = '/index.html';
  const target = path.resolve(PUBLIC_DIR, '.' + rel);
  if (!target.startsWith(PUBLIC_DIR + path.sep) && target !== path.join(PUBLIC_DIR, 'index.html')) {
    res.writeHead(403, commonHeaders()); res.end('Forbidden'); return;
  }
  if (fs.existsSync(target) && fs.statSync(target).isFile()) {
    const longCache = rel.startsWith('/covers/') || /\.(svg|woff2)$/.test(rel);
    sendFile(res, target, longCache ? 'public, max-age=86400' : 'no-cache');
    return;
  }
  // 只有无扩展名的前端路由才回退 index.html；缺失的图片/脚本必须返回 404
  if (!path.extname(rel)) {
    const index = path.join(PUBLIC_DIR, 'index.html');
    if (fs.existsSync(index)) { sendFile(res, index, 'no-cache'); return; }
  }
  res.writeHead(404, commonHeaders({ 'Content-Type': 'text/plain; charset=utf-8' }));
  res.end('Not found');
}

function handleApi(req, res, url) {
  const pathname = url.pathname;
  if (req.method === 'OPTIONS') {
    res.writeHead(204, commonHeaders({
      'Access-Control-Allow-Methods': 'GET, OPTIONS',
      'Access-Control-Allow-Headers': 'Content-Type',
    }));
    res.end();
    return;
  }
  if (req.method !== 'GET') {
    sendJson(res, 405, { error: 'Method not allowed' });
    return;
  }

  if (pathname === '/api/health') {
    const ds = loadDataset();
    sendJson(res, 200, {
      ok: true,
      port: PORT,
      books: ds.books.length,
      backupAt: ds.meta && ds.meta.backupAt,
    });
    return;
  }

  if (pathname === '/api/books') {
    const ds = loadDataset();
    const query = Object.fromEntries(url.searchParams.entries());
    const hasFilter = Boolean(query.q || query.status || query.category || query.minRecommend || (query.sort && query.sort !== 'default'));
    const books = hasFilter ? queryBooks(ds.books, query) : ds.books;
    sendJson(res, 200, hasFilter ? { ...ds, books, filteredCount: books.length, allCount: ds.books.length } : ds);
    return;
  }

  if (pathname === '/api/stats') {
    const ds = loadDataset();
    sendJson(res, 200, {
      stats: ds.stats,
      overview: ds.overview,
      categoryStats: ds.categoryStats,
      years: ds.years,
      heatmaps: ds.heatmaps,
      meta: ds.meta,
    });
    return;
  }

  const bookMatch = pathname.match(/^\/api\/books\/([^/]+)$/);
  if (bookMatch) {
    const id = decodeURIComponent(bookMatch[1]);
    const ds = loadDataset();
    const book = ds.books.find((b) => b.id === id);
    if (!book) sendJson(res, 404, { error: 'Book not found', id });
    else sendJson(res, 200, { book });
    return;
  }

  sendJson(res, 404, { error: 'Unknown API endpoint', pathname });
}

function createServer() {
  return http.createServer((req, res) => {
    const url = new URL(req.url, `http://${req.headers.host || 'localhost'}`);
    try {
      if (url.pathname.startsWith('/api/')) handleApi(req, res, url);
      else serveStatic(req, res, url.pathname);
    } catch (err) {
      console.error('[server]', err.message || err);
      if (!res.headersSent) sendJson(res, 500, { error: 'Internal server error' });
      else res.end();
    }
  });
}

if (require.main === module) {
  createServer().listen(PORT, '0.0.0.0', () => {
    console.log(`[server] 读书无禁区运行在 http://0.0.0.0:${PORT}`);
  });
}

module.exports = { createServer, queryBooks, PUBLIC_DIR, DATA_FILE };
