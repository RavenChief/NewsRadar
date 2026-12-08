#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""切换期次：把 content.json 的展示范围锁定到某一天。

用法
----
    python3 studio/set_edition.py --date 2026-12-07            # 切到该日期
    python3 studio/set_edition.py --date 2026-12-07 --dry-run   # 只看结果不写盘
    python3 studio/set_edition.py --list                        # 列出各日期可选条数

做三件事（全部写进 content.json，写前自动备份，可回滚）：

1. `meta.date` / `meta.editionDate` 设为该日期；
2. `news[*].included` 重算 —— 当天条目全部收录，其他日期全部取消；
   旧期的 included 是给旧期挑的，直接沿用会让首页只剩个位数条目；
3. `hot20` 重算 —— 当天条目按「多源优先 → 分类权重 → 时间新」排序取前 20。

为什么必须重算 included/hot20：这两个字段是**编辑针对某一期**做的选择，
换期后语义失效。不重算就会出现「12-07 的期次里塞着 12-06 的头条」。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from edition import EditionError, edition_summary, in_edition, item_date  # noqa: E402

STUDIO = Path(__file__).resolve().parent
CONTENT = STUDIO / "content.json"

CAT_WEIGHT = {"地缘政治与战争": 28, "科技": 18, "财经": 12, "社会与民生": 8}
REGION_WEIGHT = {"中国大陆": 14, "台湾地区": 14, "其他华语": 10, "日本": 6}


def heat(item: dict[str, Any]) -> int:
    """热度：多源 > 分类 > 地域 > 有摘要。仅用于排序，不写进数据。"""
    score = 0
    n = len(item.get("sources") or [])
    if n >= 2:
        score += 40 + (n - 2) * 12
    score += CAT_WEIGHT.get(item.get("category") or "", 0)
    score += REGION_WEIGHT.get(item.get("region") or "", 0)
    if item.get("summary"):
        score += 4
    return score


def list_dates(news: list[dict[str, Any]]) -> list[tuple[str, int]]:
    c = Counter(item_date(n) or "(缺时间)" for n in news)
    return sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))


def rederive(content: dict[str, Any], date: str) -> dict[str, Any]:
    """按日期重算 included / order / hot20，返回改动统计。"""
    news = content["news"]
    picked = [n for n in news if in_edition(n, date)]
    if not picked:
        raise EditionError(f"{date} 没有任何新闻，无法作为期次")

    ranked = sorted(picked, key=lambda n: (-heat(n), n.get("time") or "", n.get("id") or ""))
    order_of = {n["id"]: i for i, n in enumerate(ranked)}

    for n in news:
        hit = in_edition(n, date)
        n["included"] = hit
        n["order"] = order_of.get(n.get("id"), 9999) if hit else 9999

    # hot20：当期前 20（不足 20 就全取）
    content["hot20"] = [
        {
            "id": n["id"],
            "title": n.get("title", ""),
            "summary": n.get("summary", ""),
            "titleEn": n.get("titleEn", ""),
            "sources": n.get("sources", []),
            "region": n.get("region", ""),
            "category": n.get("category", ""),
            "time": n.get("time", ""),
            "url": n.get("url", ""),
            "links": n.get("links", []),
            "memberIds": n.get("memberIds", []),
            "order": i,
            "image": n.get("image", ""),
        }
        for i, n in enumerate(ranked[:20])
    ]
    content["meta"]["date"] = date
    content["meta"]["editionDate"] = date
    return {
        "date": date,
        "picked": len(picked),
        "hot": len(content["hot20"]),
        "sources": len({s for n in picked for s in (n.get("sources") or [])}),
        "multi": sum(1 for n in picked if len(n.get("sources") or []) >= 2),
        "excluded": len(news) - len(picked),
    }


def atomic_write(path: Path, text: str) -> None:
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="切换 NewsRadar 小程序期次")
    ap.add_argument("--date", help="期次日期 YYYY-MM-DD")
    ap.add_argument("--list", action="store_true", help="列出各日期可选条数")
    ap.add_argument("--dry-run", action="store_true", help="只打印，不写盘")
    args = ap.parse_args(argv)

    content = json.loads(CONTENT.read_text(encoding="utf-8"))

    if args.list or not args.date:
        print("可选期次（按条数降序）：")
        for d, n in list_dates(content["news"]):
            mark = " ← 当前" if d == (content.get("meta") or {}).get("editionDate") else ""
            print(f"  {d}  {n:>4} 条{mark}")
        return 0

    report = rederive(content, args.date)
    if args.dry_run:
        print("[dry-run] 不写盘：" + json.dumps(report, ensure_ascii=False))
        return 0

    backup = CONTENT.with_suffix(f".json.bak.edition")
    shutil.copy2(CONTENT, backup)
    atomic_write(CONTENT, json.dumps(content, ensure_ascii=False, indent=1) + "\n")

    s = edition_summary(content)
    print(f"EDITION SET → {s['date']}")
    print(f"  当期 {s['total']} 条 / 收录 {s['included']} / 来源 {s['sources']} 家"
          f" / 多源 {s['multiSource']} / 头20 {report['hot']}")
    print(f"  排除其他日期 {report['excluded']} 条；备份 {backup.name}")
    print("  分类：" + " / ".join(f"{c['name']}({c['count']})" for c in s["categories"]))
    print("  下一步：python3 studio/apply_content.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
