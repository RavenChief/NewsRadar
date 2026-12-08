#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用上游的时间反解规则回填 content.json 缺失的发布时间。

背景：
  上游 `list_run.py` 抓列表页时只记录 title + url，漏掉了发布时间，
  导致 222/424 条没有时间、时效性无从判断。
  现已在 `list_run.py` 中补上 `time_from_url()`，本脚本用同一套规则
  回填历史数据。

用法:
    python3 studio/backfill_time.py            # 只报告，不改
    python3 studio/backfill_time.py --apply    # 回填并写回 content.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
CONTENT = ROOT / "studio" / "content.json"
UPSTREAM = Path("/Users/ericzhang/Raven_projects/temp_20261203_01/list_run.py")

# 与上游 list_run.py 保持一致（不跨目录 import，避免依赖上游可导入）
DATE_PATTERNS = (
    (re.compile(r"/(\d{4})/(\d{2})/(\d{2})/"), (1, 2, 3)),
    (re.compile(r"/(\d{4})-(\d{2})-(\d{2})/"), (1, 2, 3)),
    (re.compile(r"/(\d{4})/(\d{2})(\d{2})/"), (1, 2, 3)),
    (re.compile(r"/n1/(\d{4})/(\d{2})(\d{2})/"), (1, 2, 3)),
    (re.compile(r"/(\d{4})(\d{2})(\d{2})[-/]"), (1, 2, 3)),
    (re.compile(r"story(\d{4})(\d{2})(\d{2})-"), (1, 2, 3)),
    (re.compile(r"/(\d{4})_(\d{2})_(\d{2})_"), (1, 2, 3)),
)


def time_from_url(url: str) -> str:
    """从 URL 反解发布时间（YYYY-MM-DD），失败返回 ""。

    年份窗口 2020-2030：避免把章节号（如 /atcl/nxt/info/18/）当成年份。
    """
    if not url:
        return ""
    for pat, (yi, mi, di) in DATE_PATTERNS:
        m = pat.search(url)
        if not m:
            continue
        try:
            y, mo, d = int(m.group(yi)), int(m.group(mi)), int(m.group(di))
            if not (2020 <= y <= 2030 and 1 <= mo <= 12 and 1 <= d <= 31):
                continue
            return f"{y:04d}-{mo:02d}-{d:02d}"
        except (ValueError, IndexError):
            continue
    return ""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="写回 content.json")
    a = ap.parse_args()

    content = json.loads(CONTENT.read_text(encoding="utf-8"))
    news = content["news"]

    missing = [n for n in news if not n.get("time")]
    print(f"总条目 {len(news)}｜缺时间 {len(missing)}")

    filled: list[dict[str, Any]] = []
    still: list[dict[str, Any]] = []
    for n in missing:
        t = time_from_url(n.get("url", ""))
        if t:
            filled.append({"item": n, "time": t})
        else:
            still.append(n)

    print(f"URL 反解成功 {len(filled)}｜仍缺 {len(still)}")

    if still:
        from collections import Counter
        src = Counter((n.get("sources") or ["?"])[0] for n in still)
        print("\n仍缺时间的来源（URL 不含日期，需 RSS 或人工补）:")
        for k, v in src.most_common():
            print(f"  {v:3d}  {k}")

    if a.apply and filled:
        for f in filled:
            f["item"]["time"] = f["time"]
        CONTENT.write_text(
            json.dumps(content, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"\n已写回 {CONTENT}（回填 {len(filled)} 条）")
    elif a.apply:
        print("\n无可回填数据")

    # 复核上游是否已同步
    if UPSTREAM.exists():
        src_text = UPSTREAM.read_text(encoding="utf-8")
        print(f"\n上游 list_run.py 已含 time_from_url: {'def time_from_url' in src_text}")
        print(f"上游 extract 已写入 time 字段: {'\"time\": time_from_url(full)' in src_text}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
