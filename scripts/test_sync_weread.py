#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""sync_weread.py 的离线测试：验证状态推导、东八区日期、字段白名单与泄露自检确实能拦截隐私。"""

from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sync_weread as sw  # noqa: E402


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def make_fixture(root: Path) -> Path:
    """构造一个含多种隐私诱饵的假 weread_backup 目录。"""
    data = root / "data"
    secret_id = "SECRET999"
    write_json(data / "manifest.json", {
        "generated_at": "2026-12-22 10:02:03 +0800",
        "skill_version": "1.0.7",
        "counts": {"shelf_books": 4},
    })
    write_json(data / "shelf.json", {
        "books": [
            {"bookId": "111", "title": "公开已读书", "author": "作者甲", "category": "文学-小说",
             "cover": "https://cdn.weread.qq.com/cover/111.jpg", "finishReading": 1,
             "readUpdateTime": 1794716902, "secret": 0,
             "deepLink": "https://weread.qq.com/book-detail?type=1&v=aaa"},
            {"bookId": "222", "title": "公开在读中", "author": "作者乙", "category": "经济理财-财经",
             "cover": "https://cdn.weread.qq.com/cover/222.jpg", "finishReading": 0,
             "readUpdateTime": 1797865946, "secret": 0},
            {"bookId": "333", "title": "藏书组闲置书", "author": "作者丙", "category": "社会文化",
             "cover": "", "finishReading": 0, "readUpdateTime": 0, "secret": 0},
            {"bookId": "666", "title": "未识别组名的书", "author": "作者己", "category": "文学",
             "cover": "", "finishReading": 0, "readUpdateTime": 0, "secret": 0},
            {"bookId": "777", "title": "本周在读未分组书", "author": "作者庚", "category": "文学",
             "cover": "", "finishReading": 0, "readUpdateTime": 0, "secret": 0},
            {"bookId": "888", "title": "藏书但读了大半", "author": "作者辛", "category": "文学",
             "cover": "", "finishReading": 0, "readUpdateTime": 1797865900, "secret": 0},
            {"bookId": secret_id, "title": "绝密私密书架书名XYZ", "author": "私密作者",
             "category": "私密分类", "cover": "https://cdn.weread.qq.com/secret.jpg",
             "finishReading": 0, "readUpdateTime": 1797000000, "secret": 1},
        ],
        "archive": [
            {"name": "藏书", "bookIds": ["333", "888"]},
            {"name": "私人书单分组名AAA", "bookIds": ["666"]},
        ],
    })

    def book_obj(bid, title, intro, extra_pb=None, secret=0):
        return {
            "bookId": bid,
            "info": {
                "bookId": bid, "title": title, "author": "作者" + bid,
                "translator": "译者" + bid, "publisher": "测试出版社",
                "publishTime": "2024-05-01 00:00:00", "isbn": "9787000000" + bid[-1],
                "category": "文学-小说", "intro": intro,
                "newRating": 766, "newRatingCount": 23097,
                "newRatingDetail": {"title": "值得一读", "myRating": "good", "good": 17607},
                "deepLink": f"https://weread.qq.com/book-detail?type=1&v={bid}",
            },
            "progress": {"book": {"progress": 45, "readingTime": 1234,
                                  "summary": "私密阅读位置上下文摘录RRR", **(extra_pb or {})}},
            "chapters": {"chapters": [
                {"chapterUid": 7, "chapterIdx": 3, "title": "第三章 公开目录章节名"},
            ]},
            "highlights": {"updated": [
                {"markText": "这段私密划线原文ABCDEFGHIJKLMN", "bookmarkId": "bm1", "createTime": 1797000001}
            ]},
            "myReviews": {"reviews": [{"review": {
                "content": "这是我绝对私密的读后感XYZ123",
                "abstract": "私密划线想法摘要QQQ",
                "htmlContent": "<p>这是我绝对私密的读后感XYZ123</p>",
                "userVid": "381228955", "reviewId": "reviewidsecret001",
                "author": {"userVid": "381228955", "name": "测试昵称", "vDesc": "私密个人签名VDesc",
                           "signature": "私密签名signature", "avatar": "https://avatar/x.jpg"},
            }}]},
            "shelf": {"bookId": bid, "secret": secret, "finishReading": 0},
            "notebook": {"readingProgress": 45, "noteCount": 10, "reviewCount": 2},
        }

    write_json(data / "books" / "111.json", book_obj("111", "公开已读书", "公开的出版社简介一", {
        "finishTime": 1794716902, "progress": 97, "readingTime": 7005,
    }, secret=0))
    # 把已读书的 shelf.finishReading 在 book json 里也标 1
    b111 = json.loads((data / "books" / "111.json").read_text(encoding="utf-8"))
    b111["shelf"]["finishReading"] = 1
    write_json(data / "books" / "111.json", b111)

    write_json(data / "books" / "222.json", book_obj("222", "公开在读中", "公开的出版社简介二", {"progress": 12, "readingTime": 3600}))
    # 333 在「藏书」分组里：即使翻过 4%、周排行也有 500 秒，分组优先仍判闲置
    write_json(data / "books" / "333.json", book_obj("333", "藏书组闲置书", "", {"progress": 4, "readingTime": 600}))
    write_json(data / "books" / "666.json", book_obj("666", "未识别组名的书", "", {"progress": 1, "readingTime": 100}))
    write_json(data / "books" / "777.json", book_obj("777", "本周在读未分组书", "", {"progress": 1, "readingTime": 120}))
    # 888 在「藏书」分组（内部分类判闲置），但进度 68%（读了大半）→ 公开主页保留并归为在读
    write_json(data / "books" / "888.json", book_obj("888", "藏书但读了大半", "公开简介八", {"progress": 68, "readingTime": 5400}))
    write_json(data / "readdata" / "weekly.json", {
        "readLongest": [
            {"book": {"bookId": "333", "title": "藏书组闲置书"}, "readTime": 500},
            {"book": {"bookId": "777", "title": "本周在读未分组书"}, "readTime": 120},
        ],
    })
    write_json(data / "readdata" / "monthly.json", {"readLongest": []})
    write_json(data / "books" / f"{secret_id}.json", book_obj(secret_id, "绝密私密书架书名XYZ", "私密书的简介", secret=1))

    # 一本已移出书架、只出现在 notebooks/books_json 里的读完书
    off = book_obj("444", "已下架读完书", "公开简介四", {"finishTime": 1794129822})
    write_json(data / "books" / "444.json", off)

    write_json(data / "readdata" / "overall.json", {
        "totalReadTime": 98123,
        "readDays": 63,
        "registTime": 1583800244,
        "preferTime": [0, 15, 1369],
        "preferTimeWord": "偏好下午阅读",
        "preferCategory": [
            {"categoryId": 1000000, "parentCategoryId": 1000000, "categoryTitle": "个人成长", "readingCount": 6, "readingTime": 45782},
            {"categoryId": 100001, "parentCategoryId": 100000, "categoryTitle": "社会小说", "readingCount": 12, "readingTime": 7057},
        ],
        "shareInfo": {
            "finishReadingBookIds": ["111", "444", "OFFSHELF_MISSING"],
            "finishReadingCount": 3,
            "hadReadingBookIds": ["111", "222", "444"],
            "hadReadingCount": 4,
            "notesCount": 242,
        },
        "readLongest": [
            {"book": {"bookId": "555", "title": "读最久补全书", "author": "作者丁", "cover": ""}, "readTime": 41130, "tags": ["笔记最多"]},
        ],
    })
    # 动态构造东八区明天的零点时间戳（一定尚未到达），验证热力图绝不收录未来日期
    tomorrow_cn = (sw.dt.datetime.now(sw.TZ_CN) + sw.dt.timedelta(days=1)).strftime("%Y-%m-%d")
    tomorrow_ts = str(sw.date_start_ts(tomorrow_cn))
    write_json(data / "readdata" / "annually_2026.json", {
        # 1767196800 是 UTC 2025-12-31 16:00:00，即东八区 2026-01-01 00:00:00
        # 1797782400 是东八区 2026-12-21（相对当前时间已是过去日期）
        "dailyReadTimes": {"1767196800": 1200, "1797782400": 600, tomorrow_ts: 9999},
    })
    # 全 0 年份不应出现在年份标签与热力图里
    write_json(data / "readdata" / "annually_2024.json", {
        "dailyReadTimes": {"1704038400": 0, "1704124800": 0},
    })
    # 造一个 yuedujilu 风格的文件放在旁边，验证管线绝不读它
    write_json(data / "reviews.json", [{"book_id": "111", "content": "旧数据源书评绝不能出现"}])

    # ---------------- 每日一句测试诱饵：公开候选 vs 各类私密/受限诱饵 ----------------
    def add_review(bid, rv, detail_flags=None):
        bp = data / "books" / f"{bid}.json"
        obj = json.loads(bp.read_text(encoding="utf-8"))
        obj["myReviews"]["reviews"].append({"reviewId": rv.get("reviewId"), "review": rv})
        write_json(bp, obj)
        if detail_flags is not None:
            df = dict(detail_flags)
            write_json(data / "review_details" / f"{rv['reviewId']}.json", {
                "reviewId": rv["reviewId"], "review": df,
                "htmlContent": "<p>详情正文绝不能被读取</p>",
                "comments": [{"content": "评论内容绝不能被读取"}],
            })

    # 1) 完全公开（全 0）：应进池，并拆成「划线」与「想法」两条
    add_review("111", {
        "reviewId": "PUB_REVIEW_ID_0001", "type": 1, "flag": 0,
        "isPrivate": 0, "friendship": 0, "notVisibleToFriends": 0, "onlyVisibleOneBook": 0,
        "abstract": "公开想法附带的划线原文111", "content": "我公开发表的想法正文AAA",
        "chapterUid": 7, "createTime": 1760000000, "userVid": "381228955",
    }, detail_flags={"isPrivate": 0, "friendship": 0, "notVisibleToFriends": 0, "onlyVisibleOneBook": 0, "flag": 0})

    # 2) proto 默认零值缺省（isPrivate/flag 等字段未出现）：仍属公开，应进池
    add_review("111", {
        "reviewId": "PUB_REVIEW_ID_0002", "type": 1,
        "abstract": "缺省零值的公开划线222", "content": "缺省零值的公开想法BBB",
        "chapterUid": 7, "createTime": 1760000100,
    })

    # 2b) 另一本非私密书上的公开想法：验证多书出处
    add_review("222", {
        "reviewId": "PUB_REVIEW_ID_0003", "type": 1, "flag": 0, "isPrivate": 0,
        "abstract": "第二本书公开划线333", "content": "第二本书公开想法CCC",
        "chapterUid": 7, "createTime": 1760000150,
    })

    # 以下全部必须被排除：
    add_review("111", {  # 私密（isPrivate=1, flag=8）
        "reviewId": "PRIV_REVIEW_0001", "type": 1, "isPrivate": 1, "flag": 8,
        "abstract": "私密想法里的划线EEE", "content": "私密想法正文FFF", "createTime": 1760000200,
    })
    add_review("111", {  # 仅互相关注可见（friendship=1）
        "reviewId": "FRIEND_REVIEW_001", "type": 1, "isPrivate": 0, "friendship": 1, "flag": 0,
        "abstract": "仅关注可见划线GGG", "content": "仅关注可见想法HHH", "createTime": 1760000201,
    })
    add_review("111", {  # 屏蔽好友（notVisibleToFriends=1，即使 flag=0 也拦截）
        "reviewId": "BLOCKFRIEND_RV_001", "type": 1, "isPrivate": 0, "friendship": 0,
        "notVisibleToFriends": 1, "flag": 0,
        "abstract": "屏蔽好友的划线III", "content": "屏蔽好友的想法JJJ", "createTime": 1760000202,
    })
    add_review("111", {  # 仅本书可见（onlyVisibleOneBook=1, flag=1073741824）
        "reviewId": "ONEBOOK_REVIEW_001", "type": 1, "isPrivate": 0,
        "onlyVisibleOneBook": 1, "flag": 1073741824,
        "abstract": "仅本书可见划线KKK", "content": "仅本书可见想法LLL", "createTime": 1760000203,
    })
    add_review("111", {  # 列表里写公开、详情里却是私密（详情交叉校验必须拦截）
        "reviewId": "CONFLICT_RV_0001", "type": 1, "isPrivate": 0, "flag": 0,
        "abstract": "列表公开详情私密划线MMM", "content": "列表公开详情私密想法NNN", "createTime": 1760000204,
    }, detail_flags={"isPrivate": 1, "friendship": 0, "notVisibleToFriends": 0, "onlyVisibleOneBook": 0, "flag": 8})
    add_review("111", {  # @他人 的不进
        "reviewId": "ATUSER_RV_000001", "type": 1, "isPrivate": 0, "flag": 0,
        "atUserVids": ["999888777"], "abstract": "艾特他人的公开划线OOO", "content": "艾特他人的想法PPP", "createTime": 1760000205,
    })
    add_review("111", {  # type=4 整本书评不进（本功能只做划线/想法）
        "reviewId": "BOOKREVIEW_RV_001", "type": 4, "isPrivate": 0, "flag": 0, "star": 100,
        "content": "公开整本书评也不进每日一句QQQ", "createTime": 1760000206,
    })
    add_review(secret_id, {  # 私密书架书即使想法标公开也绝不进
        "reviewId": "SECRETBOOK_RV_001", "type": 1, "isPrivate": 0, "flag": 0,
        "abstract": "私密书架书的公开想法划线RRR", "content": "私密书架书的公开想法SSS", "createTime": 1760000207,
    })
    add_review("444", {  # 已移出当前书架（shelf.json 无此书）的书无法确认当前 secret，不进
        "reviewId": "OFFSHELF_RV_0001", "type": 1, "isPrivate": 0, "flag": 0,
        "abstract": "已下架书的公开想法划线TTT", "content": "已下架书的公开想法UUU", "createTime": 1760000208,
    })
    # 导入文件 CB_ 书（即便 secret=0）不进
    shelf_path = data / "shelf.json"
    shelf_obj = json.loads(shelf_path.read_text(encoding="utf-8"))
    shelf_obj["books"].append({"bookId": "CB_IMPORT001", "title": "导入文件书名VVV", "author": "某人", "secret": 0})
    write_json(shelf_path, shelf_obj)
    cb_obj = book_obj("CB_IMPORT001", "导入文件书名VVV", "导入简介", secret=0)
    write_json(data / "books" / "CB_IMPORT001.json", cb_obj)
    add_review("CB_IMPORT001", {
        "reviewId": "IMPORT_RV_000001", "type": 1, "isPrivate": 0, "flag": 0,
        "abstract": "导入文件公开想法划线WWW", "content": "导入文件公开想法XXX", "createTime": 1760000209,
    })
    return root


