#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""摘要中文化与分类器（本地 Ollama，无外部 API 依赖）。

解决上游流水线的两个缺陷：
  1. `translate.py` 只翻标题（写 title_zh），summary 始终是英文原文；
  2. 中日媒体条目根本没有 summary 字段。

策略：
  · 标题已有中文 → 只补摘要
  · 标题无中文   → 一次调用同时产出中文标题 + 中文摘要
  · 分类标签由 LLM 依据标题+正文判定，落到 category 字段

同时抽取关键词（keywords），供科技频道「5 个最热词条」使用。

用法:
    python3 studio/enrich.py --limit 0          # 全量
    python3 studio/enrich.py --source "日本"      # 只处理某来源
    python3 studio/enrich.py --audit              # 只审计不写

输出: studio/corpus.json 原位更新（新增 title_zh/summary_zh/category/keywords）
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
CORPUS = ROOT / "studio" / "corpus.json"
OLLAMA = "http://127.0.0.1:11434/api/generate"


def _local_model() -> str:
    """采集链本地模型的唯一真源：仓库根 .env 的 NEWSRADAR_LOCAL_MODEL。

    与 src/newsreader/core.py::local_llm_model 同一约定，换模型只改 .env 一处。
    这里直接读 .env 文件（而非 os.environ），避免依赖调用方预先 load_env。
    """
    env_path = ROOT.parent / ".env"
    if env_path.is_file():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("NEWSRADAR_LOCAL_MODEL="):
                value = line.split("=", 1)[1].strip().strip("'\"")
                if value and not value.startswith("#"):
                    return value
    return "qwen2.5:14b-instruct"


MODEL = _local_model()

CJK = re.compile(r"[\u4e00-\u9fff]")
KANA = re.compile(r"[\u3040-\u30ff]")

CATEGORIES = [
    "科技", "地缘政治与战争", "财经", "社会与民生", "文化与生活", "体育", "健康", "其他"
]

PROMPT = """你是资深国际新闻编辑。根据材料输出严格 JSON，不要额外文字。

1. "title_zh": 中文标题（专有名词用通用中文译名，10-26 字，禁止原样返回原文）
2. "summary": 一句话中文概述，32-50 字。回答「谁 在哪里 做了什么 有什么结果」，
   含核心专有名词，以「。」结尾。禁止推测词（可能/或许/或将）、禁止主观评价、禁止模糊替换术语。
3. "category": 选一个：{cats}
4. "keywords": 3-4 个中文关键词

标题：{title}
中文参考：{title_zh}
来源：{source}
正文：{body}

只输出 JSON：{{"title_zh":"","summary":"","category":"","keywords":[]}}"""


def is_zh(s: str) -> bool:
    if not s:
        return False
    if KANA.search(s):
        return False
    return len(CJK.findall(s)) >= 4


def clean(s: str) -> str:
    s = (s or "").strip()
    s = re.sub(r"^```(?:json)?|```$", "", s).strip()
    s = re.sub(r"^[\"'“‘]|[\"'”’]$", "", s)
    return s


def ollama(prompt: str, timeout: int = 90) -> str:
    body = json.dumps({"model": MODEL, "prompt": prompt, "stream": False,
                       "options": {"temperature": 0.1, "num_predict": 260}}).encode()
    req = urllib.request.Request(OLLAMA, data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode()).get("response", "")


def parse_json(raw: str) -> dict[str, Any] | None:
    """从模型输出里抠出 JSON 对象（容忍前后废话）。"""
    raw = clean(raw)
    m = re.search(r"\{.*\}", raw, re.S)
    if not m:
        return None
    try:
        d = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    if not isinstance(d, dict):
        return None
    return d


