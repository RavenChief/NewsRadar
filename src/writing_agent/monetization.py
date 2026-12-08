import html
import json
import re
from datetime import datetime, timezone
from pathlib import Path

RISKY_TITLE_WORDS = ("出轨", "间谍", "情妇", "私生子", "丑闻", "性丑闻")
ATTRIBUTION_MARKERS = ("报道称", "据", "情报判断", "未定罪", "否认", "不是法院认定")


def _read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _paragraphs(script):
    return [line.strip() for line in (script or "").splitlines() if line.strip()]


def _digest(script, limit=120):
    text = re.sub(r"[#>*`]", "", script or "")
    text = re.sub(r"\s+", "", text)
    return text[:limit] + ("…" if len(text) > limit else "")


def _risk_flags(title, script, sources, image):
    flags = []
    if any(word in (title or "") for word in RISKY_TITLE_WORDS):
        flags.append("privacy_title")
    if any(word in (script or "") for word in RISKY_TITLE_WORDS):
        if not any(marker in (script or "") for marker in ATTRIBUTION_MARKERS):
            flags.append("attribution_missing")
    if len(sources) < 2:
        flags.append("single_source")
    origin = (image or {}).get("origin") or ""
    if "stock" in origin and not (image or {}).get("label"):
        flags.append("image_label_missing")
    if image and image.get("visual_verified") is not True:
        flags.append("image_unverified")
    return flags


def _title_options(title, risk_flags):
    base = (title or "").strip()
    options = [base]
    if "privacy_title" in risk_flags:
        options.append("【需人工改题：去掉隐私与未定罪表述】" + base)
    else:
        trimmed = base.rstrip("。！？!?")
        options.append(trimmed + "：关键事实与影响")
    return options


def _key_facts(script):
    sentences = re.split(r"(?<=[。！？])", script or "")
    facts = [
        sentence.strip()
        for sentence in sentences
        if sentence.strip() and re.search(r"\d", sentence)
    ]
    return facts[:6]


def _watch_section(script):
    paragraphs = _paragraphs(script)
    for index, paragraph in enumerate(paragraphs):
        if "后续看什么" in paragraph or "后续观察" in paragraph:
            return "\n\n".join(paragraphs[index:])
    return "\n\n".join(paragraphs[-2:])


def _sources_lines(sources):
    return "\n".join(f"- {source}" for source in sources) or "- 暂无来源"


def _image_caption(image):
    image = image or {}
    if image.get("label"):
        return str(image["label"])
    if image.get("origin") == "user_provided":
        return "用户提供的文章配图（已人工确认）"
    return "配图：无" if not image else "配图：已审图片"


def _rendered_title(title):
    return f"# {title}\n"


def _write(path, text):
    path.write_text(text, encoding="utf-8")


def _wechat(title, options, digest, script, sources, image):
    return (
        _rendered_title("公众号发布包")
        + "\n## 标题选项\n\n"
        + "\n".join(f"{index}. {item}" for index, item in enumerate(options, 1))
        + "\n\n## 摘要\n\n"
        + digest
        + "\n\n## 正文\n\n"
        + script.strip()
        + "\n\n## 来源\n\n"
        + _sources_lines(sources)
        + "\n\n## 配图\n\n"
        + _image_caption(image)
        + "\n\n## 声明\n\n"
        + "本文由 AI 辅助整理、人工核查；事实与引述以文末来源为准。\n\n"
        + "## 行动号召\n\n"
        + "如果这类 AI 与地缘政治分析对你有用，欢迎关注并加入每日深度简报。\n"
    )


def _zhihu(title, script, sources, image):
    return (
        _rendered_title("知乎发布包")
        + "\n## 问题式标题\n\n"
        + f"如何看待「{title}」？\n\n"
        + "## 正文\n\n"
        + script.strip()
        + "\n\n## 参考来源\n\n"
        + _sources_lines(sources)
        + "\n\n## 声明\n\n"
        + "本文由 AI 辅助整理、人工核查，不构成事实认定或投资建议。\n\n"
        + "配图：" + _image_caption(image) + "\n"
    )


def _toutiao(title, script, sources):
    return (
        _rendered_title("头条发布包")
        + "\n## 标题\n\n"
        + title
        + "\n\n## 正文\n\n"
        + script.strip()
        + "\n\n## 来源\n\n"
        + _sources_lines(sources)
        + "\n\n## 声明\n\n本文由 AI 辅助整理、人工核查。\n"
    )


