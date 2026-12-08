#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 fetch_originals.py 下到的封面图登记进 content.json。

图片只挂到 hot20（今日最热 20 条）上，不写 news/all，避免小程序包体膨胀。
无图事件保留空值，前端按「无图条目省略图片位」处理。

用法：
    python3 studio/apply_images.py           # 写入并打印对照表
    python3 studio/apply_images.py --dry     # 只看结果，不写盘
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

STUDIO = Path(__file__).resolve().parent
APP = STUDIO.parent
CONTENT = STUDIO / "content.json"
ORIG = STUDIO / "originals"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    args = ap.parse_args()

    data = json.loads(CONTENT.read_text(encoding="utf-8"))
    hot = data.get("hot20") or []
    got = 0
    rows = []
    for item in hot:
        eid = item.get("id", "")
        p = ORIG / f"{eid}.json"
        rec = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
        img = (rec.get("image") or {}).get("local", "")
        # 文件必须真在包里，否则小程序会白框
        exists = bool(img) and (APP / img.lstrip("/")).exists()
        item["image"] = img if exists else ""
        if exists:
            got += 1
        rows.append((eid, item.get("title", "")[:22],
                     f"{(rec.get('image') or {}).get('bytes', 0)//1024}KB" if exists else "—",
                     (rec.get("image") or {}).get("from", "")[:58]))

    for eid, t, kb, src in rows:
        flag = "图" if kb != "—" else "缺"
        print(f"{flag} {eid:5} {kb:>5}  {t}  {src}")
    print(f"\n{got}/{len(hot)} 条有图")

    if args.dry:
        print("(--dry 未写盘)")
        return 0
    CONTENT.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"已写入 {CONTENT.name}；接着跑 python3 studio/apply_content.py 生成 data/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
