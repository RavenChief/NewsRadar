#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""初始化后台内容真源 studio/content.json。

数据来源（全部来自 NewsRadar 真实产物，零手工编造）：
- studio/corpus.json        合并后的统一语料（424 条 / 60 家信源）
                            由 build_corpus.py 合并 → enrich.py 补齐中文摘要与分类
- temp_20261203_01/        20→5→1 选题工作流的真实产出
                            candidates.json / history.json / draft.json / state.json

生成后由后台界面编辑，apply_content.py 再据此生成小程序数据层。

用法:
    python3 studio/init_content.py                # 全量初始化
    python3 studio/init_content.py --hot 20       # 同时预选今日最热 20 条
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

SRC = Path("/Users/ericzhang/Raven_projects/temp_20261203_01")
STUDIO = Path(__file__).resolve().parent
APP = STUDIO.parent
CORPUS = STUDIO / "corpus.json"
OUT = STUDIO / "content.json"

JS_RE = re.compile(r"module\.exports = (\{.*\});", re.S)


def load(path: Path) -> Any:
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def hot_score(x: dict[str, Any]) -> float:
    """热度打分：多源报道 > 地缘政治/战争 > 科技 > 亚洲视角 > 时效。"""
    s = 0.0
    srcs = len(x.get("sources") or [])
    if srcs >= 2:
        s += 40 + (srcs - 2) * 12
    cat = x.get("category") or ""
    s += {"地缘政治与战争": 28, "科技": 18, "财经": 12}.get(cat, 0)
    s += {"中国大陆": 14, "台湾地区": 14, "其他华语": 10, "日本": 6}.get(x.get("region", ""), 0)
    t = x.get("_ts")
    if t:
        s += max(0.0, 12 - (t - 0) / 3600000) * 0  # 占位：时间在下方统一处理
    return s