def _xiaohongshu(title, script):
    paragraphs = _paragraphs(script)
    cards = []
    for paragraph in paragraphs[:8]:
        heading = paragraph[:28] + ("…" if len(paragraph) > 28 else "")
        body = paragraph[:90] + ("…" if len(paragraph) > 90 else "")
        cards.append(f"### 卡片 {len(cards) + 1}：{heading}\n\n{body}")
    return (
        _rendered_title("小红书发布包")
        + "\n"
        + title
        + "\n\n"
        + "\n\n".join(cards)
        + "\n\n#AI #科技 #地缘政治 #深度观察\n"
    )


def _b2b(title, script, sources):
    facts = "\n".join(f"- {fact}" for fact in _key_facts(script)) or "- 暂无"
    return (
        _rendered_title("B2B 情报简报")
        + "\n## 执行摘要\n\n"
        + _digest(script, 220)
        + "\n\n## 关键事实\n\n"
        + facts
        + "\n\n## 后续观察\n\n"
        + _watch_section(script)
        + "\n\n## 来源\n\n"
        + _sources_lines(sources)
        + "\n\n## 免责声明\n\n"
        + "仅供内部研究参考，不构成投资建议；引用请保留来源与日期。\n"
    )


def _checklist(risk_flags, sources, image):
    lines = ["# 发布前合规清单", ""]
    if "privacy_title" in risk_flags:
        lines.append("- [ ] **改题**：标题含隐私或未定罪表述，发布前必须改为政策/事实型标题。")
    if "attribution_missing" in risk_flags:
        lines.append("- [ ] 正文涉及敏感指控但缺少“报道称/情报判断/未定罪”等归属表述。")
    if "single_source" in risk_flags:
        lines.append("- [ ] 单一来源：至少补充一个独立来源，或明确写成单一媒体报道。")
    if "image_label_missing" in risk_flags:
        lines.append("- [ ] 图库图片缺少“示意图”标注。")
    if "image_unverified" in risk_flags:
        lines.append("- [ ] 图片未完成人工视觉确认。")
    lines.extend(
        [
            "- [ ] 已保留文末来源列表，且没有长段翻译/复制外媒原文。",
            "- [ ] 已标注“AI 辅助整理、人工核查”。",
            "- [ ] 商业合作、赞助或 affiliate 需在文首明确披露。",
            "",
            "## 图片来源",
            "",
            f"- 当前：{_image_caption(image)}",
            "- 商用前确认图片许可；无授权图片请替换。",
            "",
            "## 来源数量",
            "",
            f"- {len(sources)} 个",
            "",
        ]
    )
    return "\n".join(lines)


