import hashlib


NOISE = (
    "Subscribe to read",
    "Enable JavaScript",
    "Sign in",
    "Share this article",
)


def source_quality_errors(item) -> list[str]:
    body = " ".join((item.get("body") or "").split())
    errors = []
    if len(body) < 500:
        errors.append("正文不足")
    if sum(body.count(marker) for marker in NOISE) >= 3:
        errors.append("正文像网页导航")
    return errors


def cluster_to_item(cluster):
    titles = cluster.get("titles", [])
    first = titles[0] if titles else {}
    title = first.get("title_zh") or first.get("title")
    if not title:
        raise ValueError("候选缺少标题")

    identity = (
        (first.get("url") or "")
        + (first.get("title") or "")
        + (first.get("published") or "")
    ) or title
    explicit_topic_id = cluster.get("topic_id")
    if explicit_topic_id is not None and (
        not isinstance(explicit_topic_id, str)
        or not explicit_topic_id
        or explicit_topic_id in {".", ".."}
        or "/" in explicit_topic_id
        or "\\" in explicit_topic_id
    ):
        raise ValueError("topic_id 必须是安全的单个路径段")
    topic_id = explicit_topic_id or hashlib.sha1(
        identity.encode("utf-8")
    ).hexdigest()[:12]

    return {
        "topic_id": topic_id,
        "title": title,
        "title_zh": first.get("title_zh") or title,
        "summary_zh": first.get("summary_zh") or "",
        "source": first.get("source") or "",
        "sources": cluster.get("sources") or [first.get("source") or ""],
        "body": "\n\n".join(entry.get("body") or "" for entry in titles),
        "titles": titles,
        "cluster": cluster,
    }
