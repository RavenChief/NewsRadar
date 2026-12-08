#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""事件级去重：把「同一事件的多源报道」合并成一条，供 hot20 / 列表使用。

问题：content.json 的 news 是**文章级**（一篇 URL 一条）。同一事件被 CBS、FT、
NPR、Reuters 各写一篇，就会产生 4 条记录，而它们的 sources 因为反查了同一个
cluster，显示为同一组 4 家 —— 看起来像「CBS 发了 4 条一样的新闻」。

做法：
1. 用本地 bge-m3 给每条 news 的「标题 + 摘要」算语义向量（按 url 缓存）；
2. Union-Find 单链接聚类：余弦 ≥ 0.68 且发布时间相差 ≤ 72 小时即同一事件；
3. 每个事件选代表条目（源最多 / 摘要最长 / 非 Google News 中转），
   聚合源并集，保留全部原文链接；
4. 事件级热度排序，取 Top N 写回 hot20。

用法:
    python3 studio/dedupe_events.py                # 重建 hot20（默认 20 条）
    python3 studio/dedupe_events.py --hot 20 --dry-run
    python3 studio/dedupe_events.py --threshold 0.68
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import re
import urllib.request
from pathlib import Path
from typing import Any

STUDIO = Path(__file__).resolve().parent
CONTENT = STUDIO / "content.json"
CACHE = STUDIO / ".embeddings.json"
EVENTS = STUDIO / "events.json"

OLLAMA = "http://127.0.0.1:11434"
EMBED_MODEL = "bge-m3"

# 中文标题里出现即视为同一事件主题的高置信实体（用于兜底，避免译文差异漏合并）
THRESHOLD = 0.68
MAX_GAP_HOURS = 72


# ---------- 嵌入 ----------

