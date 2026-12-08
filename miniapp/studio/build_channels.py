#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""频道构建器：从 corpus.json 生成频道数据层 `data/channels.js`。

产出三块：

1. 分类清单（category）——首页分组展示用
   每类给出：条数、代表条目、涉及来源。

2. 科技频道（tech）
   - 5 个最热词条：按关键词在科技类条目中的出现频次排序，取覆盖度最高的 5 个
   - 各报纸头条：科技类来源（group 含「科技」）每家取 1 条代表

3. 地缘政治频道（geo）
   - 以中国大陆 / 台湾地区 / 日本 / 其他华语 + 地缘政治与战争分类的条目为主
   - 每家来源的头条 + 战争/冲突关键词标注

输入: studio/content.json（后台可编辑真源，与 news.js 同源）
输出: data/channels.js（小程序直接 require）
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
CONTENT = ROOT / "studio" / "content.json"
OUT = ROOT / "data" / "channels.js"

sys.path.insert(0, str(Path(__file__).resolve().parent))
from edition import edition_date, edition_news, edition_sources  # noqa: E402

# 地缘政治信号词：命中即加权，用于战争/冲突议题识别
GEO_WARS = [
    "战争", "军事", "导弹", "空袭", "停火", "和谈", "冲突", "军队", "部队", "士兵",
    "以色列", "加沙", "乌克兰", "俄罗斯", "北约", "台海", "解放军", "演习", "无人机",
    "制裁", "军演", "防线", "占领", "伤亡", "袭击", "爆炸", "政变", "选举", "议会",
    "外交部", "峰会", "访问", "边境", "军费", "核试验", "斩首", "撤军", "难民",
]
GEO_REGIONS = {"中国大陆", "台湾地区", "其他华语"}

# 科技信号词
TECH_SIGNALS = [
    "AI", "人工智能", "芯片", "半导体", "算法", "模型", "云计算", "数据中心", "量子",
    "机器人", "自动驾驶", "新能源", "电动车", "电池", "软件", "操作系统", "开源",
    "网络安全", "漏洞", "黑客", "编程", "代码", "苹果", "英伟达", "谷歌", "微软",
    "特斯拉", "苹果", "比亚迪", "光刻", "卫星", "航天", "火箭", "浏览器", "数据库",
]


def load() -> dict[str, Any]:
    return json.loads(CONTENT.read_text(encoding="utf-8"))


def is_tech(it: dict[str, Any]) -> bool:
    if "科技" in (it.get("group") or ""):
        return True
    if it.get("category") == "科技":
        return True
    blob = " ".join([it.get("title") or "", it.get("titleEn") or "",
                     " ".join(it.get("keywords") or [])])
    return sum(1 for w in TECH_SIGNALS if w in blob) >= 2


def is_geo(it: dict[str, Any]) -> bool:
    if it.get("category") == "地缘政治与战争":
        return True
    if it.get("region") in GEO_REGIONS:
        return True
    blob = " ".join([it.get("title") or "", it.get("titleEn") or "",
                     " ".join(it.get("keywords") or [])])
    return sum(1 for w in GEO_WARS if w in blob) >= 2


def head_item(items: list[dict[str, Any]], src: str) -> dict[str, Any] | None:
    """某来源的头条：优先有中文摘要的，否则取第一条。"""
    same = [x for x in items if src in (x.get("sources") or [])]
    if not same:
        return None
    withsum = [x for x in same if x.get("summary")]
    return (withsum or same)[0]


def brief(it: dict[str, Any]) -> dict[str, Any]:
    """频道里用的精简条目。"""
    return {
        "id": it["id"],
        "title": it.get("title", ""),
        "titleEn": it.get("titleEn", ""),
        "summary": it.get("summary", ""),
        "source": (it.get("sources") or [""])[0],
        "sourceList": it.get("sources", []),
        "region": it.get("region", ""),
        "time": it.get("time", ""),
        "url": it.get("url", ""),
        "category": it.get("category", ""),
        "keywords": it.get("keywords", []),
    }


