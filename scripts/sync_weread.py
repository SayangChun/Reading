#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
sync_weread.py — 只从 SayangChun/weread_backup 生成公开网站数据与 README。

硬约束（写死在代码里，不提供关闭开关）：
  1. 唯一数据源是 weread_backup 检出目录（必须含 data/shelf.json 与 data/manifest.json）。
     绝不读取 yuedujilu 的 books.json / reviews.json / BOOK.db，也不调外部图书搜索 API。
  2. 微信读书「私密书架」标记 secret == 1 的书整本剔除（卡片、统计计数、封面、README、每日一句均不出现）。
  3. 字段白名单输出。绝不展示：
     - 私密或受限范围的个人想法 / 点评 / 书评、纯个人划线书签（highlights.markText）
     - 笔记 Markdown（data/notes/*.md 根本不读）与想法详情里的评论/点赞/htmlContent
     - 个人评分（newRatingDetail.myRating 与 review.star）
     - 个人资料（userVid、昵称、头像、签名 signature / vDesc、勋章）与 reviewId（其前缀含 userVid）
     - 阅读位置上下文摘录（progress.book.summary）
     - 自定义书架分组名（分组名仅在本地用于推导「已读完 / 在读 / 闲置」粗状态，组名本身绝不写出）、
       笔记条数、分时段作息分布（preferTime）
  4. 「每日一句」（dailyQuotes）的唯一公开口径（2026-12-31 用户明确要求展示公开划线或想法）：
     只从 myReviews 中 type == 1（划线想法）的条目提取，且必须同时满足：
       a) 书籍当前在 shelf.json 中显式 secret == 0（非私密书架），且 bookId 为纯数字正规电子书
          （排除 CB_ 导入文件、MP_ 公众号；已移出书架的书因无法确认当前 secret 状态而不取）；
       b) 想法本身 flag == 0，且 isPrivate、friendship、notVisibleToFriends、onlyVisibleOneBook 全为 0/未设置，
          atUserVids 为空。依据微信读书官方前端文案：isPrivate=1 为「私密·仅自己可见」，friendship=1 为
          「关注·仅互相关注可见」，notVisibleToFriends=1 为「屏蔽好友·仅未关注你的人可见」，
          onlyVisibleOneBook=1 为仅单本书范围内展示——以上受限范围一律不公开到本网站；
       c) 若 review_details 中有该 reviewId 的详情，详情的上述 5 个数值标记也必须全为 0
          （load_source 只抽取这 5 个整数标记到内存，不读取详情正文/评论/点赞）；
       d) 「划线」条目 text = 该公开想法自带的 abstract（发表公开想法时一同公开的划线原文）；
          「想法」条目 text = 该公开想法的 content，passage = 同一条公开想法的 abstract（可为 None）。
     注意：/book/bookmarklist（highlights.updated 的 markText）是个人划线书签导出，本身没有公开/私密标记，
     绝不作为公开划线输出；popularHighlights（/book/bestbookmarks）属于其他代表用户（userVid 非本人），也不使用。
     输出条目 id 只用顺序编号 q001…，绝不输出 reviewId / bookmarkId / userVid。
  5. 写出前强制三道自检：字段白名单 → 数据血缘精确比对（含 dailyQuotes 与公开候选池完全相等）
     → 秘密子串与敏感键名扫描。任一不过立即抛错，不写盘、不打印私密原文。

展示的数据仅限：
  - 公开书目元数据：书名、作者、译者、出版社、出版时间、ISBN、分类、封面 URL、出版社简介、
    微信读书公开链接、微信读书社区推荐值（newRating / 10，百分比）与推荐值标签、点评人数；
  - 非私密阅读状态与量化指标：已读完 / 在读 / 闲置、进度百分比、单本阅读时长（秒）、
    读完日期、最近阅读日期（均按东八区 Asia/Shanghai 计算）；
    「标记读完」时间偏晚的书可在 scripts/finish_date_overrides.json 手动校正读完日期（只覆盖 finishDate，不改源库）；
  - 聚合阅读统计：累计阅读时长、阅读天数、每日阅读时长热力图（东八区切日）、
    月度阅读时长、一级分类阅读时长分布；
  - 每日一句公开轮换池（dailyQuotes）：仅上述严格公开口径的划线原文与想法及其出处（书名、作者、章节、发表日期）。
"""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

TZ_CN = dt.timezone(dt.timedelta(hours=8))

PUBLIC_REPO_URL = "https://github.com/SayangChun/Reading"
DEFAULT_SITE_URL = "https://sayangchun.github.io/reading/"
SOURCE_REPO_NAME = "SayangChun/weread_backup"

# 书架分组名关键词 -> 阅读状态（仅在本地推导粗状态，分组名不进入公开数据）。
# 注意顺序：先判闲置类否定词（避免「未读完」里的「读完」误判成已读完），再判已读完，再判在读。
GROUP_IDLE_WORDS = ("未读完", "未看完", "未读", "藏书", "闲置", "待读", "想读", "囤书", "囤")
GROUP_FINISHED_WORDS = ("已看完", "看完", "已读完", "读完", "已读")
GROUP_READING_WORDS = ("正在读", "在读", "在看", "正在看", "阅读中")

# 未放进任何分组的书：官方读完标记优先；其次本周/本月真实在读排行；其次实质阅读投入阈值。
UNGROUPED_READING_PROGRESS = 10     # 进度 >= 10%
UNGROUPED_READING_SECONDS = 1800    # 且累计阅读时长 >= 30 分钟

# 输出中 books[*] 允许出现的全部字段（除此之外一律拒绝写出）
ALLOWED_BOOK_KEYS = frozenset({
    "id", "title", "author", "translator", "publisher", "publishDate", "isbn",
    "category", "categoryFull", "cover", "coverLocal",
    "recommend", "recommendTitle", "recommendCount",
    "status", "progress", "readingSeconds", "finishDate", "lastReadDate",
    "intro", "url", "onShelf",
})
ALLOWED_TOP_KEYS = frozenset({
    "schema", "generatedAt", "meta", "overview", "stats", "categoryStats",
    "years", "heatmaps", "books", "dailyQuotes",
})
ALLOWED_DAILY_QUOTE_KEYS = frozenset({
    "id", "kind", "text", "passage",
    "bookId", "bookTitle", "author", "chapter", "date", "bookUrl",
})
PUBLIC_QUOTE_KINDS = ("划线", "想法")
DAILY_THOUGHT_TYPE = 1                 # myReviews 中 type=1 为划线想法；type=4 整本书评不进每日一句
QUOTE_TEXT_MAX = 600
QUOTE_PASSAGE_MAX = 600
QUOTE_CHAPTER_MAX = 50
QUOTE_TITLE_MAX = 120
QUOTE_AUTHOR_MAX = 80
QUOTE_VISIBILITY_INT_KEYS = ("isPrivate", "friendship", "notVisibleToFriends", "onlyVisibleOneBook", "flag")
ALLOWED_STATUSES = ("已读完", "在读", "闲置")  # 内部分类允许三态
PUBLIC_STATUSES = ("已读完", "在读")            # 公开产物只允许这两态
PUBLIC_SHELF_MIN_PROGRESS = 50                  # 读了大半：进度 >= 50% 的闲置书也保留

STATUS_ORDER = {"在读": 0, "已读完": 1, "闲置": 2}


class PrivacyLeakError(RuntimeError):
    """脱敏自检未通过时抛出。消息中只允许包含类别与长度，禁止包含私密原文。"""


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------
def jload(path: Path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None
    except json.JSONDecodeError as e:
        raise SystemExit(f"[ERROR] JSON 损坏：{path.name}（{e.msg}）") from e


def ts_date(ts) -> str | None:
    """Unix 秒时间戳 -> 东八区 YYYY-MM-DD。"""
    try:
        n = int(ts)
    except (TypeError, ValueError):
        return None
    if n <= 0:
        return None
    return dt.datetime.fromtimestamp(n, TZ_CN).strftime("%Y-%m-%d")


def date_start_ts(date_str: str) -> int:
    """东八区 YYYY-MM-DD -> 当日零点（UTC+8）的 Unix 秒时间戳，用于已读完书的排序。"""
    d = dt.datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=TZ_CN)
    return int(d.timestamp())


FINISH_OVERRIDES_FILENAME = "finish_date_overrides.json"


def load_finish_overrides(path: Path) -> dict[str, str]:
    """读取读完日期手动校正表（bookId -> YYYY-MM-DD）；文件不存在返回空表，格式错误直接中止构建。"""
    raw = jload(path)
    if raw is None:
        return {}
    items = raw.get("overrides") if isinstance(raw, dict) else None
    if not isinstance(items, dict):
        raise SystemExit(f"[ERROR] 读完日期校正文件格式不正确：{path.name}（需要 overrides 对象）")
    out: dict[str, str] = {}
    for bid, item in items.items():
        date = item.get("finishDate") if isinstance(item, dict) else None
        if not isinstance(date, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            raise SystemExit(f"[ERROR] 读完日期校正文件里 {bid} 的 finishDate 不是 YYYY-MM-DD：{date!r}")
        try:
            dt.datetime.strptime(date, "%Y-%m-%d")
        except ValueError:
            raise SystemExit(f"[ERROR] 读完日期校正文件里 {bid} 的 finishDate 不是合法日期：{date!r}")
        if not re.fullmatch(r"[A-Za-z0-9_-]+", str(bid)):
            raise SystemExit(f"[ERROR] 读完日期校正文件里出现非法 bookId：{bid!r}")
        out[str(bid)] = date
    return out


def clean_str(v, max_len: int = 0) -> str:
    if v is None:
        return ""
    s = html.unescape(str(v)).strip()
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", s)
    s = re.sub(r"\s*\n\s*", "\n", s).strip() if "\n" in s else re.sub(r"[ \t]+", " ", s)
    if max_len and len(s) > max_len:
        s = s[: max_len - 1].rstrip() + "…"
    return s


def to_int(v, default=0) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def norm_compact(s: str) -> str:
    """去全部空白与 HTML 标签，用于子串泄露比对（不改变输出文本本身）。"""
    s = re.sub(r"<[^>]+>", "", s or "")
    s = html.unescape(s)
    return re.sub(r"\s+", "", s)


def strip_tags(s: str) -> str:
    return clean_str(re.sub(r"<[^>]+>", " ", s or ""), 2000)


def safe_id(bid: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", str(bid))


# ---------------------------------------------------------------------------
# 源数据读取（严格限制在 weread_backup 目录内）
# ---------------------------------------------------------------------------
def validate_source(source_dir: Path) -> Path:
    data_dir = source_dir / "data"
    required = [data_dir / "shelf.json", data_dir / "manifest.json",
                data_dir / "readdata" / "overall.json"]
    missing = [str(p.relative_to(source_dir)) for p in required if not p.is_file()]
    if missing:
        raise SystemExit(
            f"[ERROR] 数据源不是有效的 weread_backup 检出目录：{source_dir}\n"
            f"        缺少：{', '.join(missing)}。\n"
            "        本仓库只从 SayangChun/weread_backup 读取数据，不接受其他来源。"
        )
    return data_dir


def load_source(data_dir: Path):
    shelf = jload(data_dir / "shelf.json") or {}
    manifest = jload(data_dir / "manifest.json") or {}
    overall = jload(data_dir / "readdata" / "overall.json") or {}

    books_json = {}
    books_dir = data_dir / "books"
    if books_dir.is_dir():
        for p in sorted(books_dir.glob("*.json")):
            d = jload(p)
            if isinstance(d, dict):
                bid = str(d.get("bookId") or p.stem)
                books_json[bid] = d

    # 逐年日阅读时长（只取 dailyReadTimes，只接受落在该年份内且不晚于今天的条目；
    # 微信读书接口会把当年尚未到来的日期也补进 dailyReadTimes，必须剔除）
    today_cn = dt.datetime.now(TZ_CN).strftime("%Y-%m-%d")
    daily_by_year = {}
    for p in sorted((data_dir / "readdata").glob("annually_*.json")):
        m = re.fullmatch(r"annually_(\d{4})", p.stem)
        if not m:
            continue
        year = m.group(1)
        d = jload(p) or {}
        drt = d.get("dailyReadTimes") or {}
        daymap = {}
        for ts, sec in drt.items():
            s = ts_date(ts)
            seconds = to_int(sec)
            if s and s.startswith(year + "-") and seconds > 0 and s <= today_cn:
                daymap[s] = daymap.get(s, 0) + seconds
        daily_by_year[year] = daymap

    # 想法详情交叉校验：只从 review_details/*.json 提取 5 个数值可见性标记到内存，
    # 绝不把详情里的 content / htmlContent / comments / likes / author 等读进 src。
    review_flags = {}
    details_dir = data_dir / "review_details"
    if details_dir.is_dir():
        for p in sorted(details_dir.glob("*.json")):
            d = jload(p)
            if not isinstance(d, dict) or not isinstance(d.get("review"), dict):
                continue
            rv = d["review"]
            rid = str(d.get("reviewId") or rv.get("reviewId") or "")
            if rid:
                review_flags[rid] = {k: to_int(rv.get(k), 0) for k in QUOTE_VISIBILITY_INT_KEYS}

    return {
        "shelf": shelf,
        "manifest": manifest,
        "overall": overall,
        "books_json": books_json,
        "daily_by_year": daily_by_year,
        "review_flags": review_flags,
    }


# ---------------------------------------------------------------------------
# 私密书架过滤与书籍集合构建
# ---------------------------------------------------------------------------
def collect_secret_ids(src) -> set[str]:
    secret = set()
    for b in (src["shelf"].get("books") or []):
        if to_int(b.get("secret"), 0) == 1 and b.get("bookId"):
            secret.add(str(b["bookId"]))
    for bid, d in src["books_json"].items():
        sh = d.get("shelf") or {}
        if isinstance(sh, dict) and to_int(sh.get("secret"), 0) == 1:
            secret.add(str(bid))
    return secret


def build_canaries(src, secret_ids: set[str]) -> dict:
    """收集绝不许出现在公开产物里的敏感字符串（只在内存中用于比对，绝不打印）。"""
    exact_substrings = set()   # 原文直接子串匹配（userVid、reviewId、secret bookId）
    compact_tokens = set()     # 去空白后的连续片段匹配（想法、划线、私密书名、签名）

    shelf_books = {str(b.get("bookId")): b for b in (src["shelf"].get("books") or []) if b.get("bookId")}
    for sid in secret_ids:
        exact_substrings.add(sid)
        t = clean_str((shelf_books.get(sid) or {}).get("title"))
        if t:
            compact_tokens.add(norm_compact(t))

    # 注意：想法原文/划线原文与出版社简介/书名存在合理重叠（例如用户在书评里写书名或金句），
    # 这类内容不靠“子串碰撞”判断，而由第一层的 verify_provenance() 数据血缘校验 100% 保证不来自它们。
    # 第二层子串扫描只放绝对不会合法出现在公开元数据里的高置信秘密：私密书名、个人签名、userVid、reviewId。
    for bid, d in src["books_json"].items():
        mr = (d.get("myReviews") or {}).get("reviews") or []
        for item in mr:
            rv = (item or {}).get("review") or {}
            if not isinstance(rv, dict):
                continue
            uv = str(rv.get("userVid") or (rv.get("author") or {}).get("userVid") or "")
            if uv and uv != "None":
                exact_substrings.add(uv)
            rid = str(rv.get("reviewId") or "")
            if len(rid) >= 8:
                exact_substrings.add(rid)
            author = rv.get("author") or {}
            if isinstance(author, dict):
                for k in ("signature", "vDesc"):
                    val = norm_compact(str(author.get(k) or ""))
                    if len(val) >= 4:
                        compact_tokens.add(val)

    # 单本简介 intro 单独存放一份原文（去除空白后），用于区分“简介被替换/拼接”之外的意外
    return {
        "exact_substrings": exact_substrings,
        "compact_tokens": compact_tokens,
    }


def group_status_from_name(name) -> str | None:
    """按书架分组名推导粗粒度阅读状态；未命中已知关键词返回 None。"""
    n = clean_str(name, 60)
    if not n:
        return None
    for w in GROUP_IDLE_WORDS:
        if w in n:
            return "闲置"
    for w in GROUP_FINISHED_WORDS:
        if w in n:
            return "已读完"
    for w in GROUP_READING_WORDS:
        if w in n:
            return "在读"
    return None


def shelf_group_map(shelf: dict) -> dict[str, str | None]:
    """bookId -> 分组推导出的状态（同一本书出现在多个分组时，优先取非闲置的明确信号，其次先出现的组）。"""
    out: dict[str, str | None] = {}
    priority = {"已读完": 0, "在读": 1, "闲置": 2}
    for arc in (shelf.get("archive") or []):
        if not isinstance(arc, dict):
            continue
        gst = group_status_from_name(arc.get("name"))
        for bid_raw in (arc.get("bookIds") or []):
            bid = str(bid_raw or "")
            if not bid:
                continue
            if bid not in out:
                out[bid] = gst
            elif gst and out[bid] is None:
                out[bid] = gst
            elif gst and out[bid] and priority[gst] < priority[out[bid]]:
                out[bid] = gst
    return out


def status_of(
    bid: str,
    shelf_item: dict | None,
    pb: dict,
    finish_ids: set[str],
    group_status: str | None = None,
    recent_active_ids: set[str] | None = None,
) -> str:
    """按用户书架分组为主、活跃度为辅判定「已读完 / 在读 / 闲置」。

    规则：
      1. 命中分组关键词（如「藏书」→闲置、「已看完」→已读完、名字带「在读」→在读）直接采用分组状态；
      2. 未分组（或组名未命中关键词）：
         a. 官方读完标记（shelf.finishReading / finishTime / 官方读完集合）→ 已读完；
         b. 本周或本月微信读书阅读排行中有真实阅读时长（readTime > 0）→ 在读；
         c. 阅读进度 >= 10% 且累计阅读时长 >= 30 分钟 → 在读；
         d. 其余（只加进书架、只翻过几分钟）→ 闲置。
    """
    if group_status in ALLOWED_STATUSES:
        return group_status

    shelf_fin = to_int((shelf_item or {}).get("finishReading"), 0)
    finish_ts = to_int(pb.get("finishTime"), 0)
    if shelf_fin == 1 or finish_ts > 0 or bid in finish_ids:
        return "已读完"

    if recent_active_ids and bid in recent_active_ids:
        return "在读"

    prog = pb.get("progress")
    prog_n = to_int(prog, -1) if prog is not None else -1
    rt = to_int(pb.get("readingTime"), 0)
    if prog_n >= UNGROUPED_READING_PROGRESS and rt >= UNGROUPED_READING_SECONDS:
        return "在读"
    return "闲置"


def is_public_shelf_book(status: str, progress: int | None) -> bool:
    """公开主页准入规则：只放「已读完」「在读」与「读了大半（进度 >= 50%）」的书。

    其余判定为「闲置」的低进度书属于当下不重要的藏书，不进入公开 JSON / 封面 / README。
    """
    if status in PUBLIC_STATUSES:
        return True
    return progress is not None and progress >= PUBLIC_SHELF_MIN_PROGRESS


# ---------------------------------------------------------------------------
# 每日一句：仅「所有人可见」的公开划线想法与其关联划线原文
# ---------------------------------------------------------------------------
def clean_quote_text(v, max_len: int) -> str:
    """清洗想法正文/划线原文：纯文本清洗（不解构出标签 HTML），前端渲染时再做 HTML 转义。"""
    return clean_str(v, max_len).replace("\t", " ").strip()


def is_public_thought_visibility(rv, detail_flags: dict | None = None) -> bool:
    """判断一条想法是否属于微信读书「公开 · 所有人可见」。

    依据官方网页前端 WriteReviewPanel 的四档 privateState 映射：
      0 公开（所有人可见）            -> isPrivate=0, friendship=0, notVisibleToFriends=0, flag=0
      1 关注（仅互相关注可见）        -> friendship=1
      2 私密（仅自己可见）            -> isPrivate=1, flag=8
      3 屏蔽好友（仅未关注你的人可见） -> notVisibleToFriends=1
    另外 App 端 onlyVisibleOneBook=1（flag=1073741824）属于限定在单本书内展示，也不视为大众公开。
    因此这 5 个数值标记必须全部为 0（proto 默认值缺省按 0 处理），且 @他人列表为空。
    detail_flags 若提供（来自 review_details 的 5 个整数标记），同样必须全为 0。
    """
    if not isinstance(rv, dict):
        return False
    for src_flags in (rv, detail_flags):
        if src_flags is None:
            continue
        for k in QUOTE_VISIBILITY_INT_KEYS:
            if to_int(src_flags.get(k), 0) != 0:
                return False
    if rv.get("atUserVids"):
        return False
    return True


def _quote_chapter_title(bj: dict, rv: dict) -> str | None:
    chapters_obj = bj.get("chapters") if isinstance(bj.get("chapters"), dict) else {}
    ch_map = {}
    for c in (chapters_obj.get("chapters") or []):
        if isinstance(c, dict) and c.get("chapterUid") is not None and c.get("title"):
            ch_map[c.get("chapterUid")] = c.get("title")
    raw = ch_map.get(rv.get("chapterUid")) or rv.get("chapterTitle") or rv.get("chapterName")
    return clean_str(raw, QUOTE_CHAPTER_MAX) or None


def _confirmed_public_quote_books(src) -> dict[str, dict]:
    """当前 shelf.json 中显式 secret == 0、不在任何 secret 集合里的纯数字正规电子书。

    已移出当前书架的书（shelf.json 中没有）无法确认此刻是否仍为私密阅读，一律不作为出处。
    """
    secret_ids = collect_secret_ids(src)
    out = {}
    for b in (src["shelf"].get("books") or []):
        if not isinstance(b, dict) or not b.get("bookId"):
            continue
        bid = str(b["bookId"])
        if bid in secret_ids or bid in out:
            continue
        # 必须显式 secret == 0（不靠缺省猜测），且排除 CB_ 导入文件 / MP_ 公众号等非标准书号
        if "secret" not in b or to_int(b.get("secret"), -1) != 0:
            continue
        if not re.fullmatch(r"\d{1,20}", bid):
            continue
        out[bid] = b
    return out


def _quote_item(kind: str, text: str, passage: str | None, common: dict) -> dict:
    return {
        "id": "",  # 最终排序确定后再写顺序编号，绝不使用 reviewId / userVid
        "kind": kind,
        "text": text,
        "passage": passage,
        "bookId": common["bookId"],
        "bookTitle": common["bookTitle"],
        "author": common["author"],
        "chapter": common["chapter"],
        "date": common["date"],
        "bookUrl": common["bookUrl"],
    }


def build_public_daily_quotes(src) -> list[dict]:
    """从源库构建公开「每日一句」轮换池（纯函数、顺序确定，供构建与血缘校验共同调用）。

    每个通过校验的公开划线想法最多贡献两条：
      - 一条「划线」：text 为该公开想法的 abstract（划线原文）；
      - 一条「想法」：text 为该公开想法的 content，passage 为同一公开想法的 abstract。
    排列上将「想法」序列与旋转半个周期的「划线」序列交错，使得：
      相邻日期严格交替「划线 / 想法」，且同一条想法的正文与原文相隔半个周期才再次出现。
    """
    public_books = _confirmed_public_quote_books(src)
    review_flags = src.get("review_flags") or {}

    hl_sorted: list[tuple[tuple[int, str], dict]] = []
    th_sorted: list[tuple[tuple[int, str], dict]] = []

    for bid in sorted(public_books.keys(), key=lambda x: int(x)):
        bj = src["books_json"].get(bid) or {}
        if not isinstance(bj, dict):
            continue
        bsh = bj.get("shelf") if isinstance(bj.get("shelf"), dict) else {}
        if to_int(bsh.get("secret"), 0) != 0:
            continue
        info = bj.get("info") if isinstance(bj.get("info"), dict) else {}
        sb = public_books[bid]
        title = clean_str(info.get("title") or sb.get("title"), QUOTE_TITLE_MAX)
        if not title:
            continue
        author = clean_str(info.get("author") or sb.get("author"), QUOTE_AUTHOR_MAX) or None
        book_url = clean_str(info.get("deepLink") or info.get("readerLink") or sb.get("deepLink"), 500)
        if not book_url.startswith("https://weread.qq.com/"):
            book_url = None

        mr = bj.get("myReviews") if isinstance(bj.get("myReviews"), dict) else {}
        for item in (mr.get("reviews") or []):
            if not isinstance(item, dict) or not isinstance(item.get("review"), dict):
                continue
            rv = item["review"]
            if to_int(rv.get("type"), -1) != DAILY_THOUGHT_TYPE:
                continue
            rid = str(rv.get("reviewId") or item.get("reviewId") or "")  # 仅在内存排序，绝不输出
            if not is_public_thought_visibility(rv, review_flags.get(rid)):
                continue
            date = ts_date(rv.get("createTime"))
            if not date:
                continue
            abstract = clean_quote_text(rv.get("abstract"), QUOTE_PASSAGE_MAX)
            thought = clean_quote_text(rv.get("content"), QUOTE_TEXT_MAX)
            if not abstract and not thought:
                continue
            chapter = _quote_chapter_title(bj, rv)
            common = {
                "bookId": bid,
                "bookTitle": title,
                "author": author,
                "chapter": chapter,
                "date": date,
                "bookUrl": book_url,
            }
            skey = (to_int(rv.get("createTime"), 0), rid)
            if abstract:
                hl_sorted.append((skey, _quote_item("划线", abstract, None, common)))
            if thought:
                th_sorted.append((skey, _quote_item("想法", thought, abstract or None, common)))

    hl_sorted.sort(key=lambda pair: pair[0])
    th_sorted.sort(key=lambda pair: pair[0])
    hl_list = [x[1] for x in hl_sorted]
    th_list = [x[1] for x in th_sorted]

    ordered: list[dict] = []
    if hl_list and th_list:
        shift = (len(hl_list) // 2) % len(hl_list)
        hl_rot = hl_list[shift:] + hl_list[:shift]
        hi = ti = 0
        turn_hl = True
        while hi < len(hl_rot) or ti < len(th_list):
            if turn_hl and hi < len(hl_rot):
                ordered.append(hl_rot[hi])
                hi += 1
            elif not turn_hl and ti < len(th_list):
                ordered.append(th_list[ti])
                ti += 1
            elif hi < len(hl_rot):
                ordered.append(hl_rot[hi])
                hi += 1
            else:
                ordered.append(th_list[ti])
                ti += 1
            turn_hl = not turn_hl
    else:
        ordered = hl_list or th_list

    for i, q in enumerate(ordered, start=1):
        q["id"] = f"q{i:03d}"
    return ordered


def build_dataset(src, source_dir: Path, finish_overrides: dict[str, str] | None = None) -> dict:
    finish_overrides = finish_overrides or {}
    shelf = src["shelf"]
    overall = src["overall"]
    share = overall.get("shareInfo") or {}
    secret_ids = collect_secret_ids(src)

    shelf_map = {}
    for b in (shelf.get("books") or []):
        bid = str(b.get("bookId") or "")
        if bid and bid not in secret_ids:
            shelf_map[bid] = b

    # 从 readdata.readLongest 提取每本书的阅读时长补充（有些已读条目 progress.book 里没有 readingTime）
    # 只取 bookId 与 readTime 数字，绝不取 tags（如“笔记最多”“思考最多”）。
    read_time_extra = {}
    extra_book_meta = {}
    for fname in ["overall.json"] + [f"annually_{y}.json" for y in src["daily_by_year"]]:
        rd = jload(source_dir / "data" / "readdata" / fname) or {}
        for it in (rd.get("readLongest") or []):
            if not isinstance(it, dict):
                continue
            bk = it.get("book") or it.get("bookInfo") or {}
            if not isinstance(bk, dict):
                continue
            bid = str(bk.get("bookId") or "")
            if not bid or bid in secret_ids:
                continue
            rt = to_int(it.get("readTime"), 0)
            if rt > read_time_extra.get(bid, 0):
                read_time_extra[bid] = rt
            if bk.get("title"):
                extra_book_meta.setdefault(bid, bk)

    finish_ids = {str(x) for x in (share.get("finishReadingBookIds") or [])}

    # 书架分组状态映射（仅用组名推导粗状态，组名本身绝不写入公开数据）
    group_status_map = shelf_group_map(shelf)

    # 微信读书本周/本月阅读排行中有实际时长的书，作为未分组书的「近期真实在读」信号
    recent_active_ids: set[str] = set()
    for fname in ("weekly.json", "monthly.json"):
        rd = jload(source_dir / "data" / "readdata" / fname) or {}
        for it in (rd.get("readLongest") or []):
            if not isinstance(it, dict):
                continue
            bk = it.get("book") or it.get("bookInfo") or {}
            if not isinstance(bk, dict):
                continue
            rbid = str(bk.get("bookId") or "")
            if rbid and rbid not in secret_ids and to_int(it.get("readTime"), 0) > 0:
                recent_active_ids.add(rbid)

    # 书籍全集：非私密书架书 + books/*.json 里非私密且有书目详情的书 + readLongest 里能还原公开书目的非私密书
    universe = []
    seen = set()

    def add_bid(bid):
        if not bid or bid in seen or bid in secret_ids:
            return
        seen.add(bid)
        universe.append(bid)

    for b in (shelf.get("books") or []):
        add_bid(str(b.get("bookId") or ""))
    for bid in sorted(src["books_json"].keys()):
        add_bid(bid)
    for bid, bk in extra_book_meta.items():
        if bk.get("title"):
            add_bid(bid)

    out_books = []
    canary_books = src["books_json"]  # 引用，不修改

    for bid in universe:
        bj = canary_books.get(bid) or {}
        info = bj.get("info") or {}
        if not isinstance(info, dict):
            info = {}
        sb = shelf_map.get(bid) or {}
        bsh = bj.get("shelf") if isinstance(bj.get("shelf"), dict) else {}
        extra = extra_book_meta.get(bid) or {}
        # 合并书架摘要与 readLongest 公开书目摘要（仅公开字段：书名/作者/分类/封面/finishReading/readUpdateTime）
        title = clean_str(info.get("title") or sb.get("title") or extra.get("title"), 200)
        author = clean_str(info.get("author") or sb.get("author") or extra.get("author"), 120)
        if not title:
            continue

        pb = ((bj.get("progress") or {}).get("book")) or {}
        if not isinstance(pb, dict):
            pb = {}
        nb = bj.get("notebook") if isinstance(bj.get("notebook"), dict) else {}

        # 如果某本书既不在非私密书架，又不在非私密 readLongest/books 中，跳过
        # （universe 构造已保证非私密，这里再兜一道 readLongest 补入项必须有公开标题）

        prog_raw = pb.get("progress")
        if prog_raw is None and nb.get("readingProgress") is not None:
            prog_raw = nb.get("readingProgress")
        progress = None
        if prog_raw is not None:
            pv = to_int(prog_raw, -1)
            if 0 <= pv <= 100:
                progress = pv

        reading_seconds = max(to_int(pb.get("readingTime"), 0), read_time_extra.get(bid, 0))
        finish_ts = to_int(pb.get("finishTime"), 0)
        st = status_of(
            bid, sb or bsh, {**pb, "readingTime": reading_seconds}, finish_ids,
            group_status=group_status_map.get(bid),
            recent_active_ids=recent_active_ids,
        )
        # 主页只放读完、正在读、读了大半的书；纯闲置书连公开快照与封面都不进
        if not is_public_shelf_book(st, progress):
            continue
        if st not in PUBLIC_STATUSES:
            st = "在读"  # 进度 >= 50% 但在藏书/闲置分组的「读了大半」书，按在读展示
        if st != "已读完":
            finish_ts = 0
        elif bid in finish_overrides:
            # 手动校正：finishTime 是「标记读完」的时间，可能晚于实际读完日期
            finish_ts = date_start_ts(finish_overrides[bid])
        finish_date = ts_date(finish_ts) if finish_ts else None

        # 最近阅读日期：只看 readUpdateTime（书架最近阅读时间）与 progress.updateTime，
        # 不用 shelf.updateTime（那是书籍资料更新时间，不是阅读时间）。
        last_ts_candidates = [
            to_int(sb.get("readUpdateTime"), 0),
            to_int(bsh.get("readUpdateTime"), 0),
            to_int(pb.get("updateTime"), 0),
        ]
        last_ts = max([t for t in last_ts_candidates if t > 0], default=0)
        last_read_date = ts_date(last_ts) if last_ts else None

        nrd = info.get("newRatingDetail") or {}
        if not isinstance(nrd, dict):
            nrd = {}
        new_rating = to_int(info.get("newRating"), 0)
        recommend = round(new_rating / 10.0, 1) if new_rating > 0 else None
        recommend_title = clean_str(nrd.get("title"), 30) or None
        recommend_count = to_int(info.get("newRatingCount"), 0) or None

        pub_time = clean_str(info.get("publishTime"), 40)
        publish_date = pub_time[:10] if re.match(r"^\d{4}-\d{2}-\d{2}", pub_time) else (pub_time or None)

        raw_cat = clean_str(info.get("category") or sb.get("category") or bsh.get("category"), 60)
        category_full = raw_cat or None
        category_main = raw_cat.split("-")[0].strip() if raw_cat else ""

        cover_url = clean_str(info.get("cover") or sb.get("cover") or bsh.get("cover") or extra.get("cover"), 600)
        if cover_url and not cover_url.startswith("https://"):
            cover_url = ""

        url = clean_str(info.get("deepLink") or sb.get("deepLink") or extra.get("deepLink") or info.get("readerLink"), 500)
        if url and not url.startswith("https://weread.qq.com/"):
            url = ""

        # 出版社简介：公开书籍介绍；截断到 800 字以内，并稍后统一过泄露扫描
        intro = clean_str(info.get("intro"), 800) or None

        rec = {
            "id": safe_id(bid),
            "title": title,
            "author": author,
            "translator": clean_str(info.get("translator"), 120) or None,
            "publisher": clean_str(info.get("publisher"), 120) or None,
            "publishDate": publish_date,
            "isbn": clean_str(info.get("isbn"), 32) or None,
            "category": category_main or None,
            "categoryFull": category_full,
            "cover": cover_url or None,
            "coverLocal": None,  # 封面本地化后回填
            "recommend": recommend,
            "recommendTitle": recommend_title,
            "recommendCount": recommend_count,
            "status": st,
            "progress": progress,
            "readingSeconds": int(reading_seconds),
            "finishDate": finish_date,
            "lastReadDate": last_read_date,
            "intro": intro,
            "url": url or None,
            "onShelf": bid in shelf_map,
            "_sort_finish_ts": finish_ts or 0,
            "_sort_last_ts": last_ts or 0,
        }
        out_books.append(rec)

    # 排序：在读 -> 已读完（按读完时间倒序）-> 闲置（按最近阅读倒序）
    def sort_key(b):
        return (
            STATUS_ORDER.get(b["status"], 9),
            -(b["_sort_finish_ts"] or 0) if b["status"] == "已读完" else -(b["_sort_last_ts"] or 0),
            b["title"],
        )

    out_books.sort(key=sort_key)
    for b in out_books:
        b.pop("_sort_finish_ts", None)
        b.pop("_sort_last_ts", None)

    # 聚合统计
    stats = {
        "total": len(out_books),
        "finished": sum(1 for b in out_books if b["status"] == "已读完"),
        "reading": sum(1 for b in out_books if b["status"] == "在读"),
        "idle": sum(1 for b in out_books if b["status"] == "闲置"),
        "onShelf": sum(1 for b in out_books if b["onShelf"]),
        "coverCount": 0,  # 封面下载后回填
    }

    overview = {
        "totalReadSeconds": max(0, to_int(overall.get("totalReadTime"), 0)),
        "readDays": max(0, to_int(overall.get("readDays"), 0)),
        "registDate": ts_date(overall.get("registTime")),
        "officialFinishedCount": max(0, to_int(share.get("finishReadingCount"), 0)),
        "officialReadCount": max(0, to_int(share.get("hadReadingCount"), 0)),
    }

    # 一级分类偏好（只取 categoryId == parentCategoryId 的一级分类；纯分类名 + 数字）
    cat_stats = []
    seen_cat = set()
    for c in (overall.get("preferCategory") or []):
        if not isinstance(c, dict):
            continue
        cid, pid = c.get("categoryId"), c.get("parentCategoryId")
        if cid is not None and pid is not None and to_int(cid) != to_int(pid):
            continue
        name = clean_str(c.get("categoryTitle") or c.get("parentCategoryTitle"), 30)
        if not name or name in seen_cat:
            continue
        seen_cat.add(name)
        cat_stats.append({
            "name": name,
            "readingSeconds": max(0, to_int(c.get("readingTime"), 0)),
            "bookCount": max(0, to_int(c.get("readingCount"), 0)),
        })
    cat_stats.sort(key=lambda x: -x["readingSeconds"])
    cat_stats = cat_stats[:10]

    # 年度汇总与月度分布（由东八区日时长直接聚合，保证与热力图严丝合缝）
    # 只保留截至今天有真实阅读时长的年份，避免年份标签里出现一排全空的年份
    today_cn = dt.datetime.now(TZ_CN).strftime("%Y-%m-%d")
    years = []
    heatmaps = {}
    for year in sorted(src["daily_by_year"].keys(), reverse=True):
        daymap = {d: sec for d, sec in src["daily_by_year"][year].items() if d <= today_cn}
        if not daymap:
            continue
        heatmaps[year] = dict(sorted(daymap.items()))
        monthly = [0] * 12
        for day, sec in daymap.items():
            month_idx = int(day[5:7]) - 1
            if 0 <= month_idx < 12:
                monthly[month_idx] += sec
        years.append({
            "year": int(year),
            "seconds": sum(daymap.values()),
            "days": sum(1 for v in daymap.values() if v > 0),
            "monthlySeconds": monthly,
        })

    manifest = src["manifest"]
    backup_at_raw = clean_str(manifest.get("generated_at"), 40)
    m_bak = re.match(r"^(\d{4}-\d{2}-\d{2})\s+(\d{2}:\d{2})", backup_at_raw)
    backup_at = f"{m_bak.group(1)} {m_bak.group(2)}" if m_bak else (backup_at_raw or None)

    now_iso = dt.datetime.now(TZ_CN).strftime("%Y-%m-%d %H:%M:%S+08:00")
    dataset = {
        "schema": 2,
        "generatedAt": now_iso,
        "meta": {
            "sourceName": SOURCE_REPO_NAME,
            "backupAt": backup_at,
            "skillVersion": clean_str(manifest.get("skill_version"), 20) or None,
            "publicRepo": PUBLIC_REPO_URL,
            "timezone": "Asia/Shanghai (UTC+8)",
            "privacyNote": "展示公开书目信息、聚合阅读统计，以及每日一句（仅选自微信读书「公开·所有人可见」想法及其关联划线原文）；私密或受限范围想法、纯个人划线书签、笔记、个人评分与私密书架书籍均不包含。",
        },
        "overview": overview,
        "stats": stats,
        "categoryStats": cat_stats,
        "years": years,
        "heatmaps": heatmaps,
        "books": out_books,
        "dailyQuotes": build_public_daily_quotes(src),
    }
    return dataset


# ---------------------------------------------------------------------------
# 封面下载（只用 weread_backup 里记录的 cover URL，不查外部图书 API）
# ---------------------------------------------------------------------------
def _detect_ext(data: bytes, url: str) -> str:
    if data[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    m = re.search(r"\.(jpg|jpeg|png|webp)(?:$|\?)", url, re.I)
    return ("." + m.group(1).lower().replace("jpeg", "jpg")) if m else ".jpg"


def _download_one(url: str, timeout: int = 15):
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (compatible; ReadingShelfSync/2.0)",
        "Accept": "image/*,*/*;q=0.8",
        "Referer": "https://weread.qq.com/",
    })
    # 先走环境默认代理，失败再试直连
    for opener in (urllib.request.build_opener(), urllib.request.build_opener(urllib.request.ProxyHandler({}))):
        try:
            with opener.open(req, timeout=timeout) as resp:
                body = resp.read()
            if len(body) < 100:
                raise ValueError("empty or tiny response")
            return body
        except Exception:
            continue
    return None