def process(it: dict[str, Any]) -> dict[str, Any]:
    """处理单条，返回 {ok, title_zh, summary_zh, category, keywords, err}。"""
    title = it.get("title") or ""
    body = (it.get("body") or "")[:700]
    prompt = PROMPT.format(
        cats="、".join(CATEGORIES),
        title=title[:300],
        title_zh=it.get("title_zh") or "（无）",
        source=it.get("source_zh") or it.get("source") or "",
        body=body if body else "（无正文，请依据标题与来源推断）",
    )
    for attempt in range(2):
        try:
            raw = ollama(prompt)
        except (urllib.error.URLError, OSError, TimeoutError) as e:
            if attempt == 1:
                return {"ok": False, "err": f"请求失败: {e}"}
            time.sleep(1)
            continue
        d = parse_json(raw)
        if not d:
            if attempt == 0:
                prompt += "\n\n上一版输出不是合法 JSON，请只输出 JSON 对象。"
            continue

        summary = clean(str(d.get("summary", "")))
        title_zh = clean(str(d.get("title_zh", "")))
        cat = clean(str(d.get("category", "")))
        kws = d.get("keywords") or []
        if not isinstance(kws, list):
            kws = [str(kws)]
        kws = [clean(str(k))[:16] for k in kws if clean(str(k))][:6]

        # 质量门槛：摘要必须中文、长度合理、有句末标点
        if not is_zh(summary) or len(summary) < 18:
            if attempt == 0:
                prompt += "\n\n上一版 summary 不是合格中文概述（需18字以上纯中文、含句号），请重写。"
                continue
            return {"ok": False, "err": "摘要质量不合格", "summary_zh": summary}
        if cat not in CATEGORIES:
            cat = "其他"
        # 标题必须是中文；若模型回传原文则丢弃（保留原标题由上层兜底）
        if not is_zh(title_zh):
            title_zh = ""
        return {"ok": True, "title_zh": title_zh, "summary_zh": summary,
                "category": cat, "keywords": kws}
    return {"ok": False, "err": "JSON 解析失败"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="只处理前 N 条待补条目")
    ap.add_argument("--source", default="", help="只处理来源含该子串的条目")
    ap.add_argument("--audit", action="store_true", help="只统计不写")
    ap.add_argument("--workers", type=int, default=2, help="并发数（本机 GPU 串行，过高反而慢）")
    ap.add_argument("--batch", type=int, default=25, help="每批处理多少条后落盘")
    a = ap.parse_args()

    data = json.loads(CORPUS.read_text(encoding="utf-8"))
    items = data["items"]

    todo = [it for it in items
            if it.get("needs_llm") and (not a.source or a.source in it.get("source", ""))]
    if a.limit:
        todo = todo[:a.limit]

    print(f"待补 {len(todo)} 条 / 共 {len(items)} 条（并发 {a.workers}）")
    if a.audit:
        for it in todo[:20]:
            print(f"  [{it['source'][:20]:22}] zh_title={bool(it.get('title_zh'))} "
                  f"zh_sum={bool(it.get('summary_zh'))} body={len(it.get('body') or '')}")
        return 0
    if not todo:
        print("无待补条目")
        return 0

    t0 = time.time()
    done = {"ok": 0, "fail": 0}

    def work(it: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        return it["id"], process(it)

    # 分批处理 + 每批落盘，避免长任务中断丢失全部进度
    with ThreadPoolExecutor(max_workers=a.workers) as pool:
        for batch_start in range(0, len(todo), a.batch):
            batch = todo[batch_start:batch_start + a.batch]
            results: dict[str, dict[str, Any]] = {}
            for cid, res in pool.map(work, batch):
                results[cid] = res
                done["ok" if res["ok"] else "fail"] += 1

            # 回写本批
            for it in items:
                r = results.get(it["id"])
                if not r or not r.get("ok"):
                    continue
                if r.get("title_zh"):
                    it["title_zh"] = r["title_zh"]
                if r.get("summary_zh"):
                    it["summary_zh"] = r["summary_zh"]
                if r.get("category"):
                    it["category"] = r["category"]
                if r.get("keywords"):
                    it["keywords"] = r["keywords"]
                it["needs_llm"] = False

            # 落盘
            zh_sum = sum(1 for it in items if it.get("summary_zh"))
            zh_title = sum(1 for it in items if it.get("title_zh"))
            cats: dict[str, int] = {}
            for it in items:
                c = it.get("category") or "未分类"
                cats[c] = cats.get(c, 0) + 1
            data["stats"]["zh_title"] = zh_title
            data["stats"]["zh_summary"] = zh_sum
            data["stats"]["need_llm"] = sum(1 for it in items if it.get("needs_llm"))
            data["stats"]["categories"] = cats
            CORPUS.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")

            n = batch_start + len(batch)
            el = time.time() - t0
            eta = (len(todo) - n) / max(n / max(el, 0.001), 0.001)
            print(f"  [{n}/{len(todo)}] 成功 {done['ok']} 失败 {done['fail']} · "
                  f"中文摘要 {zh_sum}/{len(items)} · {el:.0f}s · ETA {eta:.0f}s",
                  file=sys.stderr, flush=True)

    cats = data["stats"]["categories"]
    print(f"\n完成：成功 {done['ok']} 失败 {done['fail']} · 耗时 {time.time()-t0:.0f}s")
    print(f"中文标题 {data['stats']['zh_title']}/{len(items)} · "
          f"中文摘要 {data['stats']['zh_summary']}/{len(items)}")
    print(f"分类分布 {cats}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
