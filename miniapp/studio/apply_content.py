#!/usr/bin/env python3
"""把后台内容真源 studio/content.json 应用到小程序数据层。

生成：
- data/news.js      —— included=true 的新闻，按 order 排序，重排 id 与序号
- data/workflow.js  —— 20/5/1 选题工作流 + 从 content 重算的概览统计

设计要点（Python 架构师视角）：
- 单一真源：content.json 是唯一可编辑输入，两个数据文件都是派生物，禁止手改。
- 显式校验：数量、字段、选择关系全部在写入前校验，失败不改变任何文件（原子替换）。
- 幂等：同一 content.json 反复执行得到逐字节相同的结果。
"""
from __future__ import annotations

import json
import os
import re
import sys
import shutil
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

STUDIO = Path(__file__).resolve().parent
APP = STUDIO.parent
CONTENT = STUDIO / "content.json"
DATA = APP / "data"

sys.path.insert(0, str(STUDIO))
from edition import (  # noqa: E402
    EditionError,
    edition_date,
    edition_news,
    edition_sources,
    in_edition,
)

JS_RE = re.compile(r"module\.exports = (\{.*\});", re.S)


class ContentError(ValueError):
    """内容真源校验失败。"""


def load_content() -> dict[str, Any]:
    if not CONTENT.exists():
        raise ContentError(f"缺少内容真源：{CONTENT}")
    try:
        return json.loads(CONTENT.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ContentError(f"content.json 不是合法 JSON：{exc}") from exc


def validate(content: dict[str, Any]) -> None:
    for key in ("meta", "news", "sources", "workflow"):
        if key not in content:
            raise ContentError(f"content.json 缺少字段：{key}")
    try:
        date = edition_date(content)
    except EditionError as exc:
        raise ContentError(str(exc)) from exc
    news = content["news"]
    if not isinstance(news, list) or not news:
        raise ContentError("news 必须是非空数组")
    ids = [n.get("id") for n in news]
    if len(ids) != len(set(ids)):
        raise ContentError("news.id 存在重复")
    # 期次校验：小程序只展示当期，当期为空说明日期配错了
    picked = edition_news(content)
    if not picked:
        raise ContentError(
            f"期次 {date} 没有任何新闻；请先运行 studio/set_edition.py --date <日期>")
    included = [n for n in picked if n.get("included")]
    if not included:
        raise ContentError(
            f"期次 {date} 没有勾选任何新闻进入小程序"
            f"（共 {len(picked)} 条候选）；请运行 studio/set_edition.py 重算收录")
    for n in picked:
        if not n.get("title"):
            raise ContentError(f"新闻 {n.get('id')} 缺少标题")
        if not isinstance(n.get("sources", []), list) or not n["sources"]:
            raise ContentError(f"新闻 {n.get('id')} 缺少来源")
    hot = [h for h in (content.get("hot20") or []) if in_edition(h, date)]
    if len(hot) > 20:
        raise ContentError("hot20 最多 20 条")
    # 选题校验以「当日真实产出」为准（workflow.js，由 sync_daily.py 同步），
    # content.json 里的 workflow 只是初始快照，可能还是旧日期的。
    wf = _live_workflow() or content["workflow"]
    if len(wf.get("candidates", [])) != 20:
        raise ContentError(
            f"workflow.candidates 必须为 20 条（当前 {len(wf.get('candidates', []))}）")
    # 短名单允许为 0：propose 完成后尚未经用户选 5 题，流程处在中间阶段
    shortlist_n = len(wf.get("shortlist", []))
    if shortlist_n not in (0, 5):
        raise ContentError(f"workflow.shortlist 应为 0（待选）或 5 条，实际 {shortlist_n}")


def _live_workflow() -> dict | None:
    """读取 sync_daily.py 同步来的当日 workflow.js。"""
    import re
    path = DATA / "workflow.js"
    if not path.exists():
        return None
    try:
        m = re.search(r"module\.exports = (\{.*\});",
                      path.read_text(encoding="utf-8"), re.S)
        return json.loads(m.group(1)) if m else None
    except (json.JSONDecodeError, OSError):
        return None


def build_news(content: dict[str, Any]) -> dict[str, Any]:
    """生成 data/news.js：included 的新闻，按 order 排序。

    ID 策略：沿用 content.json 里的原始 id（c000…），不重新编号。
    原因：hot.js 与 channels.js 的条目也用同一个原始 id，
    若 news.js 重编号，详情页按 id 索引时三套数据会对不上，
    导致点击任意条目都回落到第一条。
    """
    included = [n for n in edition_news(content) if n.get("included")]
    included.sort(key=lambda n: (n.get("order", 0), n.get("id", "")))
    items = []
    for idx, n in enumerate(included):
        items.append(
            {
                "title": n["title"],
                "titleEn": n.get("titleEn", ""),
                "summary": n.get("summary", ""),
                "sources": n["sources"],
                "region": n.get("region", ""),
                "category": n.get("category", ""),
                "keywords": n.get("keywords", []),
                "conflict": n.get("conflict", ""),
                "time": n.get("time", ""),
                "heat": len(n["sources"]),
                "multi": len(n["sources"]) >= 2,
                "sourceList": n.get("sourceList", []),
                "no": f"{idx + 1:02d}",
                "id": n.get("id", f"c{idx:03d}"),
            }
        )
    return {"date": edition_date(content), "items": items}


def build_all(content: dict[str, Any]) -> dict[str, Any]:
    """生成 data/all.js：当期全部新闻条目（含未收录），供详情页按 id 索引。

    频道页会展示未收录的条目，news.js 只有收录部分；
    若详情页只查 news.js，频道条目点进去会回落��第一条。
    期次过滤必须在这里也做一次：否则频道页会混进旧闻。
    """
    items = []
    for n in edition_news(content):
        items.append({
            "title": n.get("title", ""),
            "titleEn": n.get("titleEn", ""),
            "summary": n.get("summary", ""),
            "sources": n.get("sources", []),
            "region": n.get("region", ""),
            "category": n.get("category", ""),
            "keywords": n.get("keywords", []),
            "time": n.get("time", ""),
            "url": n.get("url", ""),
            "id": n.get("id", ""),
        })
    return {"date": edition_date(content), "count": len(items), "items": items}


def build_hot(content: dict[str, Any]) -> dict[str, Any]:
    """生成 data/hot.js：后台勾选的今日最热头条（最多 20 条）。

    hot20 只保存「事件引用 + 事件级聚合字段」，文章级字段一律以 news[]
    原件为准。否则 hot20 快照里的 time 会与 news[] 分歧，出现「在热榜里
    但 all.js 没有同一条」的详情页跳错条问题（D05 / TC-F03）。

    只取当期条目：解析后的条目若不属于当期，一律丢弃。
    """
    date = edition_date(content)
    news_by_id = {n.get("id"): n for n in (content.get("news") or [])}

    hot = []
    for entry in (content.get("hot20") or []):
        base = news_by_id.get(entry.get("id"))
        if not base:
            # 引用失效：news 里找不到原件，宁可不进热榜，也不能造出跳错条的条目
            continue
        resolved = dict(entry)
        for key in ("title", "titleEn", "summary", "region", "category",
                    "keywords", "time", "url"):
            resolved[key] = base.get(key, "")
        if not in_edition(resolved, date):
            continue
        hot.append(resolved)

    hot.sort(key=lambda n: (n.get("order", 0), n.get("id", "")))
    items = []
    for idx, n in enumerate(hot):
        items.append({
            "no": f"{idx + 1:02d}",
            "title": n.get("title", ""),
            "summary": n.get("summary", ""),
            "sources": n.get("sources", []),
            "region": n.get("region", ""),
            "category": n.get("category", ""),
            "keywords": n.get("keywords", []),
            "time": n.get("time", ""),
            "url": n.get("url", ""),
            "image": n.get("image", ""),
            "links": n.get("links", []),
            "memberIds": n.get("memberIds", []),
            "id": n.get("id", f"h{idx:02d}"),
        })
    return {"date": edition_date(content), "count": len(items), "items": items}


def build_workflow(content: dict[str, Any], news_len: int) -> dict[str, Any]:
    """构建 workflow 数据。

    **职责划分**（避免两份数据互相覆盖形成循环）：
      · apply_content.py 只负责「概览统计」等派生数据
      · 选题数据（candidates / shortlist / commentary / date / stage / runId）
        归 sync_daily.py 管 —— 它从 writing-output 的当日真实产出同步

    如果 apply 也写选题，就会出现：
      apply 用 content.json 的旧快照覆盖 workflow.js → sync 再从 run 同步 →
      apply 又用被 sync 写过的文件覆盖……最终「今日候选 + 昨日短名单」混搭。
    """
    wf = json.loads(json.dumps(content["workflow"]))  # 深拷贝，避免改真源

    # 概览统计一律按「当期」重算：否则首页报头写 12-07，数字却是全量 424 条
    ed_news = edition_news(content)
    sources = edition_sources(content)
    regions = Counter(s.get("region", "") for s in sources if s.get("region"))
    multi_clusters = sum(1 for n in ed_news if len(n.get("sources") or []) >= 2)
    clusters = len({n.get("eventId") or n.get("id") for n in ed_news})
    wf["overview"] = {
        "date": edition_date(content),
        "totalItems": len(ed_news),
        "totalClusters": clusters,
        "totalSources": len(sources),
        "multiSourceCount": multi_clusters,
        "categories": [
            {"name": name, "count": n}
            for name, n in Counter(n.get("category") or "未分类"
                                   for n in ed_news).most_common()
        ],
        "topSources": [
            {"name": s["name"], "count": s["count"]} for s in sources[:12]
        ],
        "regions": [
            {"name": name, "count": n} for name, n in regions.most_common(6)
        ],
        "multiReports": [
            {
                "title": n["title"],
                "sources": n["sources"],
                "sourceCount": len(n["sources"]),
                "url": n.get("url", ""),
            }
            for n in ed_news
            if len(n.get("sources") or []) >= 2
        ],
    }
    return wf


def atomic_write(path: Path, text: str) -> None:
    """原子写入。

    优先在同目录建临时文件后用 os.replace 原子替换（同分区，最快最安全）。
    若同目录不可写（只读挂载 / 沙箱限制 / 目标目录权限不足），回退到系统
    临时目录 + shutil.move，保证在受限环境下构建仍可完成。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-", suffix=".js")
        cross_device = False
    except OSError:
        fd, tmp_name = tempfile.mkstemp(prefix="newsradar-", suffix=".js")
        cross_device = True
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        if cross_device:
            shutil.move(tmp_name, str(path))
        else:
            os.replace(tmp_name, path)
    except BaseException:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def main() -> None:
    content = load_content()
    validate(content)
    news = build_news(content)
    all_items = build_all(content)
    hot = build_hot(content)
    workflow = build_workflow(content, len(news["items"]))

    # 选题数据归 sync_daily.py 管：apply 只更新概览，不动选题字段。
    # 这里把 live 的选题字段原样带回，避免 apply 把 sync 的结果冲掉。
    live = _live_workflow() or {}
    for key in ("date", "runId", "stage", "candidates", "shortlist",
                "commentary", "finalSelection"):
        if key in live:
            workflow[key] = live[key]
    if "workflow" in live:
        workflow["workflow"] = live["workflow"]

    news_payload = json.dumps(news, ensure_ascii=False, separators=(",", ":"))
    workflow_payload = json.dumps(workflow, ensure_ascii=False, separators=(",", ":"))
    hot_payload = json.dumps(hot, ensure_ascii=False, separators=(",", ":"))
    all_payload = json.dumps(all_items, ensure_ascii=False, separators=(",", ":"))
    atomic_write(
        DATA / "news.js",
        "// 由 studio/apply_content.py 从 content.json 生成，请勿手工编辑\n"
        "module.exports = " + news_payload + ";\n",
    )
    atomic_write(
        DATA / "all.js",
        "// 由 studio/apply_content.py 从 content.json 生成，请勿手工编辑\n"
        "module.exports = " + all_payload + ";\n",
    )
    atomic_write(
        DATA / "workflow.js",
        "// 由 studio/sync_daily.py 同步选题 + apply_content.py 补概览，请勿手工编辑\n"
        "module.exports = " + workflow_payload + ";\n",
    )
    atomic_write(
        DATA / "hot.js",
        "// 由 studio/apply_content.py 从 content.json 生成，请勿手工编辑\n"
        "module.exports = " + hot_payload + ";\n",
    )

    # 频道数据（科技 / 地缘政治）由 corpus 派生，独立脚本生成
    channels_script = STUDIO / "build_channels.py"
    if channels_script.exists():
        import subprocess
        import sys
        r = subprocess.run([sys.executable, str(channels_script)],
                           capture_output=True, text=True, timeout=120)
        if r.returncode != 0:
            raise ContentError(f"频道数据生成失败：{(r.stderr or r.stdout)[-400:]}")
        print((r.stdout or "").rstrip())

    live = _live_workflow() or {}
    print(
        f"APPLIED [{edition_date(content)}]: news={len(news['items'])} / {len(all_items['items'])} "
        f"hot={hot['count']} sources={len(edition_sources(content))} "
        f"candidates={len(live.get('candidates', []))} "
        f"shortlist={len(live.get('shortlist', []))} "
        f"[选题日期 {live.get('date', '—')}]"
    )


if __name__ == "__main__":
    main()
