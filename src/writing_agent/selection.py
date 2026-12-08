import copy
import re

from writing_agent.editorial_value import assess, meaningful_number
from writing_agent.sources import cluster_to_item, source_quality_errors


DIGEST_FIELDS = (
    "body",
    "body_status",
    "summary",
    "summary_zh",
    "title_zh",
    "published",
    "time",
)
CHINA_SIGNALS = (
    "中国",
    "中美",
    "华为",
    "比亚迪",
    "台湾",
    "台积电",
    "香港",
    "国产",
    "出口管制",
    "关税",
    "贸易战",
    "供应链",
    "人民币",
)
READER_IMPACT_SIGNALS = (
    "芯片",
    "AI",
    "人工智能",
    "机器人",
    "自动驾驶",
    "电动车",
    "新能源",
    "房价",
    "股市",
    "消费",
    "就业",
    "裁员",
    "降薪",
    "iPhone",
    "苹果",
    "特斯拉",
    "谷歌",
    "微软",
    "英伟达",
    "OpenAI",
    "ChatGPT",
)
CONFLICT_SIGNALS = (
    "争议",
    "冲突",
    "指控",
    "被捕",
    "起诉",
    "判决",
    "罚款",
    "赔偿",
    "辞职",
    "裁员",
    "禁令",
    "制裁",
    "丑闻",
    "调查",
    "暴涨",
    "暴跌",
    "破产",
    "纠纷",
)
PERSON_SIGNALS = (
    "CEO",
    "创始人",
    "董事长",
    "总裁",
    "马斯克",
    "黄仁勋",
    "巴菲特",
    "特朗普",
    "库克",
)


def _matching_signals(text, signals):
    return [signal for signal in signals if signal in text]


def _editorial_assessment(item, source_count, in_diff):
    text = (item.get("title_zh") or item.get("title") or "") + (
        item.get("summary_zh") or ""
    )
    score = 0
    reasons = []

    china = _matching_signals(text, CHINA_SIGNALS)
    if china:
        score += 6
        reasons.append(f"中国读者相关性（{'、'.join(china[:3])}） +6")
    impact = _matching_signals(text, READER_IMPACT_SIGNALS)
    if impact:
        score += 3
        reasons.append(f"普通读者影响（{'、'.join(impact[:3])}） +3")

    conflict = _matching_signals(text, CONFLICT_SIGNALS)
    if conflict:
        points = min(4, 2 * len(conflict))
        score += points
        reasons.append(f"冲突/争议（{'、'.join(conflict[:3])}） +{points}")

    people = _matching_signals(text, PERSON_SIGNALS)
    if re.search(r"\b[A-Z][a-z]+\s+[A-Z][a-z]+\b", text):
        people.append("英文人物姓名")
    if people:
        score += 2
        reasons.append(f"人物信号（{'、'.join(people[:3])}） +2")

    # 数字信号收紧：只认金额 / 比例 / 人数 / 百分比这类有新闻意义的量。
    # 原实现是 `re.search(r"\d", text)` —— 任意数字都 +2，
    # 于是「2026最佳取暖器Top 8」「11月30日-12月6日」这类也拿到数字分。
    if meaningful_number(text):
        score += 2
        reasons.append("数字信号（金额/比例/人数） +2")

    source_points = min(12, max(0, source_count - 1) * 4)
    score += source_points
    source_reason = f"{source_count} 个独立来源"
    if source_points:
        source_reason += f" +{source_points}"
    reasons.append(source_reason)

    # 正文充分性：不再按长度无脑加分。
    # 产品说明 / 评测文天然 1800 字，硬新闻可能只有 600 字，
    # 长度与新闻价值并不正相关。改为：达到门槛即不再加分，
    # 只有「事件性词汇」才说明这是一条真新闻。
    body_length = len(" ".join((item.get("body") or "").split()))
    if body_length >= 2000:
        reasons.append(f"正文充分（约 {body_length} 字）")
    elif body_length >= 1000:
        reasons.append(f"正文较充分（约 {body_length} 字）")
    else:
        reasons.append(f"正文偏短（约 {body_length} 字）")

    # 多源差异只作轻微排序信号 —— 产品需求明确要求它「不作为候选池硬限制」，
    # 差异分析用于提示编辑，不该压倒其他因素（见 test_selection 的契约测试）。
    if in_diff and source_count > 1:
        score += 1
        reasons.append("多源差异 +1")

    # 低新闻价值内容扣分：榜单 / 评测 / 教程 / 产品说明 / 促销 / 活动预告
    value = assess(
        item.get("title_zh") or item.get("title") or "",
        item.get("summary_zh") or "",
        item.get("body") or "",
    )
    if value.penalty:
        score -= value.penalty
        reasons.extend(value.reasons)

    return score, "；".join(reasons)


def _excluded(cluster, reasons):
    titles = cluster.get("titles") or []
    first = titles[0] if titles else {}
    return {
        "topic_id": cluster.get("topic_id") or "",
        "title": first.get("title_zh") or first.get("title") or "",
        "reasons": reasons,
    }


def _picker_topic_id(selection, ranked_ids):
    if isinstance(selection, dict):
        return selection.get("topic_id")
    if isinstance(selection, str):
        return selection
    if isinstance(selection, int) and not isinstance(selection, bool):
        if 0 <= selection < len(ranked_ids):
            return ranked_ids[selection]
    return None


