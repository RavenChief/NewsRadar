#!/usr/bin/env python3
"""把 NewsRadar 真实运行产物导出为小程序数据层 data/workflow.js。

单一真源：只读取 temp_20261203_01 的真实采集/写作产物，不手工编造内容。
- 数据概览：daily-digest-zh.json + clusters-hybrid.json
- 20 条选题：writing-output/.../candidates.json
- 5 题来龙去脉：history.json（eligible 材料）
- 1 篇深度评论：draft.json
"""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import Path

SRC = Path("/Users/ericzhang/Raven_projects/temp_20261203_01")
RUN = SRC / "writing-output/2026-12-06/runs/20261206T010229Z-816bd9c2"
OUT = Path("/Users/ericzhang/WorkBuddy/Claw/newsreader-miniapp/data/workflow.js")


def load(path: Path):
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def cut(text: str, limit: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def fmt_date(raw: str) -> str:
    if not raw:
        return "时间未标注"
    try:
        dt = parsedate_to_datetime(raw)
        return f"{dt.year:04d}-{dt.month:02d}-{dt.day:02d}"
    except (TypeError, ValueError, OverflowError):
        return cut(str(raw), 16)


def build() -> dict:
    digest = load(SRC / "daily-digest-zh.json")
    clusters = load(SRC / "clusters-hybrid.json")
    candidates_doc = load(RUN / "candidates.json")
    history_doc = load(RUN / "history.json")
    drafts = load(RUN / "draft.json")
    state = load(RUN / "state.json")

    # ---- 概览 ----
    source_counter = Counter(item.get("source", "") for item in digest if item.get("source"))
    multi = [c for c in clusters if len(c.get("sources", [])) >= 2]
    region_counter = Counter()
    for item in digest:
        if item.get("region"):
            region_counter[item["region"]] += 1
    multi_reports = [
        {
            "title": c["titles"][0].get("title_zh") or c["titles"][0].get("title", ""),
            "sources": c["sources"],
            "sourceCount": len(c["sources"]),
            "url": c["titles"][0].get("url", ""),
        }
        for c in multi
    ]

    # ---- 20 条候选 ----
    shortlist_ids = set(state["shortlist_topic_ids"])
    final_id = state["final_selection"]["topic_id"]
    candidates = []
    for c in candidates_doc["candidates"]:
        candidates.append(
            {
                "no": c["candidate_index"],
                "topicId": c["topic_id"],
                "title": c.get("title_zh") or c.get("title", ""),
                "summary": cut(c.get("summary_zh", ""), 120),
                "sources": c.get("sources", []),
                "sourceCount": c.get("source_count", 0),
                "score": c.get("editorial_score", 0),
                "reason": cut(c.get("selection_reason", ""), 90),
                "shortlisted": c["topic_id"] in shortlist_ids,
                "final": c["topic_id"] == final_id,
            }
        )

    # ---- 5 题来龙去脉 ----
    by_id = {c["topicId"]: c for c in candidates}
    shortlist = []
    for idx, topic in enumerate(history_doc["topics"], 1):
        tid = topic["topic_id"]
        cand = by_id.get(tid, {})
        timeline = []
        for r in topic.get("results", []):
            if not r.get("eligible"):
                continue
            timeline.append(
                {
                    "date": fmt_date(r.get("published", "")),
                    "source": r.get("source", ""),
                    "title": cut(r.get("title", ""), 80),
                    "excerpt": cut(r.get("body_excerpt") or r.get("body", ""), 160),
                    "category": r.get("category", "context"),
                    "url": r.get("url", ""),
                }
            )
        timeline.sort(key=lambda x: x["date"])
        shortlist.append(
            {
                "no": idx,
                "candidateNo": cand.get("no", 0),
                "topicId": tid,
                "title": cand.get("title", topic.get("title", "")),
                "summary": cand.get("summary", ""),
                "sources": cand.get("sources", []),
                "sourceCount": cand.get("sourceCount", 0),
                "eligibleCount": topic.get("eligible_count", 0),
                "timeline": timeline,
                "coverage": history_doc.get("coverage_limit", ""),
                "final": tid == final_id,
            }
        )

    # ---- 1 篇深度评论 ----
    draft = drafts[0]
    paras = [p.strip() for p in draft["script"].split("\n") if p.strip()]
    commentary = {
        "topicId": draft["topic_id"],
        "title": draft.get("title", ""),
        "sources": draft.get("sources", []),
        "wordCount": draft.get("word_count", len(draft["script"])),
        "paragraphs": paras,
        "image": draft.get("image"),
        "date": state["date"],
    }

    return {
        "date": state["date"],
        "runId": state["run_id"],
        "overview": {
            "totalItems": len(digest),
            "totalClusters": len(clusters),
            "totalSources": len(source_counter),
            "multiSourceCount": len(multi),
            "topSources": [
                {"name": name, "count": n} for name, n in source_counter.most_common(12)
            ],
            "regions": [
                {"name": name, "count": n} for name, n in region_counter.most_common(6)
            ],
            "multiReports": multi_reports,
        },
        "candidates": candidates,
        "shortlist": shortlist,
        "commentary": commentary,
        "workflow": {
            "candidateCount": candidates_doc["count"],
            "shortlistCount": len(shortlist),
            "finalCount": 1,
            "historyScope": history_doc.get("time_scope", "unbounded"),
            "historyCoverage": history_doc.get("coverage_limit", ""),
        },
    }


def main() -> None:
    data = build()
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(
        "// 由 preview/build_workflow_data.py 从 NewsRadar 真实运行产物导出，请勿手工编辑\n"
        "module.exports = " + payload + ";\n",
        encoding="utf-8",
    )
    print(f"WROTE {OUT} ({OUT.stat().st_size} bytes)")
    print(
        f"overview: {data['overview']['totalItems']} 条 / {data['overview']['totalSources']} 来源 / "
        f"{data['overview']['multiSourceCount']} 多源"
    )
    print(
        f"workflow: {len(data['candidates'])} 选题 → {len(data['shortlist'])} 短名单 → "
        f"1 评论（{data['commentary']['wordCount']} 字）"
    )


if __name__ == "__main__":
    main()
