"""审核台 API 适配层：把 newsreader.drafts 暴露给后台 HTTP 服务。

独立成模块是为了让 server.py 保持薄路由，审核逻辑集中在草稿层（drafts.py）。
所有写操作都只落在草稿层，绝不触碰 content.json 真源。
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

STUDIO = Path(__file__).resolve().parent
ROOT = STUDIO.parent.parent  # studio → miniapp → 项目根
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from newsreader import drafts  # noqa: E402

DRAFTS_ROOT = ROOT / "outputs" / "drafts"


def list_runs(date: str) -> list[dict[str, Any]]:
    """列出某日所有草稿运行及三类草稿数量、审核状态。"""
    runs = drafts.list_runs(date, root=DRAFTS_ROOT)
    out = []
    for m in runs:
        kinds = {}
        for kind in drafts.KINDS:
            state = m.get("drafts", {}).get(kind) or {}
            if state:
                kinds[kind] = {
                    "ready": True,
                    "decision": state.get("decision", "pending"),
                }
            else:
                kinds[kind] = {"ready": False, "decision": None}
        out.append({
            "date": m.get("date"),
            "runId": m.get("runId"),
            "status": m.get("status", "pending"),
            "createdAt": m.get("createdAt"),
            "kinds": kinds,
        })
    return out


def latest_run(date: str) -> str | None:
    runs = drafts.list_runs(date, root=DRAFTS_ROOT)
    return runs[-1].get("runId") if runs else None


def get_draft(date: str, run_id: str, kind: str) -> dict[str, Any]:
    return drafts.get(date, run_id, kind, root=DRAFTS_ROOT)


def get_manifest(date: str, run_id: str) -> dict[str, Any]:
    return drafts.manifest(date, run_id, root=DRAFTS_ROOT)


def patch(date: str, run_id: str, kind: str, field: str, value: Any) -> dict[str, Any]:
    return drafts.patch(date, run_id, kind, field, value, root=DRAFTS_ROOT)


def review(date: str, run_id: str, kind: str, decision: str, note: str = "") -> dict[str, Any]:
    return drafts.review(date, run_id, kind, decision, root=DRAFTS_ROOT, note=note)


def approved(date: str, run_id: str) -> dict[str, Any]:
    """返回已通过草稿（供发布链路），不触发发布。"""
    return drafts.approved_payloads(date, run_id, root=DRAFTS_ROOT)


def publish(date: str, run_id: str, *, dry_run: bool = False) -> dict[str, Any]:
    """发布审核通过的草稿为独立简报产物（不动 content.json 真源）。"""
    from newsreader import publish_brief

    publish_brief.DRAFTS_ROOT = DRAFTS_ROOT
    return publish_brief.publish(date, run_id, dry_run=dry_run)
