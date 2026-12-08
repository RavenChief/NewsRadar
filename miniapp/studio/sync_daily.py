#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""每日选题同步器。

把 writing-output/<date>/runs/<run_id>/ 的真实产出同步成小程序数据层，
并校验 run 的日期是否与目标日期一致——**过期即报错**，避免用昨天的选题冒充今天。

产品需求依据（docs/DEVELOPMENT.md 与 trae 的 selection-audit-refactor 方案）：
  · propose 每次运行都从当日 clusters + digest 回灌正文，产出当日 20 题
  · 运行目录 writing-output/<date>/runs/<run_id>/，按日期隔离
  · 快照机制保证「次日根目录文件覆盖后，已选题含义不变」
  → 因此每天必须重跑 propose，不能沿用前一天的候选

用法:
    python3 studio/sync_daily.py --date 2026-12-07     # 同步指定日期
    python3 studio/sync_daily.py --date today            # 同步今天
    python3 studio/sync_daily.py --date today --check     # 只检查不写入
    python3 studio/sync_daily.py --date today --allow-stale  # 允许过期（仍会警告）
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT.parent
# writing-output 的位置：优先环境变量，其次在 temp_20261203_01 下
_CANDIDATES = [
    Path(os.getenv("NEWSRADAR_WRITING_OUTPUT", "")) if os.getenv("NEWSRADAR_WRITING_OUTPUT") else None,
    APP / "temp_20261203_01" / "writing-output",
    Path("/Users/ericzhang/Raven_projects/temp_20261203_01/writing-output"),
]
WRITING = next((p for p in _CANDIDATES if p and p.exists()), _CANDIDATES[-1])
DATA = ROOT / "data"


class SyncError(RuntimeError):
    """同步失败。"""


def today_str() -> str:
    return date.today().isoformat()


def find_run(date_str: str) -> Path:
    """找指定日期下最新的 run 目录。"""
    day_dir = WRITING / date_str
    if not day_dir.exists():
        raise SyncError(
            f"没有 {date_str} 的运行目录。\n"
            f"  目录：{day_dir}\n"
            f"  需要先执行：python3 news_writing_agent.py propose --date {date_str} --count 20"
        )
    runs = sorted(d for d in day_dir.glob("runs/*") if d.is_dir())
    if not runs:
        raise SyncError(
            f"{date_str} 下没有 run 目录。\n"
            f"  需要先执行：python3 news_writing_agent.py propose --date {date_str} --count 20"
        )
    return runs[-1]


def load_json(path: Path) -> Any:
    if not path.exists():
        raise SyncError(f"缺少文件：{path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SyncError(f"{path.name} 不是合法 JSON：{exc}") from exc


def parse_published(value: str | None) -> str:
    """把历史材料的 published 解析成 YYYY-MM-DD。

    RSS 的 pubDate 是 RFC 822 格式（如 'Wed, 08 Apr 2026 07:00:00 GMT'），
    也可能是 ISO 串。统一输出日期部分。
    """
    if not value:
        return ""
    raw = str(value).strip()
    try:
        return datetime.strptime(raw, "%a, %d %b %Y %H:%M:%S %Z").strftime("%Y-%m-%d")
    except ValueError:
        pass
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).strftime("%Y-%m-%d")
    except ValueError:
        pass
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", raw)
    return m.group(0) if m else raw[:10]


