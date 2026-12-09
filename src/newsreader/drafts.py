"""审核前草稿层：AI 梳理流水线与 content.json 真源之间的隔离层。

设计约定（对应 PRD §4.3 / §7.4 / §9）：
- 草稿层与真源物理隔离：数据落在 outputs/drafts/，**绝不写 content.json**。
- 三类草稿：brief（当日简报）/ topic（选题，20→5→1）/ deep（深度评论）。
- 幂等键 date+runId：同一 runId 重复生成覆盖同一份，不产生新文件。
- 审核状态：pending / approved / rejected；只有 approved 才允许进入发布链路。
- 字段级 diff：每次审核改动记录 {field, old, new}，供反馈看板与版本追溯。

用法：
    python -m newsreader.drafts init   --date 2026-12-09
    python -m newsreader.drafts put    --date 2026-12-09 --run-id RUN --kind brief --file draft.json
    python -m newsreader.drafts list   --date 2026-12-09
    python -m newsreader.drafts get    --date 2026-12-09 --run-id RUN --kind brief
    python -m newsreader.drafts review --date 2026-12-09 --run-id RUN --kind brief --decision approve
    python -m newsreader.drafts patch  --date 2026-12-09 --run-id RUN --kind brief --field title --value "新标题"
"""
from __future__ import annotations

import argparse
import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

KINDS = ("brief", "topic", "deep")
DECISIONS = ("pending", "approved", "rejected")
DEFAULT_ROOT = Path("outputs/drafts")


def draft_dir(root: Path | str = DEFAULT_ROOT) -> Path:
    return Path(root)


def _paths(date: str, run_id: str, root: Path | str = DEFAULT_ROOT):
    d = draft_dir(root) / date / run_id
    return d, d / "manifest.json"


def new_run_id(now: datetime | None = None) -> str:
    """生成 runId：UTC 时间戳 + 短随机，与现有 workflow.runId 风格一致。"""
    now = now or datetime.now(timezone.utc)
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    return f"{stamp}-{uuid.uuid4().hex[:6]}"


def _read(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)  # 原子写，避免定时任务中途失败留下半截文件


def _validate_date(date: str) -> str:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
        raise ValueError(f"date 必须为 YYYY-MM-DD，收到：{date}")
    return date


def _validate_kind(kind: str) -> str:
    if kind not in KINDS:
        raise ValueError(f"kind 必须是 {KINDS} 之一，收到：{kind}")
    return kind


def init(date: str, *, run_id: str | None = None, root: Path | str = DEFAULT_ROOT) -> dict[str, Any]:
    """初始化一次运行的草稿清单；已存在则原样返回（幂等）。"""
    _validate_date(date)
    run_id = run_id or new_run_id()
    d, manifest = _paths(date, run_id, root)
    data = _read(manifest)
    if not data:
        data = {
            "date": date,
            "runId": run_id,
            "createdAt": datetime.now(timezone.utc).isoformat(),
            "status": "pending",
            "drafts": {k: None for k in KINDS},
            "reviews": [],
        }
        _write(manifest, data)
    return data


def put(
    date: str,
    run_id: str,
    kind: str,
    payload: dict[str, Any],
    *,
    root: Path | str = DEFAULT_ROOT,
) -> dict[str, Any]:
    """写入某类草稿；覆盖同一 (date, runId, kind)，不污染真源。"""
    _validate_date(date)
    _validate_kind(kind)
    manifest_data = init(date, run_id=run_id, root=root)
    d, manifest = _paths(date, run_id, root)
    draft_file = d / f"{kind}.json"
    _write(draft_file, payload)
    manifest_data["drafts"][kind] = {
        "file": f"{kind}.json",
        "updatedAt": datetime.now(timezone.utc).isoformat(),
    }
    _write(manifest, manifest_data)
    return payload


def get(date: str, run_id: str, kind: str, *, root: Path | str = DEFAULT_ROOT) -> dict[str, Any]:
    _validate_date(date)
    _validate_kind(kind)
    d, _ = _paths(date, run_id, root)
    return _read(d / f"{kind}.json")


def manifest(date: str, run_id: str, *, root: Path | str = DEFAULT_ROOT) -> dict[str, Any]:
    _, path = _paths(date, run_id, root)
    return _read(path)


def list_runs(date: str, *, root: Path | str = DEFAULT_ROOT) -> list[dict[str, Any]]:
    _validate_date(date)
    d = draft_dir(root) / date
    if not d.is_dir():
        return []
    out = []
    for run_dir in sorted(d.iterdir()):
        m = _read(run_dir / "manifest.json")
        if m:
            out.append(m)
    return out


