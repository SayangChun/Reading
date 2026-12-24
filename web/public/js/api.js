/**
 * 数据层：优先请求 Node 服务 /api/books（实时读取磁盘最新脱敏快照）；
 * 若站点被当作纯静态文件托管（如 GitHub Pages 子路径），自动回退 ./data/books.json。
 */

async function fetchJson(url, signal) {
  const res = await fetch(url, { signal, cache: 'no-store' });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const ct = res.headers.get('content-type') || '';
  if (ct && !ct.includes('json')) throw new Error('返回内容不是 JSON');
  return res.json();
}

export async function fetchDataset({ signal } = {}) {
  const bust = `t=${Date.now()}`;
  try {
    const data = await fetchJson(`/api/books?${bust}`, signal);
    if (Array.isArray(data.books) && data.overview) return data;
    throw new Error('API 数据缺少必要字段');
  } catch (apiErr) {
    const data = await fetchJson(`./data/books.json?${bust}`, signal);
    if (!Array.isArray(data.books)) throw new Error('本地快照缺少 books 数组');
    return data;
  }
}