def build_candidates(clusters, digest, picker, count=20, diff_clusters=None, summary_map=None):
    clusters = copy.deepcopy(clusters)
    digest = copy.deepcopy(digest)
    diff_clusters = copy.deepcopy(diff_clusters or [])
    requested_count = max(0, int(count))

    digest_by_url = {
        entry.get("url"): entry
        for entry in digest
        if entry.get("url")
    }
    diff_topic_ids = {
        cluster.get("topic_id")
        for cluster in diff_clusters
        if cluster.get("topic_id")
    }
    diff_urls = {
        title.get("url")
        for cluster in diff_clusters
        for title in (cluster.get("titles") or [])
        if title.get("url")
    }

    ranked = []
    excluded = []
    for cluster in clusters:
        for title in cluster.get("titles") or []:
            entry = digest_by_url.get(title.get("url"))
            if not entry:
                continue
            for field in DIGEST_FIELDS:
                if field in entry:
                    title[field] = copy.deepcopy(entry[field])
            if summary_map and not title.get("summary_zh"):
                mapped = summary_map.get(title.get("url"))
                if mapped:
                    title["summary_zh"] = mapped

        if not cluster.get("titles"):
            excluded.append(_excluded(cluster, ["候选缺少标题"]))
            continue
        try:
            item = cluster_to_item(cluster)
        except ValueError as error:
            excluded.append(_excluded(cluster, [str(error)]))
            continue

        quality_errors = source_quality_errors(item)
        if quality_errors:
            excluded.append(
                {
                    "topic_id": item["topic_id"],
                    "title": item["title"],
                    "reasons": quality_errors,
                }
            )
            continue

        # 标题结构性缺陷直接排除：代词开头（翻译缺主语）或被截断的标题
        # 无法作为选题使用 —— 读者看到「它还支持…」根本不知道在说什么。
        value = assess(
            item.get("title_zh") or item.get("title") or "",
            item.get("summary_zh") or "",
            item.get("body") or "",
        )
        if value.hard_exclude:
            excluded.append(
                {
                    "topic_id": item["topic_id"],
                    "title": item["title"],
                    "reasons": [value.hard_exclude],
                }
            )
            continue

        sources = item.get("sources") or []
        source_count = len({source for source in sources if source})
        urls = {title.get("url") for title in item["titles"] if title.get("url")}
        in_diff = item["topic_id"] in diff_topic_ids or bool(urls & diff_urls)
        score, reason = _editorial_assessment(item, source_count, in_diff)
        candidate = {
            key: item[key]
            for key in (
                "topic_id",
                "title",
                "title_zh",
                "summary_zh",
                "source",
                "sources",
                "body",
                "titles",
            )
        }
        candidate.update(
            editorial_score=score,
            source_count=source_count,
            selection_reason=reason,
        )
        ranked.append(candidate)

    ranked.sort(key=lambda item: (-item["editorial_score"], item["topic_id"]))
    unique_ranked = []
    seen_ids = set()
    for item in ranked:
        if item["topic_id"] in seen_ids:
            continue
        seen_ids.add(item["topic_id"])
        unique_ranked.append(item)
    ranked = unique_ranked

    ranked_ids = [item["topic_id"] for item in ranked]
    canonical = {item["topic_id"]: copy.deepcopy(item) for item in ranked}
    picker_selected_ids = []
    picker_status = {"status": "ok"}
    target = min(requested_count, len(ranked))
    try:
        raw_picks = list(picker(copy.deepcopy(ranked), top_n=requested_count))
        malformed = False
        selected = set()
        for raw_pick in raw_picks:
            topic_id = _picker_topic_id(raw_pick, ranked_ids)
            if topic_id not in canonical or topic_id in selected:
                malformed = True
                continue
            selected.add(topic_id)
            picker_selected_ids.append(topic_id)
        if malformed or len(picker_selected_ids) < target:
            picker_status = {"status": "fallback"}
    except Exception as error:
        picker_selected_ids = []
        picker_status = {
            "status": "fallback",
            "error": f"{type(error).__name__}: {error}",
        }

    selected_ids = picker_selected_ids[:requested_count]
    selected = set(selected_ids)
    for topic_id in ranked_ids:
        if len(selected_ids) >= requested_count:
            break
        if topic_id not in selected:
            selected_ids.append(topic_id)
            selected.add(topic_id)

    candidates = []
    for index, topic_id in enumerate(selected_ids, start=1):
        candidate = copy.deepcopy(canonical[topic_id])
        candidate["candidate_index"] = index
        candidates.append(candidate)

    return {
        "requested_count": requested_count,
        "count": requested_count,
        "actual_count": len(candidates),
        "shortfall": requested_count - len(candidates),
        "picker_status": picker_status,
        "picker_selected_ids": picker_selected_ids,
        "selected_ids": selected_ids,
        "candidates": candidates,
        "excluded": excluded,
    }


def candidates_markdown(payload):
    lines = [
        "# 写作候选清单",
        "",
        (
            f"请求 {payload['requested_count']} 题，实际 {payload['actual_count']} 题，"
            f"不足 {payload['shortfall']} 题。"
        ),
        "",
        (
            "编辑兴趣评分综合中国普通读者相关性、人物/冲突/数字信号、独立来源数和正文充分性，"
            "只用于编辑选题排序，不是平台热榜，也不代表点击热度。"
        ),
        "",
    ]
    for candidate in payload["candidates"]:
        lines.extend(
            [
                f"## {candidate['candidate_index']}. {candidate['title']}",
                "",
                f"- topic_id：`{candidate['topic_id']}`",
                f"- 来源数：{candidate['source_count']}",
                f"- 编辑兴趣评分：{candidate['editorial_score']}",
                f"- 理由：{candidate['selection_reason']}",
                f"- 摘要：{candidate.get('summary_zh') or '（无摘要）'}",
                "- 原始链接：",
            ]
        )
        for title in candidate["titles"]:
            label = f"{title.get('source') or '未知来源'}：{title.get('title') or candidate['title']}"
            lines.append(f"  - [{label}]({title.get('url') or ''})")
        lines.append("")
    return "\n".join(lines)