def localize_covers(dataset: dict, covers_dir: Path, repo_root: Path, *, offline=False, refresh=False, workers=6) -> None:
    covers_dir.mkdir(parents=True, exist_ok=True)
    state_path = covers_dir / "_sources.json"
    state = {} if refresh else (jload(state_path) or {})

    tasks = []
    referenced_files = set()

    for b in dataset["books"]:
        url = b.get("cover") or ""
        sid = b["id"]
        prev = state.get(sid) or {}
        prev_file = prev.get("file")
        # 缓存命中：URL 未变且文件存在
        if prev_file and prev.get("url") == url and (covers_dir / prev_file).is_file() and not refresh:
            referenced_files.add(prev_file)
            b["coverLocal"] = f"covers/{prev_file}"
            continue
        if not url or offline:
            # 离线模式下若已有本地旧文件但 URL 变了，也尽量沿用旧文件避免破图
            if prev_file and (covers_dir / prev_file).is_file():
                referenced_files.add(prev_file)
                b["coverLocal"] = f"covers/{prev_file}"
            continue
        tasks.append((sid, url, prev_file))

    def fetch(task):
        sid, url, prev_file = task
        for attempt in range(3):
            body = _download_one(url, timeout=15)
            if body:
                ext = _detect_ext(body, url)
                fname = f"{sid}{ext}"
                (covers_dir / fname).write_bytes(body)
                if prev_file and prev_file != fname:
                    old = covers_dir / prev_file
                    if old.is_file():
                        old.unlink()
                return sid, fname, url
            time.sleep(0.6 * (attempt + 1))
        return sid, None, url

    if tasks:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
            for sid, fname, url in ex.map(fetch, tasks):
                if fname:
                    state[sid] = {"url": url, "file": fname}
                    referenced_files.add(fname)
                elif (state.get(sid) or {}).get("file"):
                    # 重下失败保留旧图
                    prev_file = state[sid]["file"]
                    if (covers_dir / prev_file).is_file():
                        referenced_files.add(prev_file)

    for b in dataset["books"]:
        if b.get("coverLocal") is None:
            fname = (state.get(b["id"]) or {}).get("file")
            if fname and fname in referenced_files and (covers_dir / fname).is_file():
                b["coverLocal"] = f"covers/{fname}"

    # 清理不再被引用的旧封面图片（含旧版 yuedujilu 的 bk_*.jpg / bk_*.webp）
    for p in covers_dir.iterdir():
        if p.is_file() and p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"):
            if p.name not in referenced_files:
                p.unlink()

    # 同步清理封面缓存索引里已被移除（如不再公开的闲置书）的条目
    valid_ids = {b["id"] for b in dataset["books"]}
    state = {k: v for k, v in state.items() if k in valid_ids}
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    dataset["stats"]["coverCount"] = sum(1 for b in dataset["books"] if b.get("coverLocal"))