def build_workflow(run_dir: Path, date_str: str) -> dict[str, Any]:
    """从 run 目录构建小程序 workflow 数据。

    支持部分完成的阶段：
      · 只有 propose → 有 20 候选，短名单/历史/深评为空并标注待完成
      · 有 research → 补齐 5 题历史材料
      · 有 draft    → 补齐深度评论
    这样用户每天跑完 propose 就能在小程序看到当日选题，
    而不必等整个 20→5→1 流程走完。
    """
    state = load_json(run_dir / "state.json")
    cands = load_json(run_dir / "candidates.json")

    state_date = (state.get("date") or "")[:10]
    if state_date and state_date != date_str:
        raise SyncError(
            f"run 目录日期与目标日期不一致：run={state_date} 目标={date_str}\n"
            f"  请为 {date_str} 重新运行 propose。"
        )

    cand_list = cands.get("candidates", [])
    if len(cand_list) != 20:
        raise SyncError(f"候选数应为 20，实际 {len(cand_list)}")

    # research 可能还没跑（用户尚未选 5 题）
    hist_path = run_dir / "history.json"
    history = load_json(hist_path) if hist_path.exists() else {"topics": []}

    shortlist_idx = state.get("shortlist", [])
    shortlist = []
    for no in shortlist_idx:
        for c in cand_list:
            if c.get("candidate_index") == no:
                shortlist.append(c)
                break

    final = state.get("final_selection") or {}
    final_cand_idx = final.get("candidate_index")

    # 历史材料按题目聚合
    hist_by_topic: dict[str, list] = {}
    for t in history.get("topics", []):
        hist_by_topic[t.get("topic_id")] = t

    def brief_topic(c: dict, is_short: bool = False,
                    is_final: bool = False) -> dict:
        """把候选（candidates.json 的 schema）转成小程序 workflow 的 schema。

        字段名与小程序页面保持一致（topicId / sourceCount / shortlisted / final…），
        否则 pages/topics、pages/context、pages/review 会读不到值。
        """
        topic_id = c.get("topic_id")
        h = hist_by_topic.get(topic_id, {})
        results = h.get("results", [])
        timeline = []
        for r in results:
            timeline.append({
                "date": parse_published(r.get("published")),
                "source": r.get("source", ""),
                "title": r.get("title", ""),
                "excerpt": (r.get("body_excerpt") or "")[:220],
                "category": r.get("category", ""),
                "url": r.get("url", ""),
            })
        sources = c.get("sources", []) or ([c["source"]] if c.get("source") else [])
        return {
            "topicId": topic_id,
            "no": c.get("candidate_index"),
            "candidateNo": c.get("candidate_index"),
            "title": c.get("title_zh") or c.get("title", ""),
            "titleEn": c.get("title", ""),
            "summary": c.get("summary_zh") or "",
            "sources": sources,
            "sourceCount": c.get("source_count", len(sources)),
            "score": c.get("editorial_score", 0),
            "reason": c.get("selection_reason", ""),
            "shortlisted": is_short,
            "final": is_final,
            "timeline": timeline,
            "coverage": f"{h.get('eligible_count', len(results))} 条合格背景材料",
            "eligibleCount": h.get("eligible_count", len(results)),
            "noEvidenceReason": h.get("no_evidence_reason", ""),
        }

    final_topic_id = (state.get("final_selection") or {}).get("topic_id")
    shortlist_ids = set(state.get("shortlist_topic_ids", []))
    candidates = [brief_topic(c, c.get("topic_id") in shortlist_ids,
                               c.get("topic_id") == final_topic_id)
                   for c in cand_list]
    shortlist_out = [brief_topic(c, True, c.get("topic_id") == final_topic_id)
                     for c in shortlist]
    # 深评：读 draft.json
    commentary = {"topicId": final_topic_id or "", "title": "", "paragraphs": [],
                 "sources": [], "wordCount": 0, "image": "", "date": date_str}
    draft_path = run_dir / "draft.json"
    if draft_path.exists():
        try:
            drafts = load_json(draft_path)
            if isinstance(drafts, list) and drafts:
                d = drafts[0]
                script = d.get("script", "")
                commentary = {
                    "topicId": d.get("topic_id") or final_topic_id or "",
                    "title": d.get("title", ""),
                    "paragraphs": [p.strip() for p in script.split("\n") if p.strip()],
                    "sources": d.get("sources", []),
                    "wordCount": d.get("word_count", len(script)),
                    "image": d.get("image", "") or "",
                    "date": date_str,
                }
        except SyncError:
            pass

    return {
        "date": date_str,
        "runId": state.get("run_id", ""),
        "stage": state.get("stage", ""),
        "shortlist": shortlist_out,
        "candidates": candidates,
        "commentary": commentary,
        "selectedIds": state.get("selected_ids", []),
        "shortlistTopicIds": state.get("shortlist_topic_ids", []),
        "finalSelection": final,
        # overview 由 content.json 提供（apply_content.py 会重算），
        # 这里保留旧值，避免单独跑 sync_daily 时首页统计丢失。
        "overview": _load_overview(),
        # 页面依赖：context.js 读 workflow.historyCoverage
        "workflow": {
            "historyCoverage": f"历史检索不设时间上限，共 {len(shortlist_out)} 题、"
                               f"{sum(len(t['timeline']) for t in shortlist_out)} 条材料",
            "historyTimeScope": state.get("history_time_scope", "unbounded"),
            "shortfall": state.get("shortfall", 0),
        },
    }


def _load_overview() -> dict:
    """从 content.json 读概览统计（缺失时给空壳，不让页面崩）。"""
    content_path = ROOT / "studio" / "content.json"
    try:
        data = json.loads(content_path.read_text(encoding="utf-8"))
        return data.get("workflow", {}).get("overview", {}) or {}
    except Exception:  # noqa: BLE001 - 概览缺失不应阻断同步
        return {}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="today", help="目标日期 YYYY-MM-DD 或 today")
    ap.add_argument("--check", action="store_true", help="只检查不写入")
    ap.add_argument("--allow-stale", action="store_true", help="允许使用过期 run（仍警告）")
    a = ap.parse_args()

    date_str = today_str() if a.date == "today" else a.date
    today = today_str()

    try:
        run_dir = find_run(date_str)
        wf = build_workflow(run_dir, date_str)
    except SyncError as e:
        print(f"✗ 同步失败：{e}")
        return 2

    stale = date_str != today
    if stale and not a.allow_stale:
        print(f"✗ 拒绝使用过期选题：run 日期 {date_str}，今天是 {today}")
        print(f"  每天必须重新做选题。请执行：")
        print(f"    python3 news_writing_agent.py propose --date {today} --count 20")
        print(f"  若确实要用旧数据，加 --allow-stale。")
        return 3

    print(f"run: {run_dir}")
    print(f"  日期 {wf['date']}｜阶段 {wf['stage']}｜候选 {len(wf['candidates'])}"
          f"｜短名单 {len(wf['shortlist'])}｜深评 {len(wf['commentary']['paragraphs'])} 段")
    if len(wf["shortlist"]) < 5:
        print("  ⓘ 尚未完成 20→5→1 流程：短名单待用户选择，历史材料与深评暂无")
    if stale:
        print(f"  ⚠ 警告：使用的是过期数据（{date_str} ≠ {today}）")

    if a.check:
        print("（--check 模式，未写入）")
        return 0

    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / "workflow.js").write_text(
        "// 由 studio/sync_daily.py 从 writing-output 真实产出生成，请勿手工编辑\n"
        "module.exports = " + json.dumps(wf, ensure_ascii=False, separators=(",", ":")) + ";\n",
        encoding="utf-8")
    print(f"✓ 已写入 {DATA / 'workflow.js'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