def main() -> int:
    data = load()
    date = edition_date(data)
    # 只处理当期新闻：频道页与首页必须同一口径，否则科技/地缘频道会混进旧闻
    news: list[dict[str, Any]] = edition_news(data)
    ready = [x for x in news if x.get("summary")]

    # ---------- 1. 分类清单 ----------
    cats: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for it in ready:
        cats[it.get("category") or "其他"].append(it)

    category_list = []
    for name, group in sorted(cats.items(), key=lambda kv: -len(kv[1])):
        srcs = sorted({s for x in group for s in (x.get("sources") or [])})
        category_list.append({
            "name": name,
            "count": len(group),
            "sources": srcs,
            "sourceCount": len(srcs),
            "top": [brief(x) for x in group[:8]],
        })

    # ---------- 2. 科技频道 ----------
    tech_items = [x for x in ready if is_tech(x)]
    kw_counter: Counter[str] = Counter()
    kw_sources: dict[str, set[str]] = defaultdict(set)
    for it in tech_items:
        for k in (it.get("keywords") or []):
            k = k.strip()
            if len(k) < 2:
                continue
            kw_counter[k] += 1
            for s in (it.get("sources") or []):
                kw_sources[k].add(s)

    hot_keywords = []
    for k, n in kw_counter.most_common(40):
        if n < 2 and len(hot_keywords) >= 5:
            continue
        hot_keywords.append({
            "word": k,
            "count": n,
            "sources": len(kw_sources[k]),
            "sourceNames": sorted(kw_sources[k])[:4],
        })
        if len(hot_keywords) >= 5:
            break

    tech_sources = sorted({s for x in tech_items for s in (x.get("sources") or [])})
    tech_heads = []
    for src in tech_sources:
        h = head_item(tech_items, src)
        if h:
            tech_heads.append(brief(h))

    # ---------- 3. 地缘政治频道 ----------
    geo_items = [x for x in ready if is_geo(x)]

    def war_score(x: dict[str, Any]) -> int:
        blob = " ".join([x.get("title") or "", x.get("titleEn") or "",
                         " ".join(x.get("keywords") or [])])
        return sum(1 for w in GEO_WARS if w in blob)

    # 时间倒序 → 战争分数降序（稳定排序）
    geo_items.sort(key=lambda x: x.get("time") or "", reverse=True)
    geo_items.sort(key=lambda x: war_score(x), reverse=True)

    geo_sources = sorted({s for x in geo_items for s in (x.get("sources") or [])})
    geo_heads = []
    for src in geo_sources:
        h = head_item(geo_items, src)
        if h:
            b = brief(h)
            b["warScore"] = war_score(h)
            geo_heads.append(b)

    # 中国/亚洲视角单列
    asia_items = [x for x in geo_items
                  if x.get("region") in GEO_REGIONS | {"日本"}]
    asia_sources = sorted({s for x in asia_items for s in (x.get("sources") or [])})
    asia_heads = []
    for src in asia_sources:
        h = head_item(asia_items, src)
        if h:
            asia_heads.append(brief(h))

    # ---------- 4. 全部来源头条（「各报纸头条」页） ----------
    # 不能只用科技 + 地缘：财经等其他分类的来源会漏掉，
    # 导致概览说 10 家、报纸页只有 9 家。
    all_sources = sorted({s for x in ready for s in (x.get("sources") or [])})
    paper_heads = []
    for src in all_sources:
        h = head_item(ready, src)
        if h:
            paper_heads.append(brief(h))

    payload = {
        "date": date,
        "categories": category_list,
        "papers": {
            "total": len(paper_heads),
            "sourceCount": len(all_sources),
            "heads": paper_heads,
            "sources": all_sources,
        },
        "tech": {
            "total": len(tech_items),
            "sourceCount": len(tech_sources),
            "keywords": hot_keywords,
            "heads": tech_heads,
            "sources": tech_sources,
        },
        "geo": {
            "total": len(geo_items),
            "sourceCount": len(geo_sources),
            "heads": geo_heads,
            "sources": geo_sources,
            "asia": {
                "total": len(asia_items),
                "sourceCount": len(asia_sources),
                "heads": asia_heads,
                "sources": asia_sources,
            },
        },
        "stats": {
            "date": date,
            "total": len(ready),
            "sources": len(edition_sources(data)),
            "regions": dict(Counter(x.get("region", "") for x in ready if x.get("region"))),
        },
    }

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(
        "// 自动生成，请勿手改。改内容请编辑 studio/content.json 后运行 apply_content.py\n"
        "module.exports = " + json.dumps(payload, ensure_ascii=False, indent=1) + ";\n",
        encoding="utf-8")

    print(f"频道数据 → {OUT}")
    print(f"  分类 {len(category_list)} 类：" +
          " / ".join(f"{c['name']}({c['count']})" for c in category_list))
    print(f"  各报纸头条 {len(paper_heads)} 家 / 共 {len(all_sources)} 家来源")
    print(f"  科技频道 {len(tech_items)} 条 / {len(tech_sources)} 家；热词：" +
          "、".join(k["word"] for k in hot_keywords))
    print(f"  地缘频道 {len(geo_items)} 条 / {len(geo_sources)} 家；"
          f"亚洲视角 {len(asia_items)} 条 / {len(asia_sources)} 家")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
