#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 studio/originals/*.json 的原文压成「比对用摘要」。

为什么需要这一步：一篇原文 1500 词，20 条事件 60 多篇，直接通读既慢又会把
关键差异淹没。这里只保留三样东西——导语、含数字/引述/归因的句子、数字清单，
足够判断「谁说了什么、谁少说了什么、哪里互相打架」。

产出：studio/originals/_digest-{batch}.md（按事件分批，便于逐批阅读）
用法：python3 studio/make_diff_digest.py --size 7
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

STUDIO = Path(__file__).resolve().parent
ORIG = STUDIO / "originals"

SPLIT = re.compile(r"(?<=[。！？!?])\s+|(?<=\.)\s+(?=[A-Z0-9\"“‘])")
NUM = re.compile(r"\d[\d,.]*\s?(?:%|万|亿|人|名|个|家|席|票|年|月|日|小时|分钟|公里|"
                 r"million|billion|thousand|percent|people|killed|seats|votes|years|"
                 r"hours|km|days|troops|soldiers|children|women)", re.I)
HINT = re.compile(r"(said|says|according to|claimed|denied|confirmed|reported|"
                  r"表示|称|据|宣布|否认|证实|报道|援引|指出|强调|批评|指责|"
                  r"sagte|erklärte|laut|によると|と述べた|明らかにした)", re.I)


def sentences(text: str) -> list[str]:
    parts = []
    for block in text.split("\n"):
        parts.extend(p.strip() for p in SPLIT.split(block) if p and p.strip())
    return [p for p in parts if len(p) > 20]


def nums(text: str) -> list[str]:
    seen, out = set(), []
    for m in NUM.finditer(text):
        s = re.sub(r"\s+", "", m.group(0))
        if s not in seen:
            seen.add(s)
            out.append(s)
    return out


def digest_event(rec: dict) -> str:
    arts = [a for a in rec.get("articles") or [] if a.get("words", 0) >= 30]
    L = [f"## {rec['id']} · {rec['title']}",
         f"（{len(arts)} 篇可读原文"
         + (f"，失败 {len(rec['failed'])} 篇："
            + "、".join(f"{f['source']}" for f in rec["failed"]) if rec.get("failed") else "")
         + f"）{' 图 ✓' if rec.get('image') else ' 图 ✗'}"]
    if len(arts) < 2:
        L.append("> **单源事件**：只有一篇可读原文，无法做跨源对照，只能核事实与口径。")
    for a in arts:
        body = a["text"]
        ss = sentences(body)
        lead = " ".join(ss[:2])[:420]
        key, used = [], set()
        for s in ss:
            if len(key) >= 6:
                break
            if s in used:
                continue
            if HINT.search(s) or re.search(r"\d{2,}", s):
                key.append(s[:240])
                used.add(s)
        L.append(f"\n### {a['source']}（{a.get('lang','')}，{a['words']} 词）")
        L.append(f"**原题**：{a['title'][:140]}")
        L.append(f"**导语**：{lead}")
        if key:
            L.append("**要点**：\n" + "\n".join(f"- {k}" for k in key))
        n = nums(body)
        if n:
            L.append("**数字**：" + " / ".join(n[:18]))
    return "\n".join(L)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--size", type=int, default=7, help="每批几个事件")
    args = ap.parse_args()

    content = json.loads((STUDIO / "content.json").read_text(encoding="utf-8"))
    order = [h["id"] for h in content.get("hot20") or []]
    recs = []
    for eid in order:
        p = ORIG / f"{eid}.json"
        if p.exists():
            recs.append(json.loads(p.read_text(encoding="utf-8")))

    chunks = [recs[i:i + args.size] for i in range(0, len(recs), args.size)]
    for i, ch in enumerate(chunks, 1):
        out = ORIG / f"_digest-{i}.md"
        out.write_text("\n\n".join(digest_event(r) for r in ch), encoding="utf-8")
        print(f"batch {i}: {len(ch)} 事件 -> {out.name} "
              f"({out.stat().st_size // 1024}KB, {len(out.read_text(encoding='utf-8'))} 字符)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
