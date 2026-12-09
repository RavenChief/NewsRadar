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

用法：
    python3 studio/sync_translation.py              # dry-run，只报告会改哪些
    python3 studio/sync_translation.py --apply      # 实际写回
    python3 studio/sync_translation.py --apply --sync-derived   # 写回并同步 data/*.js
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

STUDIO = Path(__file__).resolve().parent
ROOT = STUDIO.parent.parent
CONTENT = STUDIO / "content.json"
DIGEST_ZH = ROOT / "daily-digest-zh.json"
CORPUS = STUDIO / "corpus.json"
APPLY = STUDIO / "apply_content.py"


def load_json(path: Path) -> Any:
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def is_zh(s: str) -> bool:
    return bool(__import__("re").search(r"[\u4e00-\u9fff]", str(s or "")))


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
    a = ap.parse_args(argv)

    if not CONTENT.exists():
        print(f"缺少 {CONTENT}", file=sys.stderr)
        return 2

    title_map, summary_map = build_maps()
    print(f"翻译源：中文标题 {len(title_map)} 条，中文摘要 {len(summary_map)} 条")

    content = load_json(CONTENT)
    changes: list[tuple[str, str, str, str]] = []  # (id, field, old, new)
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

        # 摘要：当前非中文且 corpus 有中文摘要时才写
        zh_summary = summary_map.get(url)
        if zh_summary and not is_zh(x.get("summary")):
            changes.append((x["id"], "summary", str(x.get("summary"))[:40], zh_summary[:40]))
            x["summary"] = zh_summary

    if not changes:
        print("无需写回：没有匹配的翻译更新。")
        return 0

    print(f"\n将更新 {len(changes)} 处（{len({c[0] for c in changes})} 条）：")
    for eid, field, old, new in changes[:20]:
        print(f"  [{eid}] {field}: {old!r} → {new!r}")
    if len(changes) > 20:
        print(f"  … 另 {len(changes)-20} 处")

    if not a.apply:
        print("\n[DRY-RUN] 未写盘。加 --apply 实际执行。")
        return 0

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
