import hashlib
import shutil
from pathlib import Path

from writing_agent.audit import rules_sha256
from writing_agent.pipeline import RULE_SKILLS
from writing_agent.run_state import (
    load_state,
    sha256_json,
    transition,
    verify_snapshots,
)
from writing_agent.store import read_json, write_json_atomic


def _text_hash(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _current_rule_hashes():
    package = Path(__file__).parent
    charter = (package / "charter" / "author-charter.md").read_text(encoding="utf-8")
    return {
        "charter_sha256": _text_hash(charter),
        "audit_rules_sha256": rules_sha256(),
        "skill_sha256": {
            name: _text_hash(
                (package / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
            )
            for name in RULE_SKILLS
        },
    }


def _validate_selection(records, state, candidates_payload, history):
    if (
        state.get("requested_count") != 20
        or candidates_payload.get("requested_count") != 20
    ):
        raise ValueError("发布必须来自恰好请求 20 题的候选流程")
    shortlist = state.get("shortlist")
    if (
        not isinstance(shortlist, list)
        or len(shortlist) != 5
        or len(set(shortlist)) != 5
        or any(type(index) is not int for index in shortlist)
    ):
        raise ValueError("发布短名单不完整")
    final = state.get("final_selection")
    if not isinstance(final, dict):
        raise ValueError("缺少唯一最终选择")
    topic_id = records[0].get("topic_id")
    if final.get("topic_id") != topic_id:
        raise ValueError("最终选择与草稿不一致")
    shortlist_index = final.get("shortlist_index")
    candidate_index = final.get("candidate_index")
    if (
        type(shortlist_index) is not int
        or not 1 <= shortlist_index <= 5
        or type(candidate_index) is not int
        or shortlist[shortlist_index - 1] != candidate_index
    ):
        raise ValueError("最终选择不属于本次短名单")

    candidates = candidates_payload.get("candidates") or []
    if (
        len(candidates) != state.get("candidate_count")
        or not 1 <= candidate_index <= len(candidates)
        or candidates[candidate_index - 1].get("topic_id") != topic_id
    ):
        raise ValueError("候选快照与最终选择不一致")
    shortlist_topic_ids = [
        candidates[index - 1].get("topic_id")
        if type(index) is int and 1 <= index <= len(candidates)
        else None
        for index in shortlist
    ]
    if None in shortlist_topic_ids or len(set(shortlist_topic_ids)) != 5:
        raise ValueError("候选短名单索引无效")
    if state.get("shortlist_topic_ids") != shortlist_topic_ids:
        raise ValueError("运行状态与候选短名单不一致")
    history_topics = history.get("topics")
    if not isinstance(history_topics, list) or [
        topic.get("topic_id") for topic in history_topics
    ] != shortlist_topic_ids:
        raise ValueError("历史核查快照与短名单不一致")


def _validate_publishable(records, audit, state, candidates_payload, history, root):
    if state.get("stage") != "ready":
        raise ValueError("运行状态不是 ready，不能发布")
    if len(records) != 1:
        raise ValueError("新流程每次运行只能发布最终一篇")
    _validate_selection(records, state, candidates_payload, history)
    if (
        audit.get("all_passed") is not True
        or audit.get("batch_complete") is not True
    ):
        raise ValueError("审校未全部通过")

    topic_id = records[0].get("topic_id")
    items = audit.get("items") or {}
    if not topic_id or set(items) != {topic_id}:
        raise ValueError("草稿与审校记录不对应")
    item = items[topic_id]
    if any(
        field not in item
        for field in (
            "raw_audit",
            "factual_verdict",
            "raw_review",
            "review_verdict",
        )
    ):
        raise ValueError("原始审校与 verdict 留痕不完整")
    if not isinstance(item["raw_audit"], dict) or not isinstance(
        item["raw_review"], dict
    ):
        raise ValueError("原始审校留痕无效")
    if (
        (item.get("factual") or {}).get("pass") is not True
        or (item.get("factual") or {}).get("issues")
        or (item.get("review") or {}).get("pass") is not True
        or (item.get("review") or {}).get("issues")
        or item.get("style_issues")
    ):
        raise ValueError("审校未全部通过")

    record = records[0]
    if not isinstance(record.get("script"), str) or not record["script"].strip():
        raise ValueError("草稿正文必须为非空字符串")
    if type(record.get("word_count")) is not int or record["word_count"] != len(
        record["script"]
    ):
        raise ValueError("草稿字数与正文不一致")
    candidate_index = state["final_selection"]["candidate_index"]
    selected_candidate = candidates_payload["candidates"][candidate_index - 1]
    if not isinstance(record.get("sources"), list) or record["sources"] != selected_candidate.get(
        "sources"
    ):
        raise ValueError("草稿来源与最终候选快照不一致")
    brief = item.get("brief")
    if not isinstance(brief, dict):
        raise ValueError("审校 brief 无效")
    expected = {
        "script_sha256": _text_hash(record.get("script") or ""),
        "title_sha256": _text_hash(record.get("title") or ""),
        "brief_sha256": sha256_json(brief),
        **_current_rule_hashes(),
    }
    for field, expected_hash in expected.items():
        if item.get(field) != expected_hash:
            label = "作者章程" if field == "charter_sha256" else field
            raise ValueError(f"{label} 哈希与当前版本不一致")
    if brief.get("topic_id") != topic_id or brief.get("title") != record.get("title"):
        raise ValueError("brief 与最终草稿不一致")
    if brief.get("image") != record.get("image"):
        raise ValueError("真图记录与审校 brief 不一致")

    image = record.get("image") or {}
    if image.get("verified") is not True or image.get("visual_verified") is not True:
        raise ValueError("真图审校未全部通过")
    if not isinstance(image.get("description"), str) or not image["description"].strip():
        raise ValueError("真图缺少人工内容描述")
    local_path = image.get("local_path")
    if not isinstance(local_path, str) or not local_path:
        raise ValueError("真图缺少本地文件")
    source = Path(local_path)
    if not source.is_absolute():
        source = root / source
    data = source.read_bytes()
    if not isinstance(image.get("sha256"), str) or hashlib.sha256(
        data
    ).hexdigest() != image["sha256"]:
        raise ValueError("图片文件哈希与人工审核记录不一致")


def publish(draft_dir, approved_by_user, builder, root=Path(".")):
    if approved_by_user is not True:
        raise PermissionError("缺少用户明确批准：请提供 --approved-by-user")

    draft_dir = Path(draft_dir)
    root = Path(root)
    state = load_state(draft_dir)
    verify_snapshots(draft_dir, state, require_history=True)
    records = read_json(draft_dir / "draft.json")
    audit = read_json(draft_dir / "audit.json")
    candidates_payload = read_json(draft_dir / "candidates.json")
    history = read_json(draft_dir / "history.json")
    _validate_publishable(records, audit, state, candidates_payload, history, root)

    target = root / "script-draft.json"
    existed = target.exists()
    previous = target.read_bytes() if existed else None
    daily_dir = root / f"news-daily-{state['date']}"
    image_dir = daily_dir / "images"
    daily_html = daily_dir / f"news-daily-{state['date']}.html"
    daily_existed = daily_html.exists()
    daily_previous = daily_html.read_bytes() if daily_existed else None
    image_backups = []
    audit_path = draft_dir / "audit.json"
    state_path = draft_dir / "state.json"
    audit_previous = audit_path.read_bytes()
    state_previous = state_path.read_bytes()
    try:
        image_dir.mkdir(parents=True, exist_ok=True)
        for index, record in enumerate(records, start=1):
            image = record["image"]
            source = Path(image["local_path"])
            if not source.is_absolute():
                source = root / source
            destination = image_dir / f"agent-topic-{index}{source.suffix.lower()}"
            image_existed = destination.exists()
            image_previous = destination.read_bytes() if image_existed else None
            image_backups.append((destination, image_existed, image_previous))
            shutil.copyfile(source, destination)
            image["local_path"] = f"images/{destination.name}"

        write_json_atomic(target, records)
        builder(root)
        transition(draft_dir, state, "published")
        audit["approved_by_user"] = True
        write_json_atomic(audit_path, audit)
    except BaseException:
        if existed:
            target.write_bytes(previous)
        else:
            target.unlink(missing_ok=True)
        for destination, image_existed, image_previous in reversed(image_backups):
            if image_existed:
                destination.write_bytes(image_previous)
            else:
                destination.unlink(missing_ok=True)
        if daily_existed:
            daily_html.write_bytes(daily_previous)
        else:
            daily_html.unlink(missing_ok=True)
        audit_path.write_bytes(audit_previous)
        state_path.write_bytes(state_previous)
        raise
    return 0
