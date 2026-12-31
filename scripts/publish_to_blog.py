#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
publish_to_blog.py — 把 Reading 的脱敏静态网站同步到博客仓库的 /reading 子目录。

用法：
  python scripts/publish_to_blog.py
  python scripts/publish_to_blog.py --blog-root E:/project/blog

说明：
  - 只复制已经过脱敏与泄露自检的 web/public/ 静态文件（HTML/CSS/JS/data/books.json/covers/）；
  - 目标目录固定为 <blog-root>/reading，不触碰博客任何其他目录或文章；
  - 本脚本只改本地文件，git commit / push 由调用方显式执行。
"""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

ALLOWED_STATUSES = {"已读完", "在读"}
FORBIDDEN_KEYS = {
    "review", "reviews", "myReviews", "myRating", "highlights", "highlight",
    "markText", "abstract", "summary", "noteCount", "userVid", "signature",
    "vDesc", "avatar", "secret", "content", "reviewId", "htmlContent", "bookmarkId",
}
ALLOWED_QUOTE_KEYS = {
    "id", "kind", "text", "passage", "bookId", "bookTitle", "author", "chapter", "date", "bookUrl",
}


def default_blog_root() -> Path:
    return Path(__file__).resolve().parents[2] / "blog"


def verify_public_dir(public_dir: Path) -> dict:
    data_file = public_dir / "data" / "books.json"
    if not data_file.is_file():
        raise SystemExit(f"[ERROR] 未找到脱敏快照：{data_file}，请先运行 sync_weread.py")
    if not (public_dir / "index.html").is_file():
        raise SystemExit(f"[ERROR] 未找到 {public_dir / 'index.html'}")

    ds = json.loads(data_file.read_text(encoding="utf-8"))
    for b in ds.get("books", []):
        if b.get("status") not in ALLOWED_STATUSES:
            raise SystemExit(f"[ERROR] 非法阅读状态：{b.get('status')}")
        bad = FORBIDDEN_KEYS.intersection(b.keys())
        if bad:
            raise SystemExit(f"[ERROR] 快照含敏感字段 {sorted(bad)}，拒绝发布")
    quotes = ds.get("dailyQuotes") or []
    if not isinstance(quotes, list):
        raise SystemExit("[ERROR] dailyQuotes 不是数组，拒绝发布")
    for q in quotes:
        if not isinstance(q, dict) or set(q.keys()) != ALLOWED_QUOTE_KEYS:
            raise SystemExit("[ERROR] dailyQuotes 出现非白名单字段，拒绝发布")
        if q.get("kind") not in ("划线", "想法") or not isinstance(q.get("text"), str) or not q["text"].strip():
            raise SystemExit("[ERROR] dailyQuotes 内容或类型不合法，拒绝发布")
        if q.get("bookUrl") is not None and not str(q["bookUrl"]).startswith("https://weread.qq.com/"):
            raise SystemExit("[ERROR] dailyQuotes bookUrl 非微信读书官方链接，拒绝发布")
    print(f"[OK] 发布前校验：公开书目 {len(ds.get('books', []))} 本，每日一句公开池 {len(quotes)} 条")
    return ds


def sync_to_blog(blog_root: Path, public_dir: Path) -> dict:
    """把已脱敏的 web/public/ 同步到 <blog_root>/reading/，返回公开统计信息。"""
    blog_root = blog_root.resolve()
    public_dir = public_dir.resolve()
    if not (blog_root / ".git").exists() and not (blog_root / "index.html").is_file():
        raise RuntimeError(f"博客仓库目录不存在或不是 git 仓库：{blog_root}")

    target = blog_root / "reading"
    if target.resolve() == blog_root or target.name != "reading":
        raise RuntimeError("安全保护：目标目录必须是 <blog-root>/reading")

    ds = verify_public_dir(public_dir)

    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(public_dir, target, ignore=shutil.ignore_patterns("__pycache__", ".DS_Store", "Thumbs.db"))

    s = ds["stats"]
    print(f"[OK] 已同步脱敏网站到：{target}")
    print(f"     公开书架 {s['total']}（在读 {s['reading']} / 已读完 {s['finished']}），封面 {s.get('coverCount', 0)} 张")
    return ds


def main() -> None:
    ap = argparse.ArgumentParser(description="把脱敏阅读网站同步到博客仓库的 reading/ 目录")
    ap.add_argument("--blog-root", default=str(default_blog_root()), help="sayangchun.github.io 本地仓库路径")
    ap.add_argument("--src", default=str(Path(__file__).resolve().parents[1] / "web" / "public"), help="静态站点源目录")
    args = ap.parse_args()

    ds = sync_to_blog(Path(args.blog_root), Path(args.src))
    print(f"     线上地址（推送后生效）：https://sayangchun.github.io/reading/")


if __name__ == "__main__":
    main()
