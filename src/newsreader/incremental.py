#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""增量抓取去重：按「上次抓取点 + 内容指纹」判定新增，替代期次日期窗口筛选。

三层判定（用户拍板 2026-12-09）：
- L1 有 time：time > last_fetch_at → 新增；否则旧稿丢弃
- L2 无 time：用抓取时刻补 time；按标题归一化指纹比对，重复丢弃
- L3 连载/副标题不同：同来源 + 标题相似度≥阈值 + 时间相近 → 本机 14B 生成
  一句话概括，与库内概括比对，一致则判重

状态持久化在 .fetch-memory.json（与现有失败计数共存，不冲突）：
- last_fetch_at：上次成功采集的 UTC 时刻（ISO8601）
- titles：{fingerprint: {title, gist, source, first_seen}}
- seen_urls：{url: first_seen}  —— url 级兜底判重
"""
from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
import re
import sys
import unicodedata
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent.parent
MEMORY_PATH = ROOT / ".fetch-memory.json"
CONTENT_PATH = ROOT / "miniapp" / "studio" / "content.json"

# L3 参数（用户 2026-12-09 拍板：阈值按推荐 0.6）
SIM_THRESHOLD = 0.6
SAME_SERIES_DAYS = 3

# 本机 14B 概括
OLLAMA_URL = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/") + "/api/generate"
LOCAL_MODEL = os.environ.get("NEWSRADAR_LOCAL_MODEL", "qwen2.5:14b-instruct")
GIST_PROMPT = (
    "把下面这条新闻压成一句不超过30字的中文概括（谁+做了什么+关键结果），"
    "只输出概括本身，不要解释、不要引号：\n"
)


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def parse_time(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        s = str(value).strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except (ValueError, TypeError):
        return None


def norm_title(t: str) -> str:
    """标题归一化：NFKC + 去符号空白 + 小写，与 merge.norm_key 同口径。"""
    s = unicodedata.normalize("NFKC", str(t or "")).lower()
    return re_sub(s)


def re_sub(s: str) -> str:
    return re.sub(r"[\s\W_]+", "", s)[:80]


def fingerprint(t: str) -> str:
    norm = norm_title(t)
    return hashlib.sha1(norm.encode("utf-8")).hexdigest()[:16] if norm else ""


def similarity(a: str, b: str) -> float:
    na, nb = norm_title(a), norm_title(b)
    if not na or not nb:
        return 0.0
    return difflib.SequenceMatcher(None, na, nb).ratio()


def local_gist(title: str, body: str) -> str:
    """本机 14B 生成一句话概括；失败返回空串（保守：判不出则不判重）。"""
    text = (str(title or "") + "\n" + str(body or "")[:300]).strip()
    if not text:
        return ""
    payload = json.dumps({
        "model": LOCAL_MODEL,
        "prompt": GIST_PROMPT + text,
        "stream": False,
        "options": {"temperature": 0.2, "num_predict": 60},
    }).encode("utf-8")
    req = urllib.request.Request(OLLAMA_URL, payload, {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.load(resp)
        return str(data.get("response", "")).strip().strip('"').strip()
    except Exception as e:
        print(f"    [14B 概括失败] {e}", file=sys.stderr)
        return ""


def load_state(path: Path = MEMORY_PATH) -> dict:
    state: dict = {"urls": {}, "sources": {}, "last_fetch_at": None, "titles": {}, "seen_urls": {}}
    if path.exists():
        try:
            loaded = json.load(open(path, encoding="utf-8"))
            if isinstance(loaded, dict):
                state.update(loaded)
        except Exception:
            pass
    state.setdefault("titles", {})
    state.setdefault("seen_urls", {})
    state.setdefault("last_fetch_at", None)
    return state


def save_state(state: dict, path: Path = MEMORY_PATH) -> None:
    json.dump(state, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)


def build_initial_baseline(state: dict) -> int:
    """首次运行：用 content.json 的 url + 标题建基线，返回写入条数。"""
    if state.get("last_fetch_at"):
        return 0  # 已有水位，不重建
    if not CONTENT_PATH.exists():
        return 0
    c = json.load(open(CONTENT_PATH, encoding="utf-8"))
    n = 0
    for x in c.get("news", []):
        url, title = x.get("url"), x.get("title")
        if url and url not in state["seen_urls"]:
            state["seen_urls"][url] = "baseline"
            n += 1
        fp = fingerprint(title)
        if fp and fp not in state["titles"]:
            state["titles"][fp] = {
                "title": title, "gist": "", "source": (x.get("sources") or [""])[0],
                "first_seen": "baseline",
            }
    return n


def judge_items(items: list[dict], state: dict, *, fetch_at: datetime | None = None,
                use_14b: bool = True, stats: dict | None = None) -> list[dict]:
    """三层判定，返回判为新增的条目。会就地给无 time 的稿子补 time。

    --no-incremental 时不调用本函数，走原有全量逻辑。
    """
    stats = stats if stats is not None else {}
    stats.setdefault("l1_new", 0)
    stats.setdefault("l1_old", 0)
    stats.setdefault("l2_new", 0)
    stats.setdefault("l2_dup", 0)
    stats.setdefault("l3_dup", 0)
    stats.setdefault("l3_calls", 0)
    fetch_at = fetch_at or now_utc()
    fetch_iso = iso(fetch_at)
    last = parse_time(state.get("last_fetch_at"))

    new_items: list[dict] = []
    for it in items:
        url = it.get("url")
        title = it.get("title") or ""
        src = it.get("source") or ""
        fp = fingerprint(title)

        # url 级兜底：昨天抓过的 url 一律不算新增（连载若换 url 才走后面判定）
        if url and url in state["seen_urls"]:
            stats["l2_dup"] += 1
            continue

        t = parse_time(it.get("time"))
        if t:
            # L1：有时间戳，晚于上次抓取点才算新增
            if last and t <= last:
                stats["l1_old"] += 1
                continue
            stats["l1_new"] += 1
        else:
            # L2：无时间戳 → 补抓取时刻，按标题指纹判重
            it["time"] = fetch_iso
            it["_time_filled"] = True
            if fp and fp in state["titles"]:
                stats["l2_dup"] += 1
                continue
            stats["l2_new"] += 1

        # L3：同来源 + 标题相似 + 时间相近 → 调 14B 概括比对判重
        if fp and use_14b and _maybe_serial_dup(it, fp, src, t or fetch_at, state, stats):
            stats["l3_dup"] += 1
            continue

        new_items.append(it)
        # 登记到库（本次新增的也要进库，防止同批内重复）
        if url:
            state["seen_urls"][url] = fetch_iso
        if fp:
            rec = state["titles"].setdefault(fp, {})
            rec.update({
                "title": title,
                "source": src,
                "first_seen": fetch_iso,
                "gist": rec.get("gist", ""),
            })
    return new_items


def _maybe_serial_dup(it: dict, fp: str, src: str, t: datetime, state: dict, stats: dict) -> bool:
    """连载判重：找同来源、标题相似、时间相近的库条目，调 14B 概括比对。"""
    candidates = []
    for other_fp, rec in state["titles"].items():
        if other_fp == fp:
            continue
        if src and rec.get("source") and rec["source"] != src:
            continue
        if similarity(it.get("title") or "", rec.get("title", "")) < SIM_THRESHOLD:
            continue
        rt = parse_time(rec.get("first_seen"))
        if rt and abs((t - rt).days) > SAME_SERIES_DAYS:
            continue
        candidates.append((other_fp, rec))
    if not candidates:
        return False

    # 只有库里已有概括，或需要新生成概括时，才调 14B
    gist = local_gist(it.get("title") or "", it.get("summary") or it.get("body") or "")
    stats["l3_calls"] += 1
    if not gist:
        return False  # 概括失败 → 保守不判重，宁可多收不漏
    it["gist"] = gist

    for other_fp, rec in candidates:
        old_gist = rec.get("gist")
        if old_gist:
            # 概括一致（完全一致或高相似）→ 判为同一篇的连载，丢弃
            if gist == old_gist or similarity(gist, old_gist) >= SIM_THRESHOLD:
                return True
        else:
            # 旧条目是基线建立、没有概括：退化为标题高相似判重（阈值更严，避免误杀）
            if similarity(gist, rec.get("title", "")) >= 0.75:
                return True
    return False


def commit_fetch(state: dict, fetch_at: datetime, path: Path = MEMORY_PATH) -> None:
    """采集成功后提交水位（只在 digest 写出成功后调用）。"""
    state["last_fetch_at"] = iso(fetch_at)
    save_state(state, path)


def main(argv=None) -> int:
    """独立 CLI：查看/建基线/重置水位，供调试与首次初始化。"""
    ap = argparse.ArgumentParser(description="增量抓取去重状态管理")
    ap.add_argument("--show", action="store_true", help="显示当前水位与库规模")
    ap.add_argument("--init-baseline", action="store_true", help="用 content.json 建首次基线")
    ap.add_argument("--reset", action="store_true", help="清空水位与标题库（谨慎）")
    a = ap.parse_args(argv)

    state = load_state()
    if a.reset:
        state["last_fetch_at"] = None
        state["titles"] = {}
        state["seen_urls"] = {}
        save_state(state)
        print("✅ 已重置水位与指纹库")
        return 0
    if a.init_baseline:
        n = build_initial_baseline(state)
        save_state(state)
        print(f"✅ 已建基线：{n} 条 content.json 条目")
        return 0
    print(f"水位 last_fetch_at: {state.get('last_fetch_at')}")
    print(f"标题指纹库: {len(state['titles'])} 条")
    print(f"url 记录: {len(state['seen_urls'])} 条")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
