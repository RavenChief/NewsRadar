#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""NewsRadar 语料合并器。

把三个抓取产物合并成一份统一语料 `studio/corpus.json`：

    daily-digest-zh.json  152 条 · 有正文 / 有 title_zh / 摘要多为英文原文
    rss-digest.json        114 条 · 今日(12-07) RSS 抓取
    list-digest.json       191 条 · 今日(12-07) 列表页抓取

合并规则：
1. 按 URL 归一化去重（去掉追踪参数、锚点）。
2. 同一 URL 取「字段最全」的一条：正文 > title_zh > 摘要 > 标题。
3. 保留每条的多源报道关系（同一事件被多家报纸报道）。
4. 来源译名统一走 source-zh.json（60 条词表），缺失时回退原名。

输出结构（每条）：
    id / url / source / source_zh / group / region / channel
    title / title_zh / summary / summary_zh / body / body_status
    time / tr / needs_llm
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT.parent
OUT = ROOT / "studio" / "corpus.json"

CJK = re.compile(r"[\u4e00-\u9fff]")
KANA = re.compile(r"[\u3040-\u30ff]")
TRACKING = {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
            "fbclid", "gclid", "sref", "smid", "ref", "cmp", "CMP", "ito", "ocid"}

# 新闻正文里常见的 HTML 噪声，先剥掉再判语言
_TAG = re.compile(r"<[^>]+>")


def norm_url(u: str) -> str:
    """归一化 URL 用于去重：去协议差异、去追踪参数、去锚点、排序 query。"""
    if not u:
        return ""
    p = urlsplit(u.strip())
    q = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
         if k not in TRACKING]
    q.sort()
    path = p.path.rstrip("/") or "/"
    return urlunsplit(("https", p.netloc.lower(), path, urlencode(q), ""))


def has_zh(s: str) -> bool:
    """含中文且非日文假名 → 判定为已中文化。"""
    if not s:
        return False
    if KANA.search(s):
        return False
    return len(CJK.findall(s)) >= 4


def clean_text(s: str) -> str:
    """去掉 HTML 标签与多余空白。"""
    if not s:
        return ""
    s = _TAG.sub(" ", s)
    s = s.replace("&nbsp;", " ").replace("&amp;", "&").replace("&quot;", '"')
    s = s.replace("&#39;", "'").replace("&lt;", "<").replace("&gt;", ">")
    return re.sub(r"\s+", " ", s).strip()


def load(name: str) -> Any:
    p = SRC / name
    if not p.exists():
        return []
    with p.open(encoding="utf-8") as f:
        return json.load(f)


def load_source_zh() -> dict[str, str]:
    p = SRC / "source-zh.json"
    if not p.exists():
        return {}
    with p.open(encoding="utf-8") as f:
        return json.load(f)


def digest_items() -> list[dict[str, Any]]:
    """daily-digest-zh.json：扁平列表，正文齐全。"""
    out = []
    for d in load("daily-digest-zh.json"):
        if not isinstance(d, dict):
            continue
        out.append({
            "url": d.get("url", ""),
            "source": d.get("source", ""),
            "group": d.get("group", ""),
            "region": d.get("region", ""),
            "channel": d.get("channel", ""),
            "title": d.get("title", ""),
            "title_zh": d.get("title_zh", ""),
            "summary": clean_text(d.get("summary", "")),
            "body": d.get("body", "") or "",
            "body_status": d.get("body_status", ""),
            "time": d.get("time", ""),
            "tr": d.get("tr", ""),
            "origin": "digest",
        })
    return out


def grouped_items() -> list[dict[str, Any]]:
    """rss-digest.json / list-digest.json：按来源分组，items 内是原始条目。"""
    out = []
    for fname, ch in (("rss-digest.json", "RSS"), ("list-digest.json", "列表")):
        for g in load(fname):
            if not isinstance(g, dict):
                continue
            for it in g.get("items") or []:
                if not isinstance(it, dict):
                    continue
                url = it.get("url") or it.get("link") or ""
                if not url:
                    continue
                out.append({
                    "url": url,
                    "source": g.get("name", ""),
                    "group": g.get("group", ""),
                    "region": g.get("region", ""),
                    "channel": it.get("channel") or ch,
                    "title": it.get("title", ""),
                    "title_zh": it.get("title_zh", ""),
                    "summary": clean_text(it.get("summary", "")),
                    "body": it.get("body", "") or "",
                    "body_status": it.get("body_status", ""),
                    "time": it.get("time", ""),
                    "tr": it.get("tr", ""),
                    "origin": fname.replace("-digest.json", ""),
                })
    return out


