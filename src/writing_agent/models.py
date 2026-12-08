REQUIRED_FIELDS = (
    "topic_id",
    "title",
    "selection_reason",
    "reader_interest",
    "china_relevance",
    "image",
    "facts",
    "allegations",
    "current_state",
    "actors",
    "reader_impact",
    "unknowns",
    "observation_signals",
    "scenarios",
    "humor_candidates",
    "source_catalog",
)

FACT_STATUSES = {"reported", "official", "corroborated"}


def _reference_errors(
    entries,
    sources,
    *,
    missing_source,
    unknown_source,
    missing_attribution=None,
    text_label=None,
):
    errors = []
    for entry in entries:
        if not isinstance(entry, dict):
            errors.append("证据条目必须为对象")
            continue
        if text_label and (
            not isinstance(entry.get("text"), str) or not entry["text"].strip()
        ):
            errors.append(f"{text_label}文本必须为非空字符串")
        if missing_attribution and not entry.get("attribution"):
            errors.append(missing_attribution)
        source_ids = entry.get("source_ids")
        if source_ids is not None and not isinstance(source_ids, list):
            errors.append("来源编号必须是非空字符串数组")
            source_ids = []
        if isinstance(source_ids, list) and any(
            not isinstance(source_id, str) or not source_id.strip()
            for source_id in source_ids
        ):
            errors.append("来源编号必须是非空字符串数组")
        if not source_ids:
            errors.append(missing_source)
        if isinstance(source_ids, list) and any(
            not isinstance(source_id, str) or source_id not in sources
            for source_id in source_ids
        ):
            errors.append(unknown_source)
    return errors


def validate_brief(brief) -> list[str]:
    for field in REQUIRED_FIELDS:
        if field not in brief:
            return [f"缺少字段 {field}"]

    errors = []
    sources = {}
    for source in brief["source_catalog"]:
        if "id" not in source:
            errors.append("来源目录条目缺少 id")
            continue
        sources[source["id"]] = source
    if not brief["source_catalog"]:
        errors.append("来源目录为空")

    image = brief["image"]
    if not image.get("verified"):
        errors.append("图片未通过下载和格式校验")
    if not image.get("visual_verified"):
        errors.append("图片实际内容未确认")
    if not image.get("description"):
        errors.append("图片缺少内容描述")

    for fact in brief["facts"]:
        status = fact.get("status")
        if status not in FACT_STATUSES:
            errors.append("事实状态无效")
        errors.extend(
            _reference_errors(
                [fact],
                sources,
                missing_source="事实缺少来源",
                unknown_source="事实引用了不存在的来源编号",
                text_label="事实",
            )
        )
        if status == "corroborated":
            media_names = {
                sources[source_id].get("source", "")
                for source_id in fact.get("source_ids") or []
                if source_id in sources
            }
            media_names.discard("")
            if len(media_names) < 2:
                errors.append("corroborated 需要两个独立来源")

    errors.extend(
        _reference_errors(
            brief["allegations"],
            sources,
            missing_attribution="指控缺少归属",
            missing_source="指控缺少来源",
            unknown_source="指控引用了不存在的来源编号",
            text_label="指控",
        )
    )

    errors.extend(
        _reference_errors(
            brief["actors"],
            sources,
            missing_source="相关方缺少来源",
            unknown_source="相关方引用了不存在的来源编号",
        )
    )

    scenarios = brief["scenarios"]
    for name in ("best", "worst"):
        scenario = scenarios.get(name, {})
        if not scenario.get("outcome") or not scenario.get("triggers"):
            errors.append(f"{name} 情景缺少结果或触发条件")

    return errors
