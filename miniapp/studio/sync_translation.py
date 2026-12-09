#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把采集链路的中文翻译写回内容真源 content.json（只更新已存在条目，不新增）。

数据源：
- daily-digest-zh.json 的 title_zh  → 更新 content.json 的 title（titleEn 保留原文对照）
- corpus.json         的 summary_zh → 更新 content.json 的 summary

边界（重要）：
- 只按 url 匹配 content.json 里**已存在**的条目，绝不新增条目、不改 id / included / order /
  category / sources / hot20 —— 这些是人工排版字段，写回不碰。
- 幂等：重复执行结果逐字节一致。
- 默认 dry-run；--apply 才写盘，写盘前自动备份。
- 本机 14B 兜底（--local-fallback）：摘要仍是外文、且 corpus 按 url 匹配不到时启用；
  跳过无正文的 HTML 垃圾 / Comments 占位；dry-run 只列候选不调模型，--apply 才真正翻译。

用法：
    python3 studio/sync_translation.py              # dry-run，只报告会改哪些
    python3 studio/sync_translation.py --local-fallback             # dry-run，含 14B 兜底候选清单
    python3 studio/sync_translation.py --apply      # 实际写回
    python3 studio/sync_translation.py --apply --local-fallback --sync-derived
                                                   # 写回（含 14B 兜底）并同步 data/*.js
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

STUDIO = Path(__file__).resolve().parent
ROOT = STUDIO.parent.parent
CONTENT = STUDIO / "content.json"
DIGEST_ZH = ROOT / "daily-digest-zh.json"
CORPUS = STUDIO / "corpus.json"
APPLY = STUDIO / "apply_content.py"

# 本机 14B 兜底：corpus 的 summary_zh 按 url 对不上时，直接翻译外文摘要。
# 模型名与 .env 的 NEWSRADAR_LOCAL_MODEL 保持一致；Ollama 地址可用 OLLAMA_HOST 覆盖。
OLLAMA_URL = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/") + "/api/generate"
LOCAL_MODEL = os.environ.get("NEWSRADAR_LOCAL_MODEL", "qwen2.5:14b-instruct")
SUMMARY_PROMPT = "把下面这条英文新闻摘要翻译成简体中文，忠实原意，语句通顺。只输出译文，不要解释：\n"


def load_json(path: Path) -> Any:
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def is_zh(s: str) -> bool:
    return bool(__import__("re").search(r"[\u4e00-\u9fff]", str(s or "")))


def is_bare_summary(s: str) -> bool:
    """无实质正文的摘要：Google News 跳转/图片标签、或 'Comments' 之类占位。"""
    t = str(s or "").strip()
    if not t:
        return True
    if re.match(r"<\s*(a|img)\b", t):
        return True
    if t.lower() in ("comments", "comment", "评论"):
        return True
    return False


