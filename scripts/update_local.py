#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
update_local.py — 在本机一键拉取最新 weread_backup 并刷新公开网站数据。

安全约束：
  - 数据源只读 SayangChun/weread_backup（默认 ../weread_backup，可用 --source 指定）；
  - 只用 git fetch + merge --ff-only（快进合并），从不 reset --hard、从不覆盖未提交改动；
  - 本机直连 github.com 失败时，自动探测 Clash 7890 代理并用 openssl 后端重试；
  - 构建阶段强制执行 sync_weread.py 的白名单与泄露自检。
"""
from __future__ import annotations

import argparse
import socket
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sync_weread as sw  # noqa: E402


def port_open(host: str, port: int, timeout: float = 1.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def run_git(source_dir: Path, args: list[str], extra_cfg: list[str] | None = None) -> subprocess.CompletedProcess:
    cmd = ["git", "-C", str(source_dir)]
    for c in (extra_cfg or []):
        cmd += ["-c", c]
    cmd += args
    return subprocess.run(cmd, capture_output=True, text=True, timeout=120)


def fetch_latest(source_dir: Path) -> bool:
    r = run_git(source_dir, ["fetch", "origin", "main"], ["http.sslBackend=openssl"])
    if r.returncode != 0 and port_open("127.0.0.1", 7890):
        print("[INFO] 默认网络拉取失败，改用本机 Clash 7890 代理重试…")
        r = run_git(
            source_dir,
            ["fetch", "origin", "main"],
            ["http.proxy=http://127.0.0.1:7890", "https.proxy=http://127.0.0.1:7890", "http.sslBackend=openssl"],
        )
    if r.returncode != 0:
        print(f"[WARN] 拉取远端失败，将基于本地现有的 weread_backup 构建。原因：{r.stderr.strip()[:160]}")
        return False

    m = run_git(source_dir, ["merge", "--ff-only", "origin/main"])
    if m.returncode != 0:
        print("[WARN] 无法快进合并（本地可能有独立提交或工作区冲突），保留本地现状继续构建。")
        return False
    behind = run_git(source_dir, ["rev-list", "--count", "HEAD..origin/main"]).stdout.strip()
    print(f"[OK] weread_backup 已是最新（HEAD..origin/main = {behind or '0'}）")
    return True


def main() -> None:
    ap = argparse.ArgumentParser(description="本机一键更新脱敏阅读网站数据")
    ap.add_argument("--source", default=str(sw.default_source_dir()), help="weread_backup 本地检出目录")
    ap.add_argument("--no-pull", action="store_true", help="不拉取远端，直接用本地当前文件构建")
    ap.add_argument("--offline", action="store_true", help="不联网下载封面")
    ap.add_argument("--to-blog", action="store_true", help="同步到博客仓库 reading/ 子目录（随后自行 commit + push 博客仓库）")
    ap.add_argument("--blog-root", default=None, help="博客仓库本地路径（默认 ../blog）")
    args = ap.parse_args()

    src = Path(args.source).resolve()
    if not args.no_pull:
        fetch_latest(src)

    sw.run(src, Path(__file__).resolve().parents[1], offline=args.offline)

    if args.to_blog:
        import publish_to_blog  # noqa: E402
        blog_dir = Path(args.blog_root).resolve() if args.blog_root else publish_to_blog.default_blog_root()
        publish_to_blog.sync_to_blog(blog_dir, Path(__file__).resolve().parents[1] / "web" / "public")

    print("\n下一步：")
    print("  本地预览：cd web && npm start  （默认 http://localhost:3000）")
    print("  更新博客线上书架：https://sayangchun.github.io/reading/")
    print("    python scripts/publish_to_blog.py 后，到 ../blog 仓库 commit 并 push 即可。")


if __name__ == "__main__":
    main()
