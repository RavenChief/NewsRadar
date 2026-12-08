#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成各类型新闻条目清单 `CATEGORY_LIST.md`。

从 studio/content.json（后台真源）导出，供人工查阅与交付。

用法: python3 studio/export_category_list.py
"""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONTENT = ROOT / "studio" / "content.json"
OUT = ROOT / "CATEGORY_LIST.md"


def main() -> int:
    data = json.loads(CONTENT.read_text(encoding="utf-8"))
    news = data["news"]
    sources = data.get("sources", [])
    hot = data.get("hot20", [])

    groups: dict[str, list[dict]] = {}
    for n in news:
        groups.setdefault(n.get("category") or "未分类", []).append(n)
    ordered = sorted(groups.items(), key=lambda kv: -len(kv[1]))

    regions = Counter(n.get("region", "") for n in news if n.get("region"))
    no_sum = [n for n in news if not n.get("summary")]

    L: list[str] = []
    L.append("# NewsRadar · 各类型新闻条目清单")
    L.append("")
    L.append(f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}　"
             f"新闻总数：{len(news)}　类型数：{len(ordered)}　来源报纸：{len(sources)} 家")
    L.append("")
    L.append("> 数据源：`studio/content.json`（后台可编辑真源）· "
             "由 `studio/export_category_list.py` 生成")
    L.append("")

    # 概览表
    L.append("## 一、类型总览")
    L.append("")
    L.append("| 类型 | 条数 | 占比 | 涉及来源 | 涉及地区 |")
    L.append("|---|---:|---:|---:|---|")
    for name, items in ordered:
        srcs = {s for x in items for s in (x.get("sources") or [])}
        regs = sorted({x.get("region", "") for x in items if x.get("region")})
        pct = len(items) * 100 / len(news) if news else 0
        L.append(f"| **{name}** | {len(items)} | {pct:.1f}% | {len(srcs)} 家 | "
                 f"{'、'.join(regs) or '—'} |")
    L.append("")

    # 地区分布
    L.append("## 二、地区分布")
    L.append("")
    L.append("| 地区 | 条数 |")
    L.append("|---|---:|")
    for r, c in regions.most_common():
        L.append(f"| {r} | {c} |")
    L.append("")

    # 来源清单
    L.append("## 三、来源报纸清单")
    L.append("")
    L.append("| # | 报纸 / 信源 | 地区 | 供稿条数 |")
    L.append("|---:|---|---|---:|")
    for i, s in enumerate(sources, 1):
        L.append(f"| {i} | {s['name']} | {s.get('region') or '—'} | {s['count']} |")
    L.append("")

    # 今日最热
    if hot:
        L.append("## 四、今日最热 20 条")
        L.append("")
        for i, h in enumerate(hot, 1):
            srcs = "、".join(h.get("sources", [])) or "—"
            L.append(f"{i}. **{h.get('title', '')}**")
            L.append(f"   - 来源：{srcs}｜类型：{h.get('category') or '未分类'}｜"
                     f"地区：{h.get('region') or '—'}")
            L.append(f"   - 摘要：{h.get('summary') or '（无摘要）'}")
        L.append("")

    # 分类明细
    L.append("## 五、各类型条目明细")
    L.append("")
    for name, items in ordered:
        srcs = sorted({s for x in items for s in (x.get("sources") or [])})
        L.append(f"### {name}（{len(items)} 条）")
        L.append("")
        L.append(f"**涉及来源（{len(srcs)} 家）**：{'、'.join(srcs) or '—'}")
        L.append("")
        for i, x in enumerate(items, 1):
            srcs_x = "、".join(x.get("sources", [])) or "—"
            L.append(f"{i}. **{x.get('title', '')}**")
            L.append(f"   - 来源：{srcs_x}｜地区：{x.get('region') or '—'}")
            L.append(f"   - 摘要：{x.get('summary') or '（缺中文摘要）'}")
            if x.get("url"):
                L.append(f"   - 链接：{x['url']}")
        L.append("")

    if no_sum:
        L.append("## 六、待补摘要清单")
        L.append("")
        L.append(f"共 {len(no_sum)} 条缺中文摘要（可回到后台补齐或重跑 enrich.py）：")
        L.append("")
        for x in no_sum:
            L.append(f"- [{x.get('category') or '未分类'}] {x.get('title', '')} "
                     f"— {(x.get('sources') or ['—'])[0]}")
        L.append("")

    OUT.write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"WROTE {OUT} ({OUT.stat().st_size} bytes)")
    print(f"类型 {len(ordered)} 类 / 新闻 {len(news)} 条 / 来源 {len(sources)} 家 / "
          f"缺摘要 {len(no_sum)} 条")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
