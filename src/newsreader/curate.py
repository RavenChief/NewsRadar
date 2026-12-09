"""AI 梳理流水线：把当日采集聚类 → 生成三类草稿写入草稿层。

对应 PRD §7.1（采集调度）/ §7.2（AI 梳理简报）/ §7.3（选题深评）。
边界（严格遵守）：
- 只读采集产物（daily-digest.json / clusters-hybrid.json 等），**不写 content.json**。
- 只写草稿层（newsreader.drafts），不触发发布、不推送。
- 幂等键 date+runId；同一 runId 重跑覆盖同一份草稿，不产生重复。

分工（对应三层架构）：
- 云端（WorkBuddy 网关 / Hy4 flash）：简报梳理、选题评估、深评成稿 —— 高难判断。
- 本地（Ollama 14B）：标题/摘要兜底 —— 当云端不可用时降级，保证草稿层始终有产出。

用法：
    python -m newsreader.curate --date 2026-12-09 --engine auto
    python -m newsreader.curate --date 2026-12-09 --run-id RUN --engine cloud
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from newsreader import drafts

DEFAULT_INPUTS = ("daily-digest.json", "clusters-hybrid.json")
BRIEF_LIMIT = 24          # 简报纳入的聚类数（控制 token 与可读性）
CANDIDATE_LIMIT = 20      # 选题候选数（20→5→1 的第一步）


# --------------------------------------------------------------------------- #
# 输入
# --------------------------------------------------------------------------- #
def load_inputs(root: Path, inputs: tuple[str, ...] = DEFAULT_INPUTS) -> dict[str, Any]:
    digest: list[dict] = []
    clusters: list[dict] = []
    for name in inputs:
        path = root / name
        if not path.is_file():
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        if "digest" in name:
            digest = data
        elif "cluster" in name:
            clusters = data
    if not digest and not clusters:
        raise FileNotFoundError(
            f"未找到采集产物：{', '.join(inputs)}。请先跑采集流水线（nr_pipeline.sh）。"
        )
    return {"digest": digest, "clusters": clusters}


def _cluster_lines(clusters: list[dict], limit: int) -> list[str]:
    lines = []
    for i, c in enumerate(clusters[:limit], 1):
        titles = c.get("titles") or []
        primary = titles[0] if titles else {}
        title = primary.get("title_zh") or primary.get("title") or "(无标题)"
        src = "、".join((c.get("sources") or [])[:3])
        size = c.get("size", len(titles))
        lines.append(f"{i}. [{src}] {title}（{size}家报道）")
    return lines


# --------------------------------------------------------------------------- #
# 云端生成（WorkBuddy 网关）
# --------------------------------------------------------------------------- #
def _cloud_client():
    from writing_agent.llm import build_client  # 延迟导入，避免本地模式也依赖云端配置

    load_env = None
    try:
        from newsreader.core import load_env_file

        load_env = load_env_file
    except ImportError:
        pass
    if load_env:
        load_env(".env")
    return build_client()


def _cloud_json(client, system: str, user: str, max_tokens: int = 8000) -> dict[str, Any]:
    # Hy4 flash 是推理模型：reasoning_content 会先吃掉一部分 token 预算，
    # 预算太小会导致 content 为空、触发回退链。给足预算换稳定。
    return client.call_json(system, user, temperature=0.3, max_tokens=max_tokens)


BRIEF_SYSTEM = (
    "你是国际新闻主编。把给定的新闻聚类梳理成一份当日简报。"
    "只输出 JSON，不要 Markdown 或解释。格式："
    '{"headline":"一句话概括今日全球局势","items":[{"title":"中文标题","summary":"一句话摘要","category":"分类"}],"watch":"今日需持续关注的1件事"}'
)
TOPIC_SYSTEM = (
    "你是新闻选题编辑。从候选中评估最值得做深度评论的选题。"
    "只输出 JSON，不要解释。格式："
    '{"shortlist":[{"rank":1,"title":"选题","why":"入选理由"}],"selected":"最终选中的选题标题","rationale":"为什么选它"}'
    "shortlist 最多5条，selected 必须是其中一条。"
)
DEEP_SYSTEM = (
    "你是资深评论员。针对给定选题写一篇深度评论提纲。"
    "只输出 JSON，不要解释。格式："
    '{"title":"评论标题","thesis":"核心论点","points":["分论点1","分论点2","分论点3"],"facts":["需核实的事实点"]}'
)


def gen_brief_cloud(client, lines: list[str]) -> dict[str, Any]:
    user = "今日新闻聚类：\n" + "\n".join(lines) + "\n\n请输出当日简报 JSON。"
    return _cloud_json(client, BRIEF_SYSTEM, user, max_tokens=8000)


def gen_topic_cloud(client, brief: dict[str, Any], lines: list[str]) -> dict[str, Any]:
    titles = "\n".join(f"- {it.get('title', '')}" for it in brief.get("items", [])[:CANDIDATE_LIMIT])
    pool = titles or "\n".join(lines[:CANDIDATE_LIMIT])
    return _cloud_json(client, TOPIC_SYSTEM, "候选选题：\n" + pool + "\n\n请输出选题评估 JSON。")


def gen_deep_cloud(client, topic: dict[str, Any]) -> dict[str, Any]:
    title = topic.get("selected") or (topic.get("shortlist") or [{}])[0].get("title", "")
    why = topic.get("rationale", "")
    return _cloud_json(client, DEEP_SYSTEM, f"选题：{title}\n入选理由：{why}\n\n请输出评论提纲 JSON。")


# --------------------------------------------------------------------------- #
# 本地降级（Ollama 14B / 确定性兜底）
# --------------------------------------------------------------------------- #
def _local_generate(system: str, user: str) -> str:
    from newsreader.core import load_env_file, local_llm_model, ollama_generate

    load_env_file(".env")
    prompt = f"{system}\n\n{user}" if system else user
    raw = ollama_generate(prompt, local_llm_model(), timeout=120)
    return raw if isinstance(raw, str) else str(raw)


def gen_brief_local(lines: list[str]) -> dict[str, Any]:
    items = []
    for line in lines[:BRIEF_LIMIT]:
        # 从 "N. [来源] 标题（N家报道）" 里提取标题
        title = line.split("] ", 1)[-1].rsplit("（", 1)[0] if "] " in line else line
        items.append({"title": title, "summary": "", "category": "待分类"})
    return {
        "headline": f"当日全球新闻梳理（{len(items)} 条聚类，本地降级生成）",
        "items": items,
        "watch": "",
        "engine": "local-fallback",
    }


# --------------------------------------------------------------------------- #
# 编排
# --------------------------------------------------------------------------- #
def curate(
    date: str,
    root: Path,
    *,
    run_id: str | None = None,
    engine: str = "auto",
    input_root: Path | None = None,
) -> dict[str, Any]:
    run_id = run_id or drafts.new_run_id()
    input_root = input_root or root
    inputs = load_inputs(input_root)
    lines = _cluster_lines(inputs["clusters"], BRIEF_LIMIT) or _cluster_lines_from_digest(inputs["digest"], BRIEF_LIMIT)
    if not lines:
        raise RuntimeError("采集产物为空，无法梳理")

    drafts.init(date, run_id=run_id, root=root)

    use_cloud = engine in ("auto", "cloud")
    client = None
    if use_cloud:
        try:
            client = _cloud_client()
        except Exception as exc:  # noqa: BLE001 - 降级路径必须兜住所有配置/网络异常
            print(f"[curate] 云端不可用（{type(exc).__name__}: {exc}），降级本地")
            use_cloud = False

    result: dict[str, Any] = {"date": date, "runId": run_id, "engine": "cloud" if use_cloud else "local"}

    if use_cloud and client:
        try:
            brief = gen_brief_cloud(client, lines)
            topic = gen_topic_cloud(client, brief, lines)
            deep = gen_deep_cloud(client, topic)
            result["engine"] = "cloud"
        except Exception as exc:  # noqa: BLE001
            print(f"[curate] 云端生成失败（{type(exc).__name__}: {exc}），降级本地")
            use_cloud = False

    if not use_cloud:
        brief = gen_brief_local(lines)
        topic = {"shortlist": [], "selected": "", "rationale": "", "engine": "local-fallback"}
        deep = {"title": "", "thesis": "", "points": [], "facts": [], "engine": "local-fallback"}

    for kind, payload in (("brief", brief), ("topic", topic), ("deep", deep)):
        payload.setdefault("date", date)
        payload.setdefault("runId", run_id)
        drafts.put(date, run_id, kind, payload, root=root)

    result["drafts"] = {"brief": bool(brief), "topic": bool(topic), "deep": bool(deep)}
    return result


def _cluster_lines_from_digest(digest: list[dict], limit: int) -> list[str]:
    return [
        f"{i}. [{d.get('source', '')}] {d.get('title', '')}"
        for i, d in enumerate(digest[:limit], 1)
    ]


def _cli() -> None:
    ap = argparse.ArgumentParser(description="AI 梳理流水线 → 草稿层")
    ap.add_argument("--date", required=True, help="期次日期 YYYY-MM-DD")
    ap.add_argument("--run-id", default=None)
    ap.add_argument("--engine", choices=("auto", "cloud", "local"), default="auto")
    ap.add_argument("--root", default="outputs/drafts", help="草稿层根目录")
    ap.add_argument("--input-root", default=".", help="采集产物所在目录")
    args = ap.parse_args()

    result = curate(
        args.date,
        Path(args.root),
        run_id=args.run_id,
        engine=args.engine,
        input_root=Path(args.input_root),
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    _cli()