# ---------------------------------------------------------------------------
# 隐私自检（写出前强制执行）
# ---------------------------------------------------------------------------
def validate_schema_whitelist(dataset: dict) -> None:
    top_keys = set(dataset.keys())
    if top_keys != ALLOWED_TOP_KEYS:
        raise PrivacyLeakError(f"顶层字段不符合白名单（差异：{sorted(top_keys ^ ALLOWED_TOP_KEYS)}）")
    for i, b in enumerate(dataset["books"]):
        extra = set(b.keys()) - ALLOWED_BOOK_KEYS
        if extra:
            raise PrivacyLeakError(f"第 {i} 本书出现非白名单字段：{sorted(extra)}")
        if b["status"] not in PUBLIC_STATUSES:
            raise PrivacyLeakError(f"第 {i} 本书状态不允许公开（只能是已读完/在读）：{b['status']}")

    quotes = dataset.get("dailyQuotes")
    if not isinstance(quotes, list):
        raise PrivacyLeakError("dailyQuotes 必须是数组")
    seen_qids = set()
    for i, q in enumerate(quotes):
        if not isinstance(q, dict) or set(q.keys()) != ALLOWED_DAILY_QUOTE_KEYS:
            raise PrivacyLeakError(f"第 {i} 条每日一句字段不符合精确白名单（差异：{sorted(set(q.keys() if isinstance(q, dict) else []) ^ ALLOWED_DAILY_QUOTE_KEYS)}）")
        if not isinstance(q["id"], str) or not re.fullmatch(r"q\d{3,}", q["id"]) or q["id"] in seen_qids:
            raise PrivacyLeakError("每日一句 id 必须是唯一的顺序编号（形如 q001）")
        seen_qids.add(q["id"])
        if q["kind"] not in PUBLIC_QUOTE_KINDS:
            raise PrivacyLeakError("每日一句 kind 只允许「划线」或「想法」")
        if not isinstance(q["text"], str) or not (1 <= len(q["text"]) <= QUOTE_TEXT_MAX):
            raise PrivacyLeakError("每日一句 text 长度不合法")
        if q["passage"] is not None and (not isinstance(q["passage"], str) or not (1 <= len(q["passage"]) <= QUOTE_PASSAGE_MAX)):
            raise PrivacyLeakError("每日一句 passage 长度不合法")
        if q["kind"] == "划线" and q["passage"] is not None:
            raise PrivacyLeakError("划线类每日一句不应重复附带 passage")
        if not isinstance(q["bookId"], str) or not re.fullmatch(r"\d{1,20}", q["bookId"]):
            raise PrivacyLeakError("每日一句 bookId 必须是正规电子书数字书号")
        if not isinstance(q["bookTitle"], str) or not q["bookTitle"]:
            raise PrivacyLeakError("每日一句缺少出处书名")
        for nk in ("author", "chapter"):
            if q[nk] is not None and not isinstance(q[nk], str):
                raise PrivacyLeakError(f"每日一句 {nk} 类型不合法")
        if not isinstance(q["date"], str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", q["date"]):
            raise PrivacyLeakError("每日一句 date 必须是 YYYY-MM-DD")
        if q["bookUrl"] is not None and (not isinstance(q["bookUrl"], str) or not q["bookUrl"].startswith("https://weread.qq.com/")):
            raise PrivacyLeakError("每日一句 bookUrl 只允许微信读书官方 https 链接")


def verify_provenance(dataset: dict, src, finish_overrides: dict[str, str] | None = None) -> None:
    """第一层防线：数据血缘校验（零误判、零漏判）。

    - 书目字段：每个输出字符串字段严格等于公开来源字段（info/shelf）清洗后的值，绝不来自想法或划线；
    - 每日一句 dailyQuotes：必须与 build_public_daily_quotes(src) 重新计算的公开候选池逐条完全相等。
      该函数只接受「所有人可见」且书籍当前显式非私密的 type=1 划线想法，精确相等从机制上证明
      没有任何字符来自私密/受限想法、纯划线书签 markText、summary 或 notes，且任何手工篡改都会失败。
    - 读完日期 finishDate 只允许等于源库 finishTime 的东八区日期，或校正表里的手动校正值。
    """
    finish_overrides = finish_overrides or {}
    shelf_map = {
        str(b.get("bookId")): b
        for b in (src["shelf"].get("books") or [])
        if b.get("bookId") and to_int(b.get("secret"), 0) != 1
    }
    extra_map = {}
    for bid_list_src in [src["overall"].get("readLongest") or []]:
        for it in bid_list_src:
            bk = (it or {}).get("book") or (it or {}).get("bookInfo") or {}
            if isinstance(bk, dict) and bk.get("bookId"):
                extra_map[str(bk["bookId"])] = bk

    for b in dataset["books"]:
        bid = b["id"]
        bj = src["books_json"].get(bid) or {}
        info = bj.get("info") if isinstance(bj.get("info"), dict) else {}
        sb = shelf_map.get(bid) or {}
        bsh = bj.get("shelf") if isinstance(bj.get("shelf"), dict) and to_int(bj["shelf"].get("secret"), 0) != 1 else {}
        extra = extra_map.get(bid) or {}
        nrd = info.get("newRatingDetail") if isinstance(info.get("newRatingDetail"), dict) else {}

        # 如果是私密书架书，本来就不该出现在 dataset 里
        orig_shelf = src["books_json"].get(bid, {}).get("shelf")
        if isinstance(orig_shelf, dict) and to_int(orig_shelf.get("secret"), 0) == 1:
            raise PrivacyLeakError(f"私密书架书籍（长度 {len(bid)} 的 ID）混入公开列表，已拦截。")
        for s_b in (src["shelf"].get("books") or []):
            if str(s_b.get("bookId")) == bid and to_int(s_b.get("secret"), 0) == 1:
                raise PrivacyLeakError("私密书架书籍混入公开列表，已拦截。")

        raw_cat = clean_str(info.get("category") or sb.get("category") or bsh.get("category"), 60)
        pub_time = clean_str(info.get("publishTime"), 40)
        exp_publish_date = pub_time[:10] if re.match(r"^\d{4}-\d{2}-\d{2}", pub_time) else (pub_time or None)

        exp_cover = clean_str(info.get("cover") or sb.get("cover") or bsh.get("cover") or extra.get("cover"), 600)
        if not exp_cover.startswith("https://"):
            exp_cover = ""

        exp_url = clean_str(info.get("deepLink") or sb.get("deepLink") or extra.get("deepLink") or info.get("readerLink"), 500)
        if not exp_url.startswith("https://weread.qq.com/"):
            exp_url = ""

        pb = ((bj.get("progress") or {}).get("book")) or {}
        if not isinstance(pb, dict):
            pb = {}
        if b.get("status") == "已读完":
            exp_finish = finish_overrides.get(bid) or ts_date(to_int(pb.get("finishTime"), 0))
        else:
            exp_finish = None

        expectations = {
            "title": clean_str(info.get("title") or sb.get("title") or extra.get("title"), 200),
            "author": clean_str(info.get("author") or sb.get("author") or extra.get("author"), 120),
            "translator": clean_str(info.get("translator"), 120) or None,
            "publisher": clean_str(info.get("publisher"), 120) or None,
            "publishDate": exp_publish_date,
            "isbn": clean_str(info.get("isbn"), 32) or None,
            "category": (raw_cat.split("-")[0].strip() if raw_cat else "") or None,
            "categoryFull": raw_cat or None,
            "cover": exp_cover or None,
            "recommendTitle": clean_str(nrd.get("title"), 30) or None,
            "intro": clean_str(info.get("intro"), 800) or None,
            "url": exp_url or None,
            "finishDate": exp_finish,
        }
        # coverLocal 只能是我们自己生成的 covers/<安全文件名> 形式
        cl = b.get("coverLocal")
        if cl is not None and not re.fullmatch(r"covers/[A-Za-z0-9_-]+\.(jpg|png|webp)", str(cl)):
            raise PrivacyLeakError("coverLocal 不是合法的本地封面相对路径，已拦截。")

        for field, expected in expectations.items():
            if b.get(field) != expected:
                raise PrivacyLeakError(
                    f"血缘自检拦截：书籍索引 {dataset['books'].index(b)} 的字段 {field} "
                    "与公开来源字段不一致（可能被注入了非公开文本），已拒绝写入。"
                )

    # 每日一句：与按公开规则重算的候选池做精确相等比对（任何多字、少字、调序、夹带都会失败）
    expected_quotes = build_public_daily_quotes(src)
    if dataset.get("dailyQuotes") != expected_quotes:
        raise PrivacyLeakError("血缘自检拦截：dailyQuotes 与源库公开候选池不完全一致（可能混入非公开内容或被篡改），已拒绝写入。")


def assert_no_leaks(dataset: dict, readme_text: str, canaries: dict) -> None:
    """第二层防线：无歧义秘密标识与私密书架零容忍扫描 + 字段名黑名单。"""
    validate_schema_whitelist(dataset)

    payload_json = json.dumps(dataset, ensure_ascii=False)
    combined_raw = payload_json + "\n" + readme_text

    for token in canaries["exact_substrings"]:
        if token and token in combined_raw:
            raise PrivacyLeakError(
                f"泄露自检拦截：发现敏感标识符（长度 {len(token)}）出现在公开输出中，已拒绝写入。"
            )
    for phrase in canaries["compact_tokens"]:
        if phrase and phrase in combined_compact_text(combined_raw):
            # compact_tokens 里只放私密书架标题与长签名等高置信秘密（见 build_canaries）
            raise PrivacyLeakError(
                f"泄露自检拦截：发现私密书目或签名文本（长度 {len(phrase)} 字）出现在公开输出中，已拒绝写入。"
            )

    forbidden_key_re = re.compile(
        r'"(review|reviews|myReviews|myRating|highlights?|markText|abstract|summary|noteCount|'
        r'bookmarkCount|reviewCount|userVid|signature|vDesc|avatar|secret|content|htmlContent|reviewId|bookmarkId)"\s*:'
    )
    if forbidden_key_re.search(payload_json):
        raise PrivacyLeakError("泄露自检拦截：JSON 中出现被禁用的敏感字段名，已拒绝写入。")


def combined_compact_text(s: str) -> str:
    return norm_compact(s)


# ---------------------------------------------------------------------------
# 公开 README（不列私密书评/笔记，主入口指向网站）
# ---------------------------------------------------------------------------
def _fmt_hours(seconds: int) -> str:
    h = seconds / 3600.0
    return f"{h:.1f}" if h < 100 else f"{h:.0f}"


def render_readme(dataset: dict, site_url: str = DEFAULT_SITE_URL) -> str:
    s = dataset["stats"]
    ov = dataset["overview"]
    meta = dataset["meta"]
    lines = [
        "# 读书无禁区",
        "",
        f"完整书架、筛选与阅读统计请访问在线网站：**[读书无禁区 ↗]({site_url})**",
        "",
        f"数据唯一来源：微信读书私有备份 `{meta['sourceName']}`，经自动脱敏后同步。",
        "",
        "## 阅读概览",
        "",
        f"- 主页展示书目：**{s['total']}** 本（在读 **{s['reading']}** · 已读完 **{s['finished']}**）",
        f"- 微信读书累计阅读：**{_fmt_hours(ov['totalReadSeconds'])}** 小时 · **{ov['readDays']}** 天",
    ]
    if ov["officialFinishedCount"] and ov["officialFinishedCount"] != s["finished"]:
        lines.append(
            f"- 注：微信读书官方口径读完 **{ov['officialFinishedCount']}** 本，"
            f"其中 {ov['officialFinishedCount'] - s['finished']} 本已移出书架且无本地书目详情，网站当前展示可还原详情的 {s['finished']} 本。"
        )
    lines += [
        f"- 数据备份时间：{meta['backupAt'] or '未知'}（东八区）",
        "",
        "## 说明",
        "",
        f"- 主页只收录已读完、正在读或读了大半（进度 ≥ {PUBLIC_SHELF_MIN_PROGRESS}%）的书；仅加书架而未深入阅读的闲置书不展示。",
        "- 网站展示公开书目信息（封面、书名、作者、分类、出版社公开简介、微信读书公开推荐值）与阅读进度，支持按状态、分类筛选与搜索。",
        "- 「每日一句」每天按东八区日期轮换展示一条公开划线或想法并标注书名、作者、章节与日期出处：只选自微信读书「公开 · 所有人可见」的划线想法（非私密书架电子书）及其一同公开的划线原文。",
        "- 仅自己可见、仅互相关注可见、屏蔽好友、仅本书可见的内容，以及纯个人划线书签、书评评分、笔记均不展示；微信读书里标记为「私密书架」的书已整本剔除（含其全部想法）。",
        "",
        "---",
        "",
        f"_网站代码与公开快照见 [`web/`]({PUBLIC_REPO_URL}/tree/main/web)，构建与隐私规则见 [`SETUP.md`]({PUBLIC_REPO_URL}/blob/main/SETUP.md)。_  ",
        "_本页由 `scripts/sync_weread.py` 自动生成，请勿手动编辑。_",
        "",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def default_source_dir() -> Path:
    env = os.environ.get("WEREAD_SOURCE")
    if env:
        return Path(env)
    sibling = Path(__file__).resolve().parents[2] / "weread_backup"
    if sibling.is_dir():
        return sibling
    return Path("source")


def run(source_dir: Path, repo_root: Path, *, offline=False, refresh_covers=False, workers=6, site_url=DEFAULT_SITE_URL) -> dict:
    data_dir = validate_source(source_dir)
    src = load_source(data_dir)
    secret_count = len(collect_secret_ids(src))
    canaries = build_canaries(src, collect_secret_ids(src))

    finish_overrides = load_finish_overrides(Path(__file__).resolve().parent / FINISH_OVERRIDES_FILENAME)
    dataset = build_dataset(src, source_dir, finish_overrides)
    covers_dir = repo_root / "web" / "public" / "covers"
    localize_covers(dataset, covers_dir, repo_root, offline=offline, refresh=refresh_covers, workers=workers)

    readme_text = render_readme(dataset, site_url=site_url)

    # 先自检（血缘校验 + 秘密子串扫描 + 白名单），全部通过才落盘
    verify_provenance(dataset, src, finish_overrides)
    assert_no_leaks(dataset, readme_text, canaries)

    json_path = repo_root / "web" / "public" / "data" / "books.json"
    json_path.parent.mkdir(parents=True, exist_ok=True)

    # 幂等处理：若除生成时间戳外的公开内容完全未变，沿用旧 generatedAt，避免定时任务产生空提交
    old = jload(json_path)
    if isinstance(old, dict) and old.get("generatedAt"):
        cur_cmp = {k: v for k, v in dataset.items() if k != "generatedAt"}
        old_cmp = {k: v for k, v in old.items() if k != "generatedAt"}
        if cur_cmp == old_cmp:
            dataset["generatedAt"] = old["generatedAt"]

    json_path.write_text(json.dumps(dataset, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    readme_path = repo_root / "README.md"
    readme_path.write_text(readme_text, encoding="utf-8")

    s = dataset["stats"]
    print(f"[OK] 数据源：{data_dir.parent}（仅此一个来源）")
    print(f"[OK] 私密书架过滤：剔除 {secret_count} 本（书名与 ID 不进入任何输出与日志）")
    print(f"[OK] 公开书架：{s['total']} 本（在读 {s['reading']} / 已读完 {s['finished']}），本地封面 {s['coverCount']} 张")
    applied_overrides = sum(1 for b in dataset["books"] if b["id"] in finish_overrides)
    if finish_overrides:
        print(f"[OK] 读完日期手动校正：{applied_overrides}/{len(finish_overrides)} 条生效（仅覆盖 finishDate 与排序）")
    print(f"[OK] 每日一句：公开轮换池 {len(dataset['dailyQuotes'])} 条（划线 {sum(1 for q in dataset['dailyQuotes'] if q['kind'] == '划线')} / 想法 {sum(1 for q in dataset['dailyQuotes'] if q['kind'] == '想法')}）")
    print("[OK] 隐私自检通过：每日一句仅限精确匹配的公开池；私密/受限想法、纯划线书签、笔记、私密评分、userVid、私密书名零泄露")
    print(f"[OK] 已写入：{json_path.relative_to(repo_root)}、README.md")
    return dataset


def main():
    ap = argparse.ArgumentParser(description="从 weread_backup 生成脱敏后的公开阅读网站数据与 README")
    ap.add_argument("--source", default=str(default_source_dir()), help="weread_backup 本地检出目录")
    ap.add_argument("--repo-root", default=str(Path(__file__).resolve().parents[1]), help="Reading 仓库根目录")
    ap.add_argument("--offline", action="store_true", help="不联网下载封面，沿用已有本地封面")
    ap.add_argument("--refresh-covers", action="store_true", help="忽略缓存强制重下封面")
    ap.add_argument("--workers", type=int, default=6, help="封面下载并发数")
    ap.add_argument("--site-url", default=DEFAULT_SITE_URL, help="README 中指向在线网站的链接")
    args = ap.parse_args()

    run(
        Path(args.source).resolve(),
        Path(args.repo_root).resolve(),
        offline=args.offline,
        refresh_covers=args.refresh_covers,
        workers=args.workers,
        site_url=args.site_url,
    )


if __name__ == "__main__":
    main()
