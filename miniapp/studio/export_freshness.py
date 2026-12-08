#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成时效性报告 `FRESHNESS.md`。

从 studio/freshness.json 汇总，输出可交付的 Markdown 报告。

用法: python3 studio/export_freshness.py
"""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FR = ROOT / "studio" / "freshness.json"
OUT = ROOT / "FRESHNESS.md"


def main() -> int:
    data = json.loads(FR.read_text(encoding="utf-8"))
    rows = data["rows"]
    counts = data["counts"]

    by_src: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_src[r["source"]].append(r)

    L: list[str] = []
    L.append("# NewsRadar · 新闻时效性检查报告")
    L.append("")
    L.append(f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}　"
             f"检查条目：{len(rows)} 条")
    L.append("")
    L.append("> 判定阈值：≤3 天 = 新鲜；≤14 天 = 稍旧；>14 天 = 过期；无发布时间 = 未知")
    L.append("")

    # 总览
    L.append("## 一、总体时效分布")
    L.append("")
    L.append("| 时效等级 | 条数 | 占比 |")
    L.append("|---|---:|---:|")
    for k in ("新鲜", "稍旧", "过期", "未知"):
        n = counts.get(k, 0)
        L.append(f"| {k} | {n} | {n * 100 / len(rows):.1f}% |")
    L.append("")

    # 问题来源
    problem = {s: r for s, r in by_src.items()
                if any(x["level"] in ("过期", "未知") for x in r)}
    if problem:
        L.append("## 二、存在时效问题的来源")
        L.append("")
        L.append("| 来源 | 新鲜 | 稍旧 | 过期 | 未知 | 问题条目示例 |")
        L.append("|---|---:|---:|---:|---:|---|")
        for src, items in sorted(problem.items(), key=lambda kv: -len(kv[1])):
            c = defaultdict(int)
            for x in items:
                c[x["level"]] += 1
            sample = next((x for x in items if x["level"] in ("过期", "未知")), None)
            ex = f"{sample['title'][:28]}" if sample else ""
            L.append(f"| {src} | {c['新鲜']} | {c['稍旧']} | {c['过期']} | {c['未知']} | {ex} |")
        L.append("")

    # 过期明细
    stale = [r for r in rows if r["level"] == "过期"]
    if stale:
        L.append("## 三、过期条目明细（>14 天）")
        L.append("")
        L.append("| 天数 | 来源 | 标题 | 发布日期 |")
        L.append("|---:|---|---|---|")
        for r in sorted(stale, key=lambda x: -x["ageDays"]):
            L.append(f"| {r['ageDays']:.0f} | {r['source']} | {r['title'][:38]} | "
                     f"{r['time'][:10]} |")
        L.append("")

    # 缺时间明细
    unknown = [r for r in rows if r["level"] == "未知"]
    if unknown:
        L.append("## 四、缺发布时间明细")
        L.append("")
        L.append("这些条目的 URL 不含日期，且来源站点在当前网络环境不可达，"
                 "无法自动回填。已在上游 `list_run.py` 补上 `time_from_url()`，"
                 "下次抓取即可带上时间。")
        L.append("")
        L.append("| 来源 | 条数 | 标题示例 |")
        L.append("|---|---:|---|")
        by_src2: dict[str, list[dict]] = defaultdict(list)
        for r in unknown:
            by_src2[r["source"]].append(r)
        for src, items in sorted(by_src2.items(), key=lambda kv: -len(kv[1])):
            L.append(f"| {src} | {len(items)} | {items[0]['title'][:36]} |")
        L.append("")

    # 建议
    L.append("## 五、处理建议")
    L.append("")
    L.append("1. **过期条目**：多为抓取时混入的历史存档（如 CNN 的 2023 年旧稿、"
             "人民网 17 天前的旧闻），建议在后台「新闻收录」面板按「仅看过期」筛选后取消勾选。")
    L.append("2. **缺时间条目**：上游 `list_run.py` 已修复（新增 `time_from_url()`），"
             "下次抓取自动带时间；当前这批可从 RSS 归档或网页元数据补齐。")
    L.append("3. **小程序展示**：条目现在会显示「今天 / N 天前」，超过 14 天的条目"
             "在详情页标注「过期」，避免误导读者。")
    L.append("")

    OUT.write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"WROTE {OUT} ({OUT.stat().st_size} bytes)")
    print(f"新鲜 {counts.get('新鲜',0)} / 稍旧 {counts.get('稍旧',0)} / "
          f"过期 {counts.get('过期',0)} / 未知 {counts.get('未知',0)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
