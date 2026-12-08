import hashlib
import json
import re
import uuid
from datetime import date as calendar_date
from datetime import datetime, timezone
from pathlib import Path

from writing_agent.store import read_json, write_json_atomic


_REQUIRED_FIELDS = {
    "schema_version",
    "run_id",
    "date",
    "stage",
    "created_at",
    "updated_at",
    "candidate_count",
    "requested_count",
    "shortlist",
    "final_selection",
}

_TRANSITIONS = {
    "initialized": {"proposed"},
    "proposed": {"researched"},
    "researched": {"selected", "image_pending"},
    "selected": {"image_pending", "auditing", "rejected"},
    "image_pending": {"auditing", "rejected"},
    "auditing": {"ready", "needs_human", "rejected"},
    "needs_human": {"auditing", "selected"},
    "rejected": {"selected"},
    "ready": {"auditing", "published"},
    "published": set(),
}


def _validate_date(value):
    if not isinstance(value, str) or re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) is None:
        raise ValueError("日期必须使用 YYYY-MM-DD 格式")
    try:
        calendar_date.fromisoformat(value)
    except ValueError:
        raise ValueError("日期不是有效的日历日期") from None


def _as_utc(now):
    if now is None:
        return datetime.now(timezone.utc)
    if not isinstance(now, datetime):
        raise ValueError("now 必须是 datetime")
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc)


def _timestamp(now):
    return _as_utc(now).isoformat().replace("+00:00", "Z")


def _validate_state(run_dir, state):
    if not isinstance(state, dict):
        raise ValueError("运行状态必须是 JSON 对象")
    missing = _REQUIRED_FIELDS.difference(state)
    if missing:
        raise ValueError(f"运行状态缺少必需字段：{', '.join(sorted(missing))}")
    if type(state["schema_version"]) is not int or state["schema_version"] != 1:
        raise ValueError("运行状态 schema_version 必须为 1")
    if not isinstance(state["run_id"], str) or not state["run_id"]:
        raise ValueError("运行状态 run_id 无效")
    if state["run_id"] != run_dir.name:
        raise ValueError("运行状态 run_id 与运行目录不一致")
    _validate_date(state["date"])
    if state["date"] != run_dir.parent.parent.name:
        raise ValueError("运行状态日期与运行目录不一致")
    if not isinstance(state["stage"], str) or state["stage"] not in _TRANSITIONS:
        raise ValueError("运行状态 stage 无效")
    for field in ("created_at", "updated_at"):
        if not isinstance(state[field], str) or not state[field]:
            raise ValueError(f"运行状态 {field} 无效")
    for field in ("candidate_count", "requested_count"):
        if type(state[field]) is not int or state[field] < 0:
            raise ValueError(f"运行状态 {field} 必须是非负整数")
    if not isinstance(state["shortlist"], list):
        raise ValueError("运行状态 shortlist 必须是列表")


def create_run(root, date, now=None):
    _validate_date(date)
    current = _as_utc(now)
    timestamp = current.isoformat().replace("+00:00", "Z")
    run_id = f"{current.strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:8]}"
    run_dir = Path(root) / "writing-output" / date / "runs" / run_id
    state = {
        "schema_version": 1,
        "run_id": run_id,
        "date": date,
        "stage": "initialized",
        "created_at": timestamp,
        "updated_at": timestamp,
        "candidate_count": 0,
        "requested_count": 20,
        "shortlist": [],
        "final_selection": None,
    }
    write_json_atomic(run_dir / "state.json", state)
    return run_dir, state


def load_state(run_dir):
    run_dir = Path(run_dir)
    state = read_json(run_dir / "state.json")
    _validate_state(run_dir, state)
    return state


def save_state(run_dir, state, now=None):
    run_dir = Path(run_dir)
    state["updated_at"] = _timestamp(now)
    _validate_state(run_dir, state)
    write_json_atomic(run_dir / "state.json", state)


def transition(run_dir, state, to_stage, now=None):
    run_dir = Path(run_dir)
    _validate_state(run_dir, state)
    source = state["stage"]
    if to_stage not in _TRANSITIONS[source]:
        raise ValueError(f"非法状态迁移：{source} → {to_stage}")
    state["stage"] = to_stage
    save_state(run_dir, state, now=now)
    return state


def parse_selection(value, upper, expected_count, label="选择"):
    if isinstance(value, str):
        tokens = value.split(",")
        selections = []
        for token in tokens:
            token = token.strip()
            if re.fullmatch(r"[+-]?[0-9]+", token) is None:
                raise ValueError(f"{label}必须是逗号分隔的整数")
            selections.append(int(token))
    elif isinstance(value, list):
        if any(type(item) is not int for item in value):
            raise ValueError(f"{label}列表必须只包含整数")
        selections = list(value)
    else:
        raise ValueError(f"{label}格式无效，应为逗号分隔的整数或整数列表")

    if len(selections) != expected_count:
        raise ValueError(f"{label}数量必须恰好为 {expected_count} 个")
    if len(set(selections)) != len(selections):
        raise ValueError(f"{label}不能包含重复序号")
    if any(item < 1 or item > upper for item in selections):
        raise ValueError(f"{label}序号必须介于 1 到 {upper}")
    return selections


def sha256_json(value):
    normalized = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def verify_snapshots(run_dir, state, require_history=False):
    run_dir = Path(run_dir)
    input_hashes = state.get("input_sha256")
    required_inputs = {"clusters-hybrid.json", "daily-digest-zh.json"}
    if (
        not isinstance(input_hashes, dict)
        or not required_inputs.issubset(input_hashes)
        or not set(input_hashes).issubset(
            required_inputs | {"clusters-hybrid-diff.json", "summary-zh.json"}
        )
    ):
        raise ValueError("输入快照哈希缺失或结构无效")
    for name, expected in input_hashes.items():
        actual = sha256_json(read_json(run_dir / "inputs" / name))
        if actual != expected:
            raise ValueError(f"输入快照哈希不一致：{name}")

    snapshots = [("candidates_sha256", "candidates.json", "候选")]
    if require_history or "history_sha256" in state:
        snapshots.append(("history_sha256", "history.json", "历史"))
    for field, name, label in snapshots:
        expected = state.get(field)
        if not isinstance(expected, str) or not expected:
            raise ValueError(f"{label}快照哈希缺失")
        actual = sha256_json(read_json(run_dir / name))
        if actual != expected:
            raise ValueError(f"{label}快照哈希不一致")


def snapshot_inputs(root, run_dir):
    root = Path(root)
    run_dir = Path(run_dir)
    names = ["clusters-hybrid.json", "daily-digest-zh.json"]
    optional_names = ["clusters-hybrid-diff.json", "summary-zh.json"]
    values = {name: read_json(root / name) for name in names}
    for optional_name in optional_names:
        if (root / optional_name).exists():
            names.append(optional_name)
            values[optional_name] = read_json(root / optional_name)

    hashes = {}
    for name in names:
        value = values[name]
        write_json_atomic(run_dir / "inputs" / name, value)
        hashes[name] = sha256_json(value)
    return hashes