def _landing(title, image):
    safe_title = html.escape(title)
    caption = html.escape(_image_caption(image))
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>NewsRadar 深度简报</title>
<style>
body{{font-family:-apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif;margin:0;background:#f6f7f4;color:#17201b}}
.wrap{{max-width:980px;margin:0 auto;padding:48px 24px}}
h1{{font-size:40px;line-height:1.2;margin:0 0 16px}}
.lead{{font-size:18px;color:#4b5a51;max-width:760px}}
.grid{{display:grid;grid-template-columns:repeat(3,1fr);gap:16px;margin:36px 0}}
.card{{background:#fff;border:1px solid #dfe5df;border-radius:14px;padding:22px}}
.price{{font-size:30px;font-weight:700;margin:8px 0}}
.tag{{display:inline-block;background:#e7f0e8;color:#245b36;border-radius:999px;padding:4px 10px;font-size:12px}}
.cta{{display:inline-block;background:#1d5c3a;color:#fff;text-decoration:none;padding:12px 20px;border-radius:10px;margin-top:12px}}
.note{{color:#6b776f;font-size:13px;margin-top:28px}}
@media(max-width:760px){{.grid{{grid-template-columns:1fr}}h1{{font-size:30px}}}}
</style></head><body><div class="wrap">
<span class="tag">NewsRadar · 每日 AI 与地缘政治情报</span>
<h1>{safe_title}</h1>
<p class="lead">每天 20 个候选、5 题历史核查、1 篇深度评论；保留来源、事实分级与不确定性说明。</p>
<div class="grid">
  <div class="card"><h3>免费</h3><div class="price">¥0</div><p>每日 1 篇深度评论与 20 题候选清单。</p><a class="cta" href="#">关注获取</a></div>
  <div class="card"><h3>Pro 订阅</h3><div class="price">¥199/年</div><p>5 题短名单、历史核查、完整档案与每周综述。</p><a class="cta" href="#">加入 Pro</a></div>
  <div class="card"><h3>B2B 简报</h3><div class="price">¥5,000/月起</div><p>定制主题监控、事实分级、风险提示与白标交付。</p><a class="cta" href="#">联系 B2B</a></div>
</div>
<p class="note">配图：{caption}。AI 辅助整理，人工核查；不构成投资建议。</p>
</div></body></html>
"""


def _readme(metadata, out):
    return (
        "# 变现分发包\n\n"
        f"- 标题：{metadata['title']}\n"
        f"- 字数：{metadata['word_count']}\n"
        f"- 来源：{', '.join(metadata['sources']) or '无'}\n"
        f"- 风险标记：{', '.join(metadata['risk_flags']) or '无'}\n"
        f"- 生成时间：{metadata['generated_at']}\n\n"
        "## 文件\n\n"
        "- `wechat.md`：公众号标题、摘要、正文、声明\n"
        "- `zhihu.md`：知乎问题式标题与正文\n"
        "- `toutiao.md`：头条版\n"
        "- `xiaohongshu.md`：小红书卡片\n"
        "- `b2b.md`：B2B 情报简报\n"
        "- `checklist.md`：发布前合规清单\n"
        "- `landing.html`：订阅/B2B 落地页\n"
        "- `metadata.json`：机器可读元数据\n\n"
        "先处理 `checklist.md` 中的未勾选项，再分发。\n"
    )


def build_distribution(run_dir, out_dir=None):
    run_dir = Path(run_dir)
    state = _read(run_dir / "state.json")
    audit = _read(run_dir / "audit.json")
    records = _read(run_dir / "draft.json")
    if audit.get("all_passed") is not True:
        raise ValueError("审校未通过，不能生成变现分发包")
    if state.get("stage") not in {"ready", "published"}:
        raise ValueError("只有 ready/published 的稿件才能生成变现分发包")
    if not isinstance(records, list) or len(records) != 1:
        raise ValueError("变现分发包要求恰好一篇最终稿件")

    record = records[0]
    title = record.get("title") or "未命名"
    script = record.get("script") or ""
    sources = [str(source) for source in record.get("sources") or [] if str(source).strip()]
    history_path = run_dir / "history.json"
    if history_path.exists():
        history = _read(history_path)
        for topic in history.get("topics") or []:
            if topic.get("topic_id") != record.get("topic_id"):
                continue
            for result in topic.get("results") or []:
                source = str(result.get("source") or "").strip()
                if result.get("eligible") and source and source not in sources:
                    sources.append(source)
    image = record.get("image") or {}
    risk_flags = _risk_flags(title, script, sources, image)
    options = _title_options(title, risk_flags)
    generated_at = datetime.now(timezone.utc).isoformat()
    metadata = {
        "date": state.get("date"),
        "topic_id": record.get("topic_id"),
        "title": title,
        "title_options": options,
        "word_count": len(script),
        "sources": sources,
        "image_label": image.get("label") or "",
        "image_origin": image.get("origin") or "",
        "risk_flags": risk_flags,
        "needs_retitle": "privacy_title" in risk_flags,
        "generated_at": generated_at,
        "ai_disclosure": "本文由 AI 辅助整理、人工核查",
    }

    out = Path(out_dir) if out_dir else run_dir / "distribution"
    out.mkdir(parents=True, exist_ok=True)
    _write(out / "README.md", _readme(metadata, out))
    _write(out / "metadata.json", json.dumps(metadata, ensure_ascii=False, indent=2))
    _write(out / "wechat.md", _wechat(title, options, _digest(script), script, sources, image))
    _write(out / "zhihu.md", _zhihu(title, script, sources, image))
    _write(out / "toutiao.md", _toutiao(title, script, sources))
    _write(out / "xiaohongshu.md", _xiaohongshu(title, script))
    _write(out / "b2b.md", _b2b(title, script, sources))
    _write(out / "checklist.md", _checklist(risk_flags, sources, image))
    _write(out / "landing.html", _landing(title, image))
    return metadata


def distribute(args):
    import subprocess

    out = Path(args.out) if getattr(args, "out", None) else Path(args.draft) / "distribution"
    metadata = build_distribution(Path(args.draft), out)
    if getattr(args, "json", False):
        print(
            json.dumps(
                {
                    "ok": True,
                    "command": "distribute",
                    "out": str(out),
                    "files": sorted(path.name for path in out.iterdir() if path.is_file()),
                    "metadata": metadata,
                },
                ensure_ascii=False,
            )
        )
        if getattr(args, "open", False):
            subprocess.run(["open", str(out)], check=False)
        return 0
    print(f"变现分发包：{out}")
    print(f"标题：{metadata['title']}")
    print(f"风险标记：{', '.join(metadata['risk_flags']) or '无'}")
    print("标题选项：")
    for index, title in enumerate(metadata["title_options"], 1):
        print(f"  {index}. {title}")
    if metadata["risk_flags"]:
        print("请先按 checklist.md 处理风险项，再分发。")
    if getattr(args, "open", False):
        subprocess.run(["open", str(out)], check=False)
    return 0