def build(hot_n: int = 20) -> dict[str, Any]:
    corpus = load(CORPUS)
    items = corpus["items"]

    # 多源信息：按 URL 反查聚类
    clusters = load(SRC / "clusters-hybrid.json")
    url_to_cluster: dict[str, dict[str, Any]] = {}
    for c in clusters:
        for t in c.get("titles", []):
            u = t.get("url", "")
            if u:
                url_to_cluster[u] = c

    # 分类归并：模型输出的近义类名收敛到 8 个标准类
    CATEGORY_ALIAS = {
        "国际": "地缘政治与战争",
        "国际政治": "地缘政治与战争",
        "政治": "地缘政治与战争",
        "汽车": "科技",
        "金融": "财经",
        "社会": "社会与民生",
        "教育": "文化与生活",
        "天文": "科技",
        "未分类": "其他",
        "": "其他",
    }

    def norm_cat(c: str) -> str:
        return CATEGORY_ALIAS.get(c or "", c or "其他")

    # 已有小程序条目标题 → 保留 included 状态
    included_titles: set[str] = set()
    news_js = APP / "data" / "news.js"
    if news_js.exists():
        cur = json.loads(JS_RE.search(news_js.read_text(encoding="utf-8")).group(1))
        included_titles = {n["title"] for n in cur.get("items", [])}

    news: list[dict[str, Any]] = []
    for idx, it in enumerate(items):
        url = it.get("url", "")
        cluster = url_to_cluster.get(url)
        sources = cluster["sources"] if cluster else (
            [it["source"]] if it.get("source") else []
        )
        title = it.get("title_zh") or it.get("title") or ""
        news.append({
            "id": it["id"],
            "title": title,
            "titleEn": it.get("title", ""),
            "summary": it.get("summary_zh") or it.get("summary") or "",
            "sources": sources,
            "region": it.get("region", ""),
            "category": norm_cat(it.get("category", "")),
            "keywords": it.get("keywords", []),
            "heat": len(sources),
            "multi": len(sources) >= 2,
            "url": url,
            "time": it.get("time", ""),
            "included": title in included_titles,
            "order": idx,
        })

    # 来源清单
    counter: Counter[str] = Counter()
    region: dict[str, str] = {}
    for n in news:
        for s in n["sources"]:
            counter[s] += 1
        if n["sources"]:
            region.setdefault(n["sources"][0], n["region"])
    sources = [
        {"name": name, "count": n, "region": region.get(name, "")}
        for name, n in counter.most_common()
    ]

    # 今日最热：按热度排序取前 N
    import datetime as _dt
    now = _dt.datetime.now(_dt.timezone.utc).timestamp() * 1000
    def score(n: dict[str, Any]) -> float:
        s = hot_score(n)
        t = n.get("time")
        if t:
            try:
                ts = _dt.datetime.fromisoformat(t.replace("Z", "+00:00")).timestamp() * 1000
                s += max(0.0, 12 - (now - ts) / 3600000)
            except (ValueError, TypeError):
                pass
        return s

    hot = sorted(news, key=score, reverse=True)[:hot_n]
    hot20 = [{"id": n["id"], "title": n["title"], "summary": n["summary"],
              "sources": n["sources"], "region": n["region"],
              "category": n["category"], "time": n["time"],
              "url": n.get("url", ""), "order": i}
             for i, n in enumerate(hot)]

    # 20→5→1 工作流：沿用真实产出
    wf_js = (APP / "data" / "workflow.js").read_text(encoding="utf-8")
    wf = json.loads(JS_RE.search(wf_js).group(1))

    return {
        "meta": {
            "date": wf["date"],
            "title": "NewsRadar 内容底稿",
            "description": "全部新闻与来源的可编辑真源；勾选 included 决定进入小程序首页，"
                           "hot20 决定今日最热头条。",
            "corpusStats": corpus.get("stats", {}),
            "realClusters": len(clusters),
            "realMultiClusters": len([c for c in clusters
                                      if len(c.get("sources", [])) >= 2]),
        },
        "news": news,
        "sources": sources,
        "hot20": hot20,
        "workflow": wf,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--hot", type=int, default=20, help="预选今日最热条数")
    ap.add_argument("--include-top", type=int, default=0,
                    help="额外自动收录前 N 条（按热度），0=只保留原有收录")
    a = ap.parse_args()

    data = build(a.hot)
    if a.include_top > 0:
        # 按热度排序后收录前 N 条（已有 included 优先保留）
        import datetime as _dt
        now = _dt.datetime.now(_dt.timezone.utc).timestamp() * 1000

        def score(n: dict[str, Any]) -> float:
            s = hot_score(n)
            t = n.get("time")
            if t:
                try:
                    ts = _dt.datetime.fromisoformat(t.replace("Z", "+00:00")).timestamp() * 1000
                    s += max(0.0, 12 - (now - ts) / 3600000)
                except (ValueError, TypeError):
                    pass
            return s

        already = [n for n in data["news"] if n["included"]]
        rest = sorted((n for n in data["news"] if not n["included"]),
                      key=score, reverse=True)
        picked = already + rest[:max(0, a.include_top - len(already))]
        keep = {n["id"] for n in picked}
        for n in data["news"]:
            n["included"] = n["id"] in keep
        # 重排 order：已收录的排前面
        idx = 0
        for n in sorted(data["news"], key=lambda x: (not x["included"], x["order"])):
            n["order"] = idx
            idx += 1

    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"WROTE {OUT} ({OUT.stat().st_size} bytes)")
    print(f"news={len(data['news'])} included={sum(1 for n in data['news'] if n['included'])} "
          f"sources={len(data['sources'])} hot20={len(data['hot20'])}")
    cats = Counter(n["category"] or "未分类" for n in data["news"])
    print(f"分类分布 {dict(cats)}")
    print("提示：news 是文章级明细；hot20 需按事件去重，"
          "请接着运行 python3 studio/dedupe_events.py 再做 apply_content.py。")


if __name__ == "__main__":
    main()
