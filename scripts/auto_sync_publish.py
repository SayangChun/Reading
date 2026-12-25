#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
auto_sync_publish.py — 定时自动把 weread_backup 的最新书架同步到线上阅读网站。

链路（全链路脱敏，原始隐私数据不出本机与私有备份库）：
  1. 拉取私有源库 SayangChun/weread_backup（仅 fetch + --ff-only，绝不 reset --hard）；
  2. 运行 sync_weread.run()：白名单字段 + 私密书架剔除 + 分组状态判定 + 封面本地化，
     强制过数据血缘校验与泄露自检（自检不过直接抛错退出，绝不推送任何文件）；
  3. 若 Reading 仓库公开产物有变化，commit 并 push 到 SayangChun/Reading main；
  4. 用 publish_to_blog.sync_to_blog 把脱敏静态站同步到博客仓库 reading/ 子目录，
     只 `git add -- reading`（绝不 git add -A，绝不碰用户其他未提交文件），有变化才 commit 并 push；
     push 到 SayangChun/sayangchun.github.io main 后由 GitHub Pages 自动上线 https://sayangchun.github.io/reading/。

设计特性：
  - 幂等：无实质数据变化时不会制造空 commit；上次已 commit 但 push 失败的，本次会自动补推；
  - 网络：优先走本机 Clash 7890（openssl 后端），7890 不可用时回退直连（去掉失效的沙箱 env 代理）；
  - 非交互：GIT_TERMINAL_PROMPT=0、关闭 GPG 签名与超时限制，绝不卡住等输入；
  - 安全：从不运行 reset --hard / checkout -- / clean -fd / push --force。
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sync_weread as sw  # noqa: E402
import publish_to_blog  # noqa: E402

CLASH_HOST = "127.0.0.1"
CLASH_PORT = 7890
# 仅 Windows 需要绕开 schannel 走 openssl；Linux（如 GitHub Actions Ubuntu）git 编译为 gnutls，传 openssl 会直接 fatal
SSL_BACKEND_CFG = ["http.sslBackend=openssl"] if os.name == "nt" else []