def _load_all(date: str, run_id: str, root: Path | str) -> tuple[dict, dict]:
    m = manifest(date, run_id, root=root)
    if not m:
        raise FileNotFoundError(f"未找到草稿运行：{date}/{run_id}")
    return m, m.get("drafts", {})


def patch(
    date: str,
    run_id: str,
    kind: str,
    field: str,
    value: Any,
    *,
    root: Path | str = DEFAULT_ROOT,
    editor: str = "human",
) -> dict[str, Any]:
    """字段级修改草稿，并记录原值/新值 diff。"""
    _validate_kind(kind)
    m, _ = _load_all(date, run_id, root)
    d, manifest = _paths(date, run_id, root)
    draft_file = d / f"{kind}.json"
    content = _read(draft_file)
    old = content.get(field)
    content[field] = value
    _write(draft_file, content)
    m.setdefault("reviews", []).append({
        "at": datetime.now(timezone.utc).isoformat(),
        "editor": editor,
        "kind": kind,
        "action": "patch",
        "diff": {"field": field, "old": old, "new": value},
    })
    _write(manifest, m)
    return content


def review(
    date: str,
    run_id: str,
    kind: str,
    decision: str,
    *,
    root: Path | str = DEFAULT_ROOT,
    editor: str = "human",
    note: str = "",
) -> dict[str, Any]:
    """对某类草稿做通过/驳回，记录审核动作。"""
    _validate_kind(kind)
    if decision not in ("approved", "rejected"):
        raise ValueError(f"decision 必须是 approved / rejected，收到：{decision}")
    m, _ = _load_all(date, run_id, root)
    _, manifest = _paths(date, run_id, root)
    m.setdefault("reviews", []).append({
        "at": datetime.now(timezone.utc).isoformat(),
        "editor": editor,
        "kind": kind,
        "action": decision,
        "note": note,
    })
    draft_state = m["drafts"].setdefault(kind, {})
    draft_state["decision"] = decision
    # 整批状态：三类草稿全部 approved 才置 overall=approved
    states = [m["drafts"].get(k, {}).get("decision") for k in KINDS if m["drafts"].get(k)]
    m["status"] = "approved" if states and all(s == "approved" for s in states) else "pending"
    _write(manifest, m)
    return m


def approved_payloads(date: str, run_id: str, *, root: Path | str = DEFAULT_ROOT) -> dict[str, Any]:
    """供发布链路读取：只返回 approved 的草稿内容。"""
    m, _ = _load_all(date, run_id, root)
    out: dict[str, Any] = {}
    for kind in KINDS:
        state = m["drafts"].get(kind) or {}
        if state.get("decision") == "approved":
            out[kind] = get(date, run_id, kind, root=root)
    return out


def _cli() -> None:
    ap = argparse.ArgumentParser(description="审核前草稿层管理")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--date", required=True)
        p.add_argument("--run-id", required=True)
        p.add_argument("--root", default=str(DEFAULT_ROOT))

    p_init = sub.add_parser("init")
    p_init.add_argument("--date", required=True)
    p_init.add_argument("--run-id", default=None)
    p_init.add_argument("--root", default=str(DEFAULT_ROOT))

    p_put = sub.add_parser("put")
    common(p_put)
    p_put.add_argument("--kind", required=True)
    p_put.add_argument("--file", required=True, help="草稿 JSON 文件路径")

    p_list = sub.add_parser("list")
    p_list.add_argument("--date", required=True)
    p_list.add_argument("--root", default=str(DEFAULT_ROOT))

    p_get = sub.add_parser("get")
    common(p_get)
    p_get.add_argument("--kind", required=True)

    p_review = sub.add_parser("review")
    common(p_review)
    p_review.add_argument("--kind", required=True)
    p_review.add_argument("--decision", required=True)
    p_review.add_argument("--note", default="")

    p_patch = sub.add_parser("patch")
    common(p_patch)
    p_patch.add_argument("--kind", required=True)
    p_patch.add_argument("--field", required=True)
    p_patch.add_argument("--value", required=True)

    args = ap.parse_args()
    if args.cmd == "init":
        result = init(args.date, run_id=args.run_id, root=args.root)
    elif args.cmd == "put":
        payload = json.loads(Path(args.file).read_text(encoding="utf-8"))
        result = put(args.date, args.run_id, args.kind, payload, root=args.root)
    elif args.cmd == "list":
        result = list_runs(args.date, root=args.root)
    elif args.cmd == "get":
        result = get(args.date, args.run_id, args.kind, root=args.root)
    elif args.cmd == "review":
        result = review(args.date, args.run_id, args.kind, args.decision, root=args.root, note=args.note)
    elif args.cmd == "patch":
        result = patch(args.date, args.run_id, args.kind, args.field, args.value, root=args.root)
    else:  # pragma: no cover
        ap.error("未知命令")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    _cli()