def score(it: dict[str, Any]) -> tuple:
    """字段完整度打分：正文 > 已译标题 > 摘要 > 原标题。用于同 URL 多源合并。"""
    return (
        1 if len(it.get("body") or "") >= 150 else 0,
        1 if has_zh(it.get("title_zh", "")) else 0,
        1 if has_zh(it.get("summary", "")) else 0,
        len(it.get("summary") or ""),
        len(it.get("body") or ""),
    )


def main() -> int:
    src_zh = load_source_zh()
    # 采集链生成的中文一句话概述（url → 概述），优先于英文 RSS 摘要。
    summary_map = load("summary-zh.json") or {}
    items = digest_items() + grouped_items()

    # 按归一化 URL 分组
    buckets: dict[str, list[dict[str, Any]]] = {}
    for it in items:
        k = norm_url(it["url"])
        if not k:
            continue
        buckets.setdefault(k, []).append(it)

    merged: list[dict[str, Any]] = []
    multi_source = 0
    for k, group in buckets.items():
        group.sort(key=score, reverse=True)
        best = dict(group[0])
        # 多源报道：不同报纸报道了同一 URL（罕见），或同一条被多个来源收录
        others = {g["source"] for g in group}
        if len(others) > 1:
            multi_source += 1
        best["also_in"] = sorted(others - {best["source"]})
        best["_key"] = k
        merged.append(best)

    # 去重后按时间倒序
    merged.sort(key=lambda x: x.get("time") or "", reverse=True)

    out: list[dict[str, Any]] = []
    for i, it in enumerate(merged):
        src = it["source"]
        mapped_summary = summary_map.get(it["url"], "")
        summary_zh = it.get("summary_zh") or (mapped_summary if has_zh(mapped_summary) else "")
        out.append({
            "id": f"c{i:03d}",
            "url": it["url"],
            "source": src,
            "source_zh": src_zh.get(src, src),
            "group": it.get("group", ""),
            "region": it.get("region", ""),
            "channel": it.get("channel", ""),
            "title": it.get("title", ""),
            "title_zh": it.get("title_zh", "") if has_zh(it.get("title_zh", "")) else "",
            "summary": it.get("summary", ""),
            "summary_zh": summary_zh,
            "body": it.get("body", ""),
            "body_status": it.get("body_status", ""),
            "time": it.get("time", ""),
            "tr": it.get("tr", ""),
            "also_in": it.get("also_in", []),
            "origin": it.get("origin", ""),
            # 需要 LLM 处理：无中文标题 或 无中文摘要
            "needs_llm": (not has_zh(it.get("title_zh", ""))) or (not summary_zh),
        })

    sources = sorted({x["source"] for x in out})
    stats = {
        "total": len(out),
        "sources": len(sources),
        "with_body": sum(1 for x in out if len(x.get("body") or "") >= 150),
        "zh_title": sum(1 for x in out if x["title_zh"]),
        "zh_summary": sum(1 for x in out if x["summary_zh"]),
        "need_llm": sum(1 for x in out if x["needs_llm"]),
        "multi_source": multi_source,
        "regions": {},
        "groups": {},
    }
    for x in out:
        stats["regions"][x["region"]] = stats["regions"].get(x["region"], 0) + 1
        stats["groups"][x["group"]] = stats["groups"].get(x["group"], 0) + 1

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8") as f:
        json.dump({"stats": stats, "sources": sources, "items": out},
                  f, ensure_ascii=False, indent=1)

    print(f"合并完成 → {OUT}")
    print(f"  条目 {stats['total']} · 来源 {stats['sources']} · 有正文 {stats['with_body']}")
    print(f"  中文标题 {stats['zh_title']} · 中文摘要 {stats['zh_summary']} · 待 LLM {stats['need_llm']}")
    print(f"  地区分布 {stats['regions']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
