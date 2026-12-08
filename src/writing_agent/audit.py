import hashlib
from pathlib import Path


def rules_sha256():
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


PHRASE_RULES = (
    ("回到那个", "mechanical_callback"),
    ("画面不难想象", "mechanical_callback"),
    ("值得读两遍", "editorial_cliche"),
    ("值得逐字读", "editorial_cliche"),
    ("对普通读者来说", "reader_lecture"),
    ("对中国普通读者来说", "reader_lecture"),
    ("读者要做的是", "reader_lecture"),
    ("观察价值", "abstract_summary"),
    ("本质上", "abstract_summary"),
)

PERSONA_PHRASES = ("我采访过", "我认识这位", "作为一名记者", "作为一位记者")


def audit_text(text) -> list[dict]:
    issues = []

    for phrase, rule in PHRASE_RULES:
        if phrase in text:
            issues.append({"rule": rule, "evidence": phrase})

    is_real_count = text.count("是实的")
    if is_real_count >= 3:
        issues.append(
            {
                "rule": "parallel_is_real",
                "evidence": f"“是实的”出现 {is_real_count} 次",
            }
        )

    for phrase in PERSONA_PHRASES:
        if phrase in text:
            issues.append({"rule": "fabricated_persona", "evidence": phrase})

    if "[停]" in text:
        issues.append({"rule": "stage_direction", "evidence": "[停]"})

    return issues