def load_cache() -> dict[str, list[float]]:
    if CACHE.exists():
        try:
            return json.loads(CACHE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
    return {}


def save_cache(cache: dict[str, list[float]]) -> None:
    CACHE.write_text(json.dumps(cache), encoding="utf-8")


def embed_batch(texts: list[str], retries: int = 2) -> list[list[float]]:
    payload = json.dumps({"model": EMBED_MODEL, "input": texts}).encode()
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(
                f"{OLLAMA}/api/embed", data=payload,
                headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=180) as r:
                return json.load(r)["embeddings"]
        except Exception:
            if attempt == retries:
                raise
    return []


def embed_items(items: list[dict[str, Any]], cache: dict[str, list[float]]) -> list[list[float]]:
    todo = [x for x in items if x.get("url") not in cache]
    for i in range(0, len(todo), 16):
        batch = todo[i:i + 16]
        texts = [(x.get("title") or "") + "。" + (x.get("summary") or "") for x in batch]
        vecs = embed_batch(texts)
        for x, v in zip(batch, vecs):
            cache[x["url"]] = v
        print(f"  embedded {min(i + 16, len(todo))}/{len(todo)}", flush=True)
    if todo:
        save_cache(cache)
    return [cache[x["url"]] for x in items]


def unit(v: list[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


# ---------- 时间 ----------

def parse_ts(s: str) -> float:
    if not s:
        return 0.0
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except (ValueError, TypeError):
        return 0.0


# ---------- 聚类 ----------

class UF:
    def __init__(self, n: int):
        self.p = list(range(n))

    def find(self, x: int) -> int:
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[rb] = ra


def cluster(items: list[dict[str, Any]], vecs: list[list[float]],
            threshold: float, gap_hours: float) -> list[list[int]]:
    n = len(items)
    units = [unit(v) for v in vecs]
    ts = [parse_ts(x.get("time") or "") for x in items]
    toks = [latin_tokens(x) for x in items]
    uf = UF(n)
    gap = gap_hours * 3600

    for i in range(n):
        ui = units[i]
        for j in range(i + 1, n):
            # 时间窗先剪枝：两边都有时间且差太多，直接跳过
            if ts[i] and ts[j] and abs(ts[i] - ts[j]) > gap:
                continue
            # 实体正交：两边都有拉丁实体词但完全无交集 → 不同事件，
            # 挡住「同地区不同事件」被语义相似度误并（如霍尔木兹海峡系列）。
            if toks[i] and toks[j] and not (toks[i] & toks[j]):
                continue
            uj = units[j]
            dot = 0.0
            for a, b in zip(ui, uj):
                dot += a * b
            if dot >= threshold:
                uf.union(i, j)

    groups: dict[int, list[int]] = {}
    for i in range(n):
        groups.setdefault(uf.find(i), []).append(i)

    # 二次校验：单链接会沿「同一地区/同一战役」链式扩张，
    # 用簇内 medoid 收紧，剔除与中心明显不相关的成员。
    refined: list[list[int]] = []
    for g in groups.values():
        refined.extend(_refine(g, units, threshold))
    return sorted(refined, key=len, reverse=True)


def _dot(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


def _refine(members: list[int], units: list[list[float]], threshold: float,
            rounds: int = 2) -> list[list[int]]:
    """以 medoid 为中心收缩簇，剔除链式误并入的成员。"""
    if len(members) <= 2:
        return [members]
    core = list(members)
    out: list[list[int]] = []
    for _ in range(rounds):
        if len(core) <= 2:
            break
        medoid = max(core, key=lambda i: sum(_dot(units[i], units[j]) for j in core))
        keep, drop = [], []
        for i in core:
            if i == medoid or _dot(units[i], units[medoid]) >= threshold - 0.06:
                keep.append(i)
            else:
                drop.append(i)
        core = keep
        if drop:
            out.append(drop)
    out.insert(0, core)
    return out


# ---------- 实体词 ----------

TOKEN_STOP = {
    "the", "and", "for", "with", "from", "after", "over", "into", "that", "this",
    "says", "say", "said", "will", "has", "have", "are", "was", "were", "not",
    "new", "how", "why", "what", "who", "its", "his", "her", "their", "they",
    "you", "our", "out", "about", "more", "than", "amid", "near",
}


def latin_tokens(x: dict[str, Any]) -> set[str]:
    """标题里的拉丁/数字实体（F-16、Hassan、Eisenkot…），用于挡住误合并。"""
    blob = ((x.get("title") or "") + " " + (x.get("titleEn") or "")).lower()
    return {t for t in re.findall(r"[a-z][a-z0-9\-]{1,}", blob) if t not in TOKEN_STOP}


# ---------- 代表条目 ----------

BAD_HOST = ("news.google.com",)


def pick_representative(idx: list[int], items: list[dict[str, Any]],
                        vecs: list[list[float]]) -> int:
    """medoid：与簇内其他成员平均相似度最高的那篇，最能代表事件本身。

    medoid 比「摘要最长」稳：译文长短受源站文风影响，而语义中心不受影响。
    Google News 中转链接在语义同分时降级，避免代表条目没有可用原文。
    """
    if len(idx) == 1:
        return idx[0]
    units = {i: unit(vecs[i]) for i in idx}

    def avg(i: int) -> float:
        return sum(_dot(units[i], units[j]) for j in idx if j != i) / (len(idx) - 1)

    def quality(i: int) -> int:
        url = items[i].get("url") or ""
        return 0 if any(h in url for h in BAD_HOST) else 1

    return max(idx, key=lambda i: (round(avg(i), 4), quality(i),
                                   len(items[i].get("summary") or "")))


def hot_score(x: dict[str, Any], now: float) -> float:
    s = 0.0
    srcs = len(x.get("sources") or [])
    if srcs >= 2:
        s += 40 + (srcs - 2) * 12
    s += {"地缘政治与战争": 28, "科技": 18, "财经": 12}.get(x.get("category") or "", 0)
    s += {"中国大陆": 14, "台湾地区": 14, "其他华语": 10, "日本": 6}.get(x.get("region") or "", 0)
    ts = parse_ts(x.get("time") or "")
    if ts:
        s += max(0.0, 12 - (now - ts) / 3600)
    return s


# ---------- 主流程 ----------

def build_events(threshold: float, gap_hours: float) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    content = json.loads(CONTENT.read_text(encoding="utf-8"))
    news = content["news"]

    cache = load_cache()
    missing = len([x for x in news if x.get("url") not in cache])
    print(f"news={len(news)} 待嵌入={missing}")
    vecs = embed_items(news, cache)

    groups = cluster(news, vecs, threshold, gap_hours)
    now = dt.datetime.now(dt.timezone.utc).timestamp()

    events: list[dict[str, Any]] = []
    for g in groups:
        if len(g) == 1 and len((news[g[0]].get("sources") or [])) < 2:
            pass  # 单篇单源也算一个事件
        rep = pick_representative(g, news, vecs)
        base = news[rep]
        raw = base.get("summary") or ""

        # 源并集（保持首次出现顺序）+ 每源的原文链接
        seen: dict[str, str] = {}
        links: list[dict[str, str]] = []
        for i in sorted(g, key=lambda k: -(len(news[k].get("summary") or ""))):
            x = news[i]
            u = x.get("url") or ""
            if u and not any(h in u for h in BAD_HOST) and u not in seen:
                seen[u] = x.get("title") or ""
                links.append({"url": u,
                              "title": (x.get("title") or "").strip(),
                              "source": (x.get("sources") or [""])[0]})
        sources: list[str] = []
        for i in g:
            for s in (news[i].get("sources") or []):
                if s not in sources:
                    sources.append(s)

        times = [news[i].get("time") or "" for i in g]
        latest = max(times) if times else ""

        merged = dict(base)
        merged["sources"] = sources
        merged["url"] = links[0]["url"] if links else (base.get("url") or "")
        merged["links"] = links
        merged["time"] = latest
        merged["heat"] = len(sources)
        merged["multi"] = len(sources) >= 2
        merged["memberIds"] = [news[i]["id"] for i in g]
        merged["_score"] = hot_score(merged, now)
        events.append(merged)

        # 回写到 news：后台按 eventId 聚合，避免「按热度重算」时同一事件又裂成多条
        for i in g:
            news[i]["eventId"] = base["id"]
            news[i]["eventSize"] = len(g)

    events.sort(key=lambda x: -x["_score"])
    for i, e in enumerate(events):
        e["order"] = i

    return content, events


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--hot", type=int, default=20)
    ap.add_argument("--threshold", type=float, default=THRESHOLD)
    ap.add_argument("--gap-hours", type=float, default=MAX_GAP_HOURS)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    content, events = build_events(a.threshold, a.gap_hours)

    dup = [e for e in events if len(e["memberIds"]) > 1]
    print(f"\n事件数={len(events)}（合并掉 {len(content['news']) - len(events)} 篇重复报道）")
    print(f"多篇事件={len(dup)}")

    top = events[:a.hot]
    print(f"\n=== 事件级 Top{a.hot} ===")
    for e in top:
        tag = f"[{len(e['memberIds'])}篇]" if len(e["memberIds"]) > 1 else "     "
        print(f"{e['order'] + 1:2d} {tag} {e['id']}  {'/'.join(s.split()[0] for s in e['sources'])[:34]:36s} {e['title'][:36]}")

    if a.dry_run:
        return

    hot20 = []
    for i, e in enumerate(top):
        hot20.append({
            "id": e["id"],
            "title": e["title"],
            "summary": e["summary"],
            "titleEn": e.get("titleEn", ""),
            "sources": e["sources"],
            "region": e.get("region", ""),
            "category": e.get("category", ""),
            "time": e.get("time", ""),
            "url": e.get("url", ""),
            "links": e.get("links", []),
            "memberIds": e.get("memberIds", [e["id"]]),
            "order": i,
        })
    content["hot20"] = hot20
    content.setdefault("meta", {})["events"] = len(events)
    content["meta"]["dedupe"] = {
        "threshold": a.threshold,
        "gapHours": a.gap_hours,
        "mergedArticles": len(content["news"]) - len(events),
    }
    CONTENT.write_text(json.dumps(content, ensure_ascii=False, indent=1), encoding="utf-8")
    EVENTS.write_text(json.dumps(
        [{k: v for k, v in e.items() if k != "_score"} for e in events],
        ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n已写入 {CONTENT.name}（hot20={len(hot20)}）与 {EVENTS.name}")


if __name__ == "__main__":
    main()
