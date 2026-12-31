'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { createServer, DATA_FILE, PUBLIC_DIR } = require('../server');

const ALLOWED_BOOK_KEYS = new Set([
  'id', 'title', 'author', 'translator', 'publisher', 'publishDate', 'isbn',
  'category', 'categoryFull', 'cover', 'coverLocal',
  'recommend', 'recommendTitle', 'recommendCount',
  'status', 'progress', 'readingSeconds', 'finishDate', 'lastReadDate',
  'intro', 'url', 'onShelf',
]);

const ALLOWED_QUOTE_KEYS = new Set([
  'id', 'kind', 'text', 'passage', 'bookId', 'bookTitle', 'author', 'chapter', 'date', 'bookUrl',
]);

let server;
let base;

test.before(async () => {
  server = createServer();
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  base = `http://127.0.0.1:${server.address().port}`;
});

test.after(async () => {
  if (server) await new Promise((resolve) => server.close(resolve));
});

test('健康检查与数据集接口可用', async () => {
  const health = await (await fetch(`${base}/api/health`)).json();
  assert.equal(health.ok, true);
  assert.ok(health.books > 0);

  const res = await fetch(`${base}/api/books`);
  assert.equal(res.status, 200);
  const ds = await res.json();
  assert.ok(Array.isArray(ds.books) && ds.books.length > 0);
  assert.ok(ds.overview && ds.stats && Array.isArray(ds.years));
});

test('API 输出严格符合公开字段白名单，不含书评/想法/私密字段', async () => {
  const ds = await (await fetch(`${base}/api/books`)).json();
  const raw = JSON.stringify(ds);
  const secretIds = ['数据结构与算法：Java版'];
  for (const s of secretIds) assert.ok(!raw.includes(s), '私密书架书名泄漏');

  for (const b of ds.books) {
    for (const k of Object.keys(b)) {
      assert.ok(ALLOWED_BOOK_KEYS.has(k), `出现非白名单字段 ${k}`);
    }
    assert.ok(['已读完', '在读'].includes(b.status), '公开快照不应包含闲置书');
    assert.ok(!('review' in b) && !('hasReview' in b) && !('myRating' in b));
  }
  assert.equal(ds.stats.idle, 0);

  // 每日一句：只含公开池白名单字段，不泄露 reviewId / userVid / 纯划线字段名
  assert.ok(Array.isArray(ds.dailyQuotes), '缺少 dailyQuotes 数组');
  assert.ok(ds.dailyQuotes.length > 0, '公开每日一句池不应为空');
  assert.ok(!raw.includes('"reviewId"') && !raw.includes('"userVid"') && !raw.includes('"markText"'));
  for (const q of ds.dailyQuotes) {
    assert.deepEqual(new Set(Object.keys(q)), ALLOWED_QUOTE_KEYS);
    assert.ok(['划线', '想法'].includes(q.kind));
    assert.equal(typeof q.text, 'string');
    assert.ok(q.text.length > 0 && q.text.length <= 600);
    assert.ok(q.passage === null || (typeof q.passage === 'string' && q.passage.length > 0));
    assert.equal(typeof q.bookTitle, 'string');
    assert.ok(q.bookTitle.length > 0);
    assert.ok(q.bookUrl === null || q.bookUrl.startsWith('https://weread.qq.com/'));
  }

  // 统计自洽
  assert.equal(ds.stats.total, ds.books.length);
  assert.equal(ds.stats.finished + ds.stats.reading + ds.stats.idle, ds.books.length);
});

test('查询过滤、详情接口与静态回退可用', async () => {
  const ds = await (await fetch(`${base}/api/books`)).json();

  const filtered = await (await fetch(`${base}/api/books?status=${encodeURIComponent('已读完')}`)).json();
  assert.ok(filtered.books.every((b) => b.status === '已读完'));

  const first = ds.books[0];
  const detail = await (await fetch(`${base}/api/books/${encodeURIComponent(first.id)}`)).json();
  assert.equal(detail.book.id, first.id);

  const nf = await fetch(`${base}/api/books/not-a-real-book-id`);
  assert.equal(nf.status, 404);

  // 纯静态回退路径 /data/books.json 同样能直接访问
  const staticJson = await fetch(`${base}/data/books.json`);
  assert.equal(staticJson.status, 200);
  const sdata = await staticJson.json();
  assert.equal(sdata.books.length, ds.books.length);

  // 首页与封面静态服务
  const home = await (await fetch(`${base}/`)).text();
  assert.ok(home.includes('./js/app.js'));
  assert.ok(!home.includes('只看有书评'));

  if (first.coverLocal) {
    const cres = await fetch(`${base}/${first.coverLocal}`);
    assert.equal(cres.status, 200);
    assert.ok((cres.headers.get('content-type') || '').startsWith('image/'));
    await cres.arrayBuffer();
  }

  // 缺失图片必须返回 404，不能回退成 HTML（否则前端破图兜底失效）
  const missingImg = await fetch(`${base}/covers/definitely-missing-cover.jpg`);
  assert.equal(missingImg.status, 404);

  // 目录穿越防护
  const traversal = await fetch(`${base}/..%2F..%2FREADME.md`);
  assert.notEqual(traversal.status, 200);

  // 磁盘快照文件本身存在且非空
  assert.ok(fs.existsSync(DATA_FILE) && fs.statSync(DATA_FILE).size > 1000);
  assert.ok(fs.existsSync(path.join(PUBLIC_DIR, 'index.html')));
});