def local_translate(text: str) -> str:
    """调本机 Ollama 14B 翻译摘要；失败返回空串。"""
    body = json.dumps({
        "model": LOCAL_MODEL,
        "prompt": SUMMARY_PROMPT + text,
        "stream": False,
        "options": {"temperature": 0.2, "num_predict": 300},
    }).encode("utf-8")
    req = urllib.request.Request(OLLAMA_URL, body, {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            data = json.load(resp)
        return str(data.get("response", "")).strip().strip('"').strip()
    except Exception as e:  # 本机不可用时优雅降级，不阻断整批写回
        print(f"    [14B 失败] {e}", file=sys.stderr)
        return ""


def build_maps() -> tuple[dict[str, str], dict[str, str]]:
    """返回 url → 中文标题、url → 中文摘要。"""
    title_map: dict[str, str] = {}
    if DIGEST_ZH.exists():
        for x in load_json(DIGEST_ZH):
            url, zh = x.get("url"), (x.get("title_zh") or "").strip()
            if url and zh and is_zh(zh) and zh != x.get("title"):
                title_map[url] = zh

    summary_map: dict[str, str] = {}
    if CORPUS.exists():
        data = load_json(CORPUS)
        items = data if isinstance(data, list) else (data.get("news") or data.get("items") or [])
        for x in items:
            url, zh = x.get("url"), (x.get("summary_zh") or "").strip()
            if url and zh and is_zh(zh):
                summary_map[url] = zh
    return title_map, summary_map


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="把采集翻译写回 content.json（只更新已匹配条目）")
    ap.add_argument("--apply", action="store_true", help="实际写盘（默认 dry-run）")
    ap.add_argument("--sync-derived", action="store_true", help="写回后跑 apply_content.py 同步 data/*.js")
    ap.add_argument("--local-fallback", action="store_true",
                    help="摘要仍是外文且 corpus 匹配不到时，调本机 14B 翻译（仅 --apply 时真正调用）")
    a = ap.parse_args(argv)

    if not CONTENT.exists():
        print(f"缺少 {CONTENT}", file=sys.stderr)
        return 2

    title_map, summary_map = build_maps()
    print(f"翻译源：中文标题 {len(title_map)} 条，中文摘要 {len(summary_map)} 条")

    content = load_json(CONTENT)
    changes: list[tuple[str, str, str, str]] = []  # (id, field, old, new)
    fallbacks: list[tuple[str, str]] = []  # (id, 摘要原文) —— 需本机 14B 兜底
    seen: set[str] = set()

    for x in content.get("news", []):
        url = x.get("url")
        if not url or url in seen:
            continue
        seen.add(url)

        # 标题：只补「当前仍是外文」的条目。已是中文的一律不动——
        # corpus 里的旧译文质量参差，覆盖会把好标题换成差的（如 c011）。
        zh_title = title_map.get(url)
        if zh_title and not is_zh(x.get("title")):
            # 外文原题存入 titleEn 作对照
            if not x.get("titleEn") or x.get("titleEn") == x.get("title"):
                x["titleEn"] = x.get("title")
            changes.append((x["id"], "title", str(x.get("title"))[:40], zh_title[:40]))
            x["title"] = zh_title

        # 摘要：当前非中文才处理。优先用 corpus 的译文；匹配不到时按需走本机 14B 兜底。
        raw_summary = x.get("summary")
        if raw_summary and not is_zh(raw_summary):
            zh_summary = summary_map.get(url)
            if zh_summary:
                changes.append((x["id"], "summary", str(raw_summary)[:40], zh_summary[:40]))
                x["summary"] = zh_summary
            elif a.local_fallback and not is_bare_summary(raw_summary):
                fallbacks.append((x["id"], str(raw_summary)))

    if not changes and not fallbacks:
        print("无需写回：没有匹配的翻译更新。")
        return 0

    if changes:
        print(f"\n将更新 {len(changes)} 处（{len({c[0] for c in changes})} 条）：")
        for eid, field, old, new in changes[:20]:
            print(f"  [{eid}] {field}: {old!r} → {new!r}")
        if len(changes) > 20:
            print(f"  … 另 {len(changes)-20} 处")

    if fallbacks:
        print(f"\n本机 14B 兜底候选 {len(fallbacks)} 条（corpus 按 url 匹配不到中文摘要）：")
        for eid, raw in fallbacks[:20]:
            print(f"  [{eid}] {raw[:60]!r}")
        if len(fallbacks) > 20:
            print(f"  … 另 {len(fallbacks)-20} 条")

    if not a.apply:
        print("\n[DRY-RUN] 未写盘、未调用 14B。加 --apply 实际执行。")
        return 0

    # 14B 兜底：仅在 --apply 时真正调模型，译文达标才写回（失败保留原文）。
    if fallbacks:
        print("\n调用本机 14B 翻译兜底摘要…")
        by_id = {x["id"]: x for x in content.get("news", [])}
        ok = fail = 0
        for eid, raw in fallbacks:
            zh = local_translate(raw)
            if zh and is_zh(zh) and len(zh) >= 8:
                by_id[eid]["summary"] = zh
                ok += 1
                changes.append((eid, "summary(14B)", raw[:40], zh[:40]))
            else:
                fail += 1
                print(f"  [{eid}] 翻译未达标，保留原文")
        print(f"14B 兜底：成功 {ok}，失败 {fail}")

    backup = CONTENT.with_suffix(f".bak.sync-{datetime.now():%Y%m%d-%H%M%S}")
    shutil.copy2(CONTENT, backup)
    with CONTENT.open("w", encoding="utf-8") as f:
        json.dump(content, f, ensure_ascii=False, indent=2)
    print(f"\n✅ 已写回 {CONTENT}\n   备份：{backup}")

    if a.sync_derived:
        r = subprocess.run([sys.executable, str(APPLY)], cwd=STUDIO)
        if r.returncode:
            print("派生层同步失败，请检查。", file=sys.stderr)
            return r.returncode
        print("✅ 派生层 data/*.js 已同步")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