class SyncWereadTest(unittest.TestCase):
    def build(self, source_root: Path):
        data_dir = sw.validate_source(source_root)
        src = sw.load_source(data_dir)
        secret_ids = sw.collect_secret_ids(src)
        canaries = sw.build_canaries(src, secret_ids)
        ds = sw.build_dataset(src, source_root)
        readme = sw.render_readme(ds)
        sw.verify_provenance(ds, src)
        sw.assert_no_leaks(ds, readme, canaries)
        return ds, readme, canaries, src

    def test_whitelist_and_privacy_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            src_root = make_fixture(Path(tmp) / "weread_backup")
            ds, readme, _, _ = self.build(src_root)

            ids = {b["id"] for b in ds["books"]}
            self.assertNotIn("SECRET999", ids)  # secret=1 剔除
            self.assertIn("444", ids)           # 已移出书架但读完的书保留
            self.assertIn("888", ids)           # 读了大半（68%）的藏书保留并归为在读
            for hidden in ("333", "666", "555"):
                self.assertNotIn(hidden, ids)   # 闲置低进度书不进入公开快照
            self.assertEqual(ds["stats"]["total"], len(ids))
            self.assertEqual(ds["stats"]["idle"], 0)

            blob = json.dumps(ds, ensure_ascii=False) + readme
            for forbidden in [
                "绝密私密书架书名XYZ", "SECRET999", "私密分类",
                "这是我绝对私密的读后感XYZ123", "私密划线想法摘要QQQ",
                "这段私密划线原文ABCDEFGHIJKLMN", "私密阅读位置上下文摘录RRR",
                "私密个人签名VDesc", "私密签名signature", "381228955", "reviewidsecret001",
                "私人书单分组名AAA", "笔记最多", "旧数据源书评绝不能出现", "myRating",
                "偏好下午阅读", "notesCount", "noteCount", "reviewCount",
                "藏书组闲置书", "未识别组名的书", "读最久补全书",  # 被隐藏的闲置书连书名都不进公开产物
                # 每日一句：所有私密/受限/不合口径的想法诱饵一律不出现
                "私密想法里的划线EEE", "私密想法正文FFF",
                "仅关注可见划线GGG", "仅关注可见想法HHH",
                "屏蔽好友的划线III", "屏蔽好友的想法JJJ",
                "仅本书可见划线KKK", "仅本书可见想法LLL",
                "列表公开详情私密划线MMM", "列表公开详情私密想法NNN",
                "艾特他人的公开划线OOO", "艾特他人的想法PPP",
                "公开整本书评也不进每日一句QQQ",
                "私密书架书的公开想法划线RRR", "私密书架书的公开想法SSS",
                "已下架书的公开想法划线TTT", "已下架书的公开想法UUU",
                "导入文件公开想法划线WWW", "导入文件公开想法XXX", "导入文件书名VVV",
                "详情正文绝不能被读取", "评论内容绝不能被读取",
                "PUB_REVIEW_ID_0001", "PRIV_REVIEW_0001",  # reviewId 绝不输出
            ]:
                self.assertNotIn(forbidden, blob, f"泄露了：{forbidden}")

            # 公开字段正常保留
            b111 = next(b for b in ds["books"] if b["id"] == "111")
            self.assertEqual(b111["intro"], "公开的出版社简介一")
            self.assertEqual(b111["recommend"], 76.6)
            self.assertEqual(b111["recommendTitle"], "值得一读")
            self.assertEqual(b111["category"], "文学")
            self.assertEqual(b111["categoryFull"], "文学-小说")
            self.assertEqual(b111["publisher"], "测试出版社")
            self.assertEqual(b111["translator"], "译者111")

    def test_status_and_timezone(self):
        with tempfile.TemporaryDirectory() as tmp:
            src_root = make_fixture(Path(tmp) / "weread_backup")
            ds, _, _, _ = self.build(src_root)
            by_id = {b["id"]: b for b in ds["books"]}

            self.assertEqual(by_id["111"]["status"], "已读完")
            self.assertEqual(by_id["222"]["status"], "在读")    # 未分组：进度 12% 且 >=30 分钟
            self.assertEqual(by_id["777"]["status"], "在读")    # 未分组：本周阅读排行有真实时长
            self.assertEqual(by_id["444"]["status"], "已读完")  # 已移出书架但有官方读完标记
            self.assertEqual(by_id["888"]["status"], "在读")    # 读了大半（>=50%）的藏书保留并按在读展示
            for hidden in ("333", "666", "555"):
                self.assertNotIn(hidden, by_id)                 # 纯闲置书不公开
            self.assertEqual(ds["stats"]["idle"], 0)
            self.assertEqual(ds["stats"]["idle"] + ds["stats"]["reading"] + ds["stats"]["finished"], ds["stats"]["total"])

            # 内部状态分类函数仍准确识别「闲置」；公开准入规则再把它挡在外面
            self.assertEqual(sw.status_of("333", None, {"progress": 4, "readingTime": 600}, set(),
                                          group_status="闲置", recent_active_ids={"333"}), "闲置")
            self.assertEqual(sw.status_of("666", None, {"progress": 1, "readingTime": 100}, set()), "闲置")
            self.assertTrue(sw.is_public_shelf_book("已读完", 0))
            self.assertTrue(sw.is_public_shelf_book("在读", 12))
            self.assertTrue(sw.is_public_shelf_book("闲置", 50))
            self.assertFalse(sw.is_public_shelf_book("闲置", 49))

            # 1794716902 在 UTC 是 2026-11-15 04:28:22，东八区仍是 2026-11-15
            self.assertEqual(by_id["111"]["finishDate"], "2026-11-15")
            # 东八区零点 1767196800 必须算 2026-01-01，而不是 UTC 的 2025-12-31；明天（未来日期）必须被剔除
            today_cn = sw.dt.datetime.now(sw.TZ_CN).strftime("%Y-%m-%d")
            self.assertTrue(all(d <= today_cn for d in ds["heatmaps"]["2026"].keys()))
            self.assertIn("2026-01-01", ds["heatmaps"]["2026"])
            tomorrow_cn = (sw.dt.datetime.now(sw.TZ_CN) + sw.dt.timedelta(days=1)).strftime("%Y-%m-%d")
            self.assertNotIn(tomorrow_cn, ds["heatmaps"]["2026"])
            # 2024 全 0，不进年份列表与热力图
            self.assertNotIn("2024", ds["heatmaps"])
            self.assertNotIn(2024, [y["year"] for y in ds["years"]])
            y2026 = next(y for y in ds["years"] if y["year"] == 2026)
            self.assertEqual(y2026["monthlySeconds"][0], 1200)
            self.assertEqual(sum(y2026["monthlySeconds"]), sum(ds["heatmaps"]["2026"].values()))
            self.assertEqual(y2026["seconds"], sum(ds["heatmaps"]["2026"].values()))

            # 分类偏好只保留一级分类
            self.assertEqual([c["name"] for c in ds["categoryStats"]], ["个人成长"])

            # README 只保留入口与聚合概览：不出现书评区，也不逐本罗列书目表格
            self.assertNotIn("## 书评", readme_or(ds))
            self.assertNotIn("## 书架", readme_or(ds))
            for b in ds["books"]:
                self.assertNotIn(b["title"], readme_or(ds))

    def test_finish_date_overrides(self):
        with tempfile.TemporaryDirectory() as tmp:
            src_root = make_fixture(Path(tmp) / "weread_backup")
            data_dir = sw.validate_source(src_root)
            src = sw.load_source(data_dir)

            # 只给 111 校正：444 仍用源库 finishTime（东八区 2026-11-08），未匹配到书的条目忽略
            overrides = {"111": "2020-02-03", "NOT_IN_DATASET": "2021-01-01"}
            ds = sw.build_dataset(src, src_root, overrides)
            by_id = {b["id"]: b for b in ds["books"]}
            self.assertEqual(by_id["111"]["finishDate"], "2020-02-03")
            self.assertEqual(by_id["444"]["finishDate"], "2026-11-08")
            # 已读完按校正后的日期倒序：444(2026-11-08) 在 111(2020-02-03) 前面
            finished_order = [b["id"] for b in ds["books"] if b["status"] == "已读完"]
            self.assertEqual(finished_order, ["444", "111"])
            sw.verify_provenance(ds, src, overrides)

            # 给 444 更早的日期后，111 应排到前面
            ds2 = sw.build_dataset(src, src_root, {"111": "2020-02-03", "444": "2019-12-31"})
            by_id2 = {b["id"]: b for b in ds2["books"]}
            self.assertEqual(by_id2["444"]["finishDate"], "2019-12-31")
            self.assertEqual([b["id"] for b in ds2["books"] if b["status"] == "已读完"], ["111", "444"])

            # 绕过校正表直接改 finishDate → 血缘校验必须拦截
            ds3 = sw.build_dataset(src, src_root, overrides)
            next(b for b in ds3["books"] if b["id"] == "444")["finishDate"] = "2019-12-31"
            with self.assertRaises(sw.PrivacyLeakError):
                sw.verify_provenance(ds3, src, overrides)
            # 在读的书不允许带 finishDate
            ds4 = sw.build_dataset(src, src_root, overrides)
            next(b for b in ds4["books"] if b["id"] == "222")["finishDate"] = "2020-01-01"
            with self.assertRaises(sw.PrivacyLeakError):
                sw.verify_provenance(ds4, src, overrides)
            # 校正表里的日期本身也不能凭空出现在没有校正的构建结果里
            ds5 = sw.build_dataset(src, src_root, {})
            next(b for b in ds5["books"] if b["id"] == "111")["finishDate"] = "2020-02-03"
            with self.assertRaises(sw.PrivacyLeakError):
                sw.verify_provenance(ds5, src, {})

    def test_load_finish_overrides(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "finish_date_overrides.json"
            self.assertEqual(sw.load_finish_overrides(p), {})  # 文件不存在 → 空表
            write_json(p, {"overrides": {"111": {"title": "某书", "finishDate": "2020-01-02"}}})
            self.assertEqual(sw.load_finish_overrides(p), {"111": "2020-01-02"})
            for bad in ("2020/01/02", "2020-1-2", "2020-02-30", "", None):
                write_json(p, {"overrides": {"111": {"finishDate": bad}}})
                with self.assertRaises(SystemExit):
                    sw.load_finish_overrides(p)
            write_json(p, {"overrides": []})
            with self.assertRaises(SystemExit):
                sw.load_finish_overrides(p)
            # 仓库里的校正表本身必须是合法格式
            repo_file = Path(__file__).resolve().parent / sw.FINISH_OVERRIDES_FILENAME
            self.assertIsInstance(sw.load_finish_overrides(repo_file), dict)

    def test_leak_gate_blocks_smuggled_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            src_root = make_fixture(Path(tmp) / "weread_backup")
            data_dir = sw.validate_source(src_root)
            src = sw.load_source(data_dir)
            secret_ids = sw.collect_secret_ids(src)
            canaries = sw.build_canaries(src, secret_ids)

            # 1) 想法原文混进 intro（血缘校验拦截：不等于 info.intro）
            ds = sw.build_dataset(src, src_root)
            ds["books"][0]["intro"] = "前言：" + "这是我绝对私密的读后感XYZ123"
            with self.assertRaises(sw.PrivacyLeakError):
                sw.verify_provenance(ds, src)

            # 2) 私密签名或 userVid 混进 README（子串扫描拦截）
            ds2 = sw.build_dataset(src, src_root)
            with self.assertRaises(sw.PrivacyLeakError):
                sw.assert_no_leaks(ds2, "某段文字 私密个人签名VDesc 结尾", canaries)
            with self.assertRaises(sw.PrivacyLeakError):
                sw.assert_no_leaks(ds2, "用户 381228955 的书架", canaries)

            # 2b) 划线原文被直接写进 title 字段（血缘校验拦截）
            ds2b = sw.build_dataset(src, src_root)
            ds2b["books"][0]["title"] = "这段私密划线原文ABCDEFGHIJKLMN"
            with self.assertRaises(sw.PrivacyLeakError):
                sw.verify_provenance(ds2b, src)

            # 3) userVid 混进任意字符串
            ds3 = sw.build_dataset(src, src_root)
            ds3["books"][0]["title"] = "书 381228955"
            with self.assertRaises(sw.PrivacyLeakError):
                sw.assert_no_leaks(ds3, sw.render_readme(ds3), canaries)

            # 4) 白名单外字段（如 myRating）
            ds4 = sw.build_dataset(src, src_root)
            ds4["books"][0]["myRating"] = "good"
            with self.assertRaises(sw.PrivacyLeakError):
                sw.assert_no_leaks(ds4, sw.render_readme(ds4), canaries)

    def test_daily_quotes_public_only_and_provenance(self):
        with tempfile.TemporaryDirectory() as tmp:
            src_root = make_fixture(Path(tmp) / "weread_backup")
            ds, readme, canaries, src = self.build(src_root)
            quotes = ds["dailyQuotes"]

            # 只有三条公开想法合格，每条拆成 划线 + 想法，共 6 条
            self.assertEqual(len(quotes), 6)
            self.assertEqual({q["kind"] for q in quotes}, {"划线", "想法"})
            self.assertEqual({q["id"] for q in quotes}, {"q001", "q002", "q003", "q004", "q005", "q006"})
            for q in quotes:
                self.assertEqual(set(q.keys()), sw.ALLOWED_DAILY_QUOTE_KEYS)
                self.assertIn(q["bookId"], ("111", "222"))
                self.assertEqual(q["chapter"], "第三章 公开目录章节名")
                self.assertEqual(q["bookUrl"], f"https://weread.qq.com/book-detail?type=1&v={q['bookId']}")
                expected_title = "公开已读书" if q["bookId"] == "111" else "公开在读中"
                self.assertEqual(q["bookTitle"], expected_title)

            texts = {q["text"] for q in quotes}
            self.assertEqual(texts, {
                "公开想法附带的划线原文111", "我公开发表的想法正文AAA",
                "缺省零值的公开划线222", "缺省零值的公开想法BBB",
                "第二本书公开划线333", "第二本书公开想法CCC",
            })
            # 想法条目附带同一公开想法的 abstract 作为原文引用；划线条目 passage 为 None
            for q in quotes:
                if q["kind"] == "想法":
                    self.assertTrue(q["passage"])
                else:
                    self.assertIsNone(q["passage"])

            # 相邻条目 kind 严格交替，且相邻两天不来自同一条想法
            self.assertTrue(all(quotes[i]["kind"] != quotes[i + 1]["kind"] for i in range(len(quotes) - 1)))
            for i in range(len(quotes) - 1):
                a_parts = {p for p in (quotes[i]["text"], quotes[i]["passage"]) if p}
                b_parts = {p for p in (quotes[i + 1]["text"], quotes[i + 1]["passage"]) if p}
                self.assertFalse(a_parts & b_parts, f"相邻两条不应来自同一条想法：{i}, {i+1}")

            # 私密纯划线 markText 绝不进入每日一句
            all_q_text = json.dumps(quotes, ensure_ascii=False)
            self.assertNotIn("这段私密划线原文ABCDEFGHIJKLMN", all_q_text)

            # 血缘拦截：篡改 text / 夹带一条 / 漏掉一条 / 调换顺序 全部拒绝
            for mutator in (
                lambda d: d["dailyQuotes"][0].update({"text": "私密想法正文FFF"}),
                lambda d: d["dailyQuotes"].append(copy.deepcopy(d["dailyQuotes"][0])),
                lambda d: d["dailyQuotes"].pop(),
                lambda d: d["dailyQuotes"].reverse(),
            ):
                bad = copy.deepcopy(ds)
                mutator(bad)
                with self.assertRaises(sw.PrivacyLeakError):
                    sw.verify_provenance(bad, src)

            # 白名单拦截：多出 reviewId 或 content 字段
            bad_key = copy.deepcopy(ds)
            bad_key["dailyQuotes"][0]["reviewId"] = "PUB_REVIEW_ID_0001"
            with self.assertRaises(sw.PrivacyLeakError):
                sw.assert_no_leaks(bad_key, readme, canaries)
            bad_url = copy.deepcopy(ds)
            bad_url["dailyQuotes"][0]["bookUrl"] = "https://evil.example.com/x"
            with self.assertRaises(sw.PrivacyLeakError):
                sw.assert_no_leaks(bad_url, readme, canaries)

            # 没有任何公开想法时返回空数组，前端隐藏卡片即可，不报错
            empty_src = copy.deepcopy(src)
            for bid in list(empty_src["books_json"]):
                empty_src["books_json"][bid]["myReviews"] = {"reviews": [], "totalCount": 0}
            self.assertEqual(sw.build_public_daily_quotes(empty_src), [])

    def test_group_name_keywords(self):
        self.assertEqual(sw.group_status_from_name("藏书"), "闲置")
        self.assertEqual(sw.group_status_from_name("闲置的书"), "闲置")
        self.assertEqual(sw.group_status_from_name("未读完"), "闲置")  # 不被「读完」误判
        self.assertEqual(sw.group_status_from_name("想读清单"), "闲置")
        self.assertEqual(sw.group_status_from_name("已看完"), "已读完")
        self.assertEqual(sw.group_status_from_name("读完的书"), "已读完")
        self.assertEqual(sw.group_status_from_name("正在读的书"), "在读")
        self.assertIsNone(sw.group_status_from_name("私人书单分组名AAA"))

    def test_rejects_non_weread_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            yuedujilu = Path(tmp) / "yuedujilu_backup"
            write_json(yuedujilu / "data" / "books.json", [{"id": "bk_001", "name": "旧书"}])
            write_json(yuedujilu / "data" / "reviews.json", [])
            with self.assertRaises(SystemExit):
                sw.validate_source(yuedujilu)

    def test_real_source_if_available(self):
        real = sw.default_source_dir()
        if not (real / "data" / "shelf.json").is_file():
            self.skipTest("本机没有 weread_backup")
        with tempfile.TemporaryDirectory() as tmp:
            fake_repo = Path(tmp) / "Reading"
            ds = sw.run(real, fake_repo, offline=True)
            raw = (fake_repo / "web" / "public" / "data" / "books.json").read_text(encoding="utf-8")
            self.assertNotIn("数据结构与算法：Java版", raw)
            self.assertNotIn("ZenithChunyang", raw)
            self.assertNotIn("review", raw.lower().replace("read", ""))
            self.assertGreaterEqual(len(ds["books"]), 5)
            self.assertLess(len(ds["books"]), 30)
            self.assertTrue(all(b["status"] in ("已读完", "在读") for b in ds["books"]))
            self.assertEqual(ds["stats"]["idle"], 0)
            self.assertIsInstance(ds["dailyQuotes"], list)
            self.assertGreater(len(ds["dailyQuotes"]), 0)
            self.assertTrue(all(set(q.keys()) == sw.ALLOWED_DAILY_QUOTE_KEYS for q in ds["dailyQuotes"]))
            self.assertTrue(all(q["kind"] in ("划线", "想法") for q in ds["dailyQuotes"]))


def readme_or(ds):
    return sw.render_readme(ds)


if __name__ == "__main__":
    unittest.main(verbosity=2)
