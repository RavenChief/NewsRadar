"""把审核通过的 AI 草稿发布为独立简报产物（不动 content.json 真源）。

对应 PRD §7.5（多端发布）/ §9（状态流转）/ FR-E 幂等。
边界（严格遵守用户确认的方案）：
- **只产出独立 AI 简报**：data/ai-brief.js（小程序可读）+ outputs/ai-brief/<date>/brief.json（归档）。
- **不动** content.json / workflow / news.js / hot.js —— 现有人工选题链路与新闻收录完全隔离。
- 幂等键 date+runId：outputs/publish-log.json 已有记录则跳过，重复发布结果一致。
- 只有草稿层整体 approved（三类全通过）才允许发布。

用法：
    python -m newsreader.publish_brief --date 2026-12-09 --run-id RUN
    python -m newsreader.publish_brief --date 2026-12-09 --run-id RUN --dry-run
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from newsreader import drafts  # noqa: E402

DRAFTS_ROOT = ROOT / "outputs" / "drafts"
PUBLISH_LOG = ROOT / "outputs" / "publish-log.json"
DATA_DIR = ROOT / "miniapp" / "data"
ARCHIVE_ROOT = ROOT / "outputs" / "ai-brief"


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def already_published(date: str, run_id: str) -> bool:
    log = _read_json(PUBLISH_LOG)
    return any(
        r.get("date") == date and r.get("runId") == run_id
        for r in log.get("runs", [])
    )


def check_approved(date: str, run_id: str) -> tuple[bool, str]:
    """发布前置校验：三类草稿齐全且整体 approved。"""
    manifest = drafts.manifest(date, run_id, root=DRAFTS_ROOT)
    if not manifest:
        return False, f"未找到草稿运行 {date}/{run_id}"
    if manifest.get("status") != "approved":
        states = {k: (manifest.get("drafts", {}).get(k) or {}).get("decision")
                  for k in drafts.KINDS}
        return False, f"草稿未整体通过：{states}"
    missing = [k for k in drafts.KINDS if not (manifest.get("drafts", {}).get(k) or {}).get("file")]
    if missing:
        return False, f"缺少草稿：{missing}"
    return True, "ok"


def build_brief(date: str, run_id: str) -> dict[str, Any]:
    payloads = drafts.approved_payloads(date, run_id, root=DRAFTS_ROOT)
    brief = payloads.get("brief") or {}
    topic = payloads.get("topic") or {}
    deep = payloads.get("deep") or {}
    return {
        "date": date,
        "runId": run_id,
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "headline": brief.get("headline", ""),
        "watch": brief.get("watch", ""),
        "items": brief.get("items", []),
        "topic": {
            "shortlist": topic.get("shortlist", []),
            "selected": topic.get("selected", ""),
            "rationale": topic.get("rationale", ""),
        },
        "deep": {
            "title": deep.get("title", ""),
            "thesis": deep.get("thesis", ""),
            "points": deep.get("points", []),
            "facts": deep.get("facts", []),
        },
    }


def publish(date: str, run_id: str, *, dry_run: bool = False) -> dict[str, Any]:
    if already_published(date, run_id):
        return {"ok": True, "skipped": True, "reason": "date+runId 已发布（幂等）",
                "date": date, "runId": run_id}
    ok, reason = check_approved(date, run_id)
    if not ok:
        return {"ok": False, "reason": reason, "date": date, "runId": run_id}

    built = build_brief(date, run_id)
    js_text = ("// 由 studio/../newsreader/publish_brief.py 从审核通过的草稿生成，请勿手工编辑\n"
               "module.exports = " + json.dumps(built, ensure_ascii=False, separators=(",", ":")) + ";\n")
    archive_text = json.dumps(built, ensure_ascii=False, indent=2) + "\n"

    if dry_run:
        return {"ok": True, "dryRun": True, "date": date, "runId": run_id,
                "jsBytes": len(js_text.encode("utf-8")),
                "targets": [str(DATA_DIR / "ai-brief.js"),
                            str(ARCHIVE_ROOT / date / "brief.json")]}

    # 1) 写小程序可读数据层
    _atomic_write(DATA_DIR / "ai-brief.js", js_text)
    # 2) 写归档
    _atomic_write(ARCHIVE_ROOT / date / "brief.json", archive_text)
    # 3) 记幂等日志（最后写，确保前两步成功）
    log = _read_json(PUBLISH_LOG)
    log.setdefault("runs", []).append({
        "date": date,
        "runId": run_id,
        "publishedAt": datetime.now(timezone.utc).isoformat(),
        "targets": ["data/ai-brief.js", f"outputs/ai-brief/{date}/brief.json"],
    })
    _atomic_write(PUBLISH_LOG, json.dumps(log, ensure_ascii=False, indent=2) + "\n")
    return {"ok": True, "date": date, "runId": run_id, "published": True}


def _cli() -> None:
    ap = argparse.ArgumentParser(description="发布审核通过的 AI 简报草稿")
    ap.add_argument("--date", required=True)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    print(json.dumps(publish(args.date, args.run_id, dry_run=args.dry_run),
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    _cli()