def port_open(host: str, port: int, timeout: float = 1.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def run_git(
    repo: Path,
    args: list[str],
    *,
    cfg: list[str] | None = None,
    drop_env_proxy: bool = False,
    timeout: int = 180,
) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    if drop_env_proxy:
        for k in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY"):
            env.pop(k, None)
    cmd = ["git", "-C", str(repo)]
    for c in cfg or []:
        cmd += ["-c", c]
    cmd += args
    try:
        return subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(cmd, returncode=124, stdout="", stderr=f"git {args[0]} timeout({timeout}s)")


def git_net(repo: Path, args: list[str], timeout: int = 180) -> subprocess.CompletedProcess:
    """网络 git 操作：优先 Clash 7890 + openssl，失败则直连（去除沙箱 env 代理）。"""
    attempts: list[tuple[str, list[str], bool]] = []
    if port_open(CLASH_HOST, CLASH_PORT):
        attempts.append((
            "clash-7890",
            [
                f"http.proxy=http://{CLASH_HOST}:{CLASH_PORT}",
                f"https.proxy=http://{CLASH_HOST}:{CLASH_PORT}",
                *SSL_BACKEND_CFG,
            ],
            False,
        ))
    attempts.append(("direct-no-env-proxy", list(SSL_BACKEND_CFG), True))
    attempts.append(("default-env", list(SSL_BACKEND_CFG), False))

    last: subprocess.CompletedProcess | None = None
    for label, cfg, drop in attempts:
        r = run_git(repo, args, cfg=cfg, drop_env_proxy=drop, timeout=timeout)
        if r.returncode == 0:
            return r
        last = r
        err = (r.stderr or r.stdout or "").strip().replace("\n", " ")[:160]
        print(f"[INFO] git {args[0]} 经 {label} 未成功（{err}），尝试下一通道…")
    return last  # type: ignore[return-value]


def short_err(r: subprocess.CompletedProcess) -> str:
    return ((r.stderr or r.stdout or "") or "").strip().replace("\n", " ")[:200]


def fetch_and_ff(repo: Path, label: str) -> bool:
    """拉取 origin/main 并尝试快进合并；失败只告警，绝不 reset。"""
    f = git_net(repo, ["fetch", "origin", "main"])
    if f.returncode != 0:
        print(f"[WARN] {label} fetch 失败：{short_err(f)}（继续使用本地现有版本）")
        return False
    cur_branch = run_git(repo, ["rev-parse", "--abbrev-ref", "HEAD"]).stdout.strip()
    if cur_branch != "main":
        print(f"[WARN] {label} 当前分支是 {cur_branch}（非 main），跳过合并与推送")
        return False
    behind = int(run_git(repo, ["rev-list", "--count", "HEAD..origin/main"]).stdout.strip() or "0")
    if behind > 0:
        m = run_git(repo, ["merge", "--ff-only", "origin/main"])
        if m.returncode != 0:
            print(f"[WARN] {label} 落后远端 {behind} 个提交但无法快进合并（可能有未提交改动冲突），保留本地现状")
            return False
        print(f"[OK] {label} 快进更新了 {behind} 个远端提交")
    else:
        print(f"[OK] {label} 本地 main 已与远端同步（HEAD..origin/main = 0）")
    return True


def commit_and_push_paths(repo: Path, add_paths: list[str], message: str, label: str, push: bool = True) -> str:
    """只暂存 add_paths 并提交；若有变更或存在未推送提交则推送 main。返回状态描述。"""
    a = run_git(repo, ["add", "--", *add_paths])
    if a.returncode != 0:
        return f"暂存失败：{short_err(a)}"

    d = run_git(repo, ["diff", "--cached", "--quiet", "--", *add_paths])
    has_staged = d.returncode != 0

    ahead = int(run_git(repo, ["rev-list", "--count", "origin/main..HEAD"]).stdout.strip() or "0")

    if has_staged:
        c = run_git(repo, ["-c", "commit.gpgsign=false", "commit", "-m", message])
        if c.returncode != 0:
            return f"提交失败：{short_err(c)}"
        ahead += 1
        print(f"[OK] {label} 已创建本地提交（领先 origin/main 约 {ahead} 个提交）")
    else:
        print(f"[OK] {label} 公开文件无新变更")

    if not push:
        return "已本地提交（--no-push 未推送）" if has_staged else "无变化"

    if ahead == 0:
        return "无变化跳过推送"

    p = git_net(repo, ["push", "origin", "main"])
    if p.returncode == 0:
        sha = run_git(repo, ["rev-parse", "--short", "HEAD"]).stdout.strip()
        return f"已推送（{sha}）"

    perr = short_err(p)
    if "non-fast-forward" in perr or "fetch first" in perr:
        print(f"[INFO] {label} 推送遇到非快进，尝试合并远端 main 后重推一次…")
        git_net(repo, ["fetch", "origin", "main"])
        m = run_git(repo, ["merge", "--no-edit", "origin/main"])
        if m.returncode != 0:
            run_git(repo, ["merge", "--abort"])
            return f"合并远端冲突已中止，未推送（{short_err(m)}）"
        p2 = git_net(repo, ["push", "origin", "main"])
        if p2.returncode == 0:
            sha = run_git(repo, ["rev-parse", "--short", "HEAD"]).stdout.strip()
            return f"合并远端后已推送（{sha}）"
        return f"重推失败（本地已保留提交，下次自动补推）：{short_err(p2)}"

    return f"推送失败（本地已保留提交，下次自动补推）：{perr}"


def read_backup_label(source_dir: Path) -> str:
    p = source_dir / "data" / "manifest.json"
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return str(d.get("generated_at") or "未知")
    except Exception:
        return "未知"


def main() -> int:
    ap = argparse.ArgumentParser(description="自动同步 weread_backup → 脱敏数据 → Reading 仓库与博客 /reading/")
    ap.add_argument("--source", default=str(sw.default_source_dir()), help="weread_backup 本地仓库路径")
    ap.add_argument("--blog-root", default=str(publish_to_blog.default_blog_root()), help="博客仓库本地路径")
    ap.add_argument("--no-push", action="store_true", help="只本地构建与提交，不推送到 GitHub（用于测试）")
    args = ap.parse_args()

    reading_root = Path(__file__).resolve().parents[1]
    source_dir = Path(args.source).resolve()
    blog_root = Path(args.blog_root).resolve()

    print("=== [1/4] 拉取最新微信读书备份 weread_backup ===")
    bak_before = read_backup_label(source_dir)
    fetch_and_ff(source_dir, "weread_backup")
    bak_after = read_backup_label(source_dir)
    print(f"[OK] 源备份时间：{bak_before} -> {bak_after}" + ("（有更新）" if bak_before != bak_after else "（未变化）"))

    print("=== [2/4] 构建脱敏数据并执行强制隐私自检 ===")
    # Reading 仓库先尝试快进同步远端（在工作区仅有本任务生成文件变动的前提下安全执行）
    fetch_and_ff(reading_root, "Reading")

    try:
        ds = sw.run(source_dir, reading_root, offline=False)
    except sw.PrivacyLeakError as e:
        print(f"[FATAL] 隐私自检拦截，拒绝发布任何文件：{e}")
        return 2
    s = ds["stats"]

    print("=== [3/4] 同步 Reading 公开仓库 ===")
    reading_status = commit_and_push_paths(
        reading_root,
        ["web/public/data/books.json", "web/public/covers", "README.md"],
        "chore(data): auto sync sanitized reading shelf from weread_backup",
        "Reading",
        push=not args.no_push,
    )
    print(f"[RESULT] Reading：{reading_status}")

    print("=== [4/4] 同步博客仓库 reading/ 子目录并发布 ===")
    if not blog_root.is_dir():
        blog_status = f"博客目录不存在（{blog_root}），跳过"
        print(f"[WARN] {blog_status}")
    else:
        ok_base = fetch_and_ff(blog_root, "博客")
        if not ok_base:
            blog_status = "博客基线同步失败（可能有本地未合并改动），已安全跳过本次博客推送"
            print(f"[WARN] {blog_status}")
        else:
            publish_to_blog.sync_to_blog(blog_root, reading_root / "web" / "public")
            blog_status = commit_and_push_paths(
                blog_root,
                ["reading"],
                "chore(reading): auto update reading shelf data",
                "博客 reading/",
                push=not args.no_push,
            )
    print(f"[RESULT] 博客：{blog_status}")

    print(
        f"\n[SUMMARY] 公开书架 {s['total']}（在读 {s['reading']} / 已读完 {s['finished']}）；"
        f"源备份 {bak_after}；Reading: {reading_status}；博客: {blog_status}"
    )
    print("[ONLINE] https://sayangchun.github.io/reading/ （GitHub Pages 推送后约 1 分钟内生效）")

    failed = ("失败" in reading_status or "失败" in blog_status or "冲突" in reading_status or "冲突" in blog_status)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
