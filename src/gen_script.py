#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FR-13 三热点评论稿生成。

从 clusters-hybrid-diff.json 选 Top 3 簇，把差异分析 + 正文喂 7B，
生成每篇 700-900 字的中文口播评论。
"""
import argparse, json, re, sys, time

from newsradar_core import load_env_file, local_llm_model, ollama_generate

# 默认选前 3 个多源簇；也可以通过 pick 参数手动指定簇索引（从 0 起）
DEFAULT_PICK = [0, 1, 2]  # 今天: 基辅空袭 / 英伟达 / OpenAI-SpaceX

SCRIPT_PROMPT = (
    "你是一位视频评论稿作者，要为抖音号写一条 3 分钟的口播评论。\n"
    "\n"
    "【严格边界】\n"
    "你只能评论下方指定的这一件事，不能引用、提及、关联其他任何新闻事件。\n"
    "只能用下方提供的材料，不能自己编数据、不能用苹果/微软/谷歌等无关类比。\n"
    "\n"
    "【风格】\n"
    "- 口语化但克制，中立客观，不站队\n"
    "- 长度 750-1000 字（中文），约 3 分钟\n"
    "- 不要 emoji、话题标签、分镜、字幕——只写口播正文\n\n"
    "【结构】\n"
    "1. 钩子（30s）：从下方材料里找一个最反直觉的具体细节切入（一个人、一个数字、一个反常的对比）\n"
    "2. 事件还原（1-2min）：只讲所有来源都同意的共识事实\n"
    "3. 多源差异解读（核心段）：必须用到 L2 独家细节 + L3 框架差异——这是评论稿最值钱的部分\n"
    "4. 走向推理：这件事接下来可能怎么发展？只用本事件相关的参照，不要扯无关的\n"
    "5. 收尾：一个让观众回味的观察，不是口号\n\n"
    "【强制要求】\n"
    "- 正文中必须出现至少 2 个下方差异分析里标为「独家」的具体细节或数字\n"
    "- 正文中必须明确对比至少 2 家媒体的表述框架差异（哪家侧重什么，另一家侧重什么）\n\n"
    "下面是你要评论的事件，来自 %d 家媒体：\n\n"
    "==== 原始标题 ====\n%s\n\n"
    "==== 正文摘要（每家前 200-300 字，含具体数字和人名）====\n%s\n\n"
    "==== 差异分析（L1-L4）====\n%s\n\n"
    "现在开始写。只输出评论正文，不要标题、不要分节、不要任何标注。"
)


def _llm(prompt, model=None, timeout=300):
    load_env_file()
    t0 = time.time()
    out = ollama_generate(
        prompt,
        model or local_llm_model(),
        temperature=0.3,
        num_predict=1600,
        timeout=timeout,
    )
    print(f"    LLM {time.time()-t0:.0f}s → {len(out)} 字", file=sys.stderr)
    return out


def build_diff_block(c):
    """把 L1-L4 差异分析格式化成可读文本。"""
    lines = []
    # L1
    if c["L1"].get("conflicts"):
        lines.append("【L1 事实冲突】")
        for cf in c["L1"]["conflicts"]:
            lines.append(f"  字段「{cf.get('field', '?')}」:")
            for it in cf.get("items", []):
                src = it.get("source", "?")
                val = it.get("value", "?")
                ctx = it.get("context", "")[:60]
                lines.append(f"    - {src}: {val}  ({ctx})")
    # L2
    if c["L2"].get("increments"):
        lines.append("【L2 独家信息】")
        for inc in c["L2"]["increments"]:
            src = inc.get("source", "?")
            excl = inc.get("exclusives", [])
            if excl:
                lines.append(f"  - {src} 独有: {'; '.join(str(e) for e in excl[:5])}")
    # L3
    if c["L3"].get("frames"):
        lines.append("【L3 表述框架】")
        for fr in c["L3"]["frames"]:
            src = fr.get("source", "?")
            tags = "/".join(fr.get("frames", []))
            summary = fr.get("summary", "")
            if tags or summary:
                lines.append(f"  - {src}: 标签={tags or '无'} | {summary}")
    # L4
    if c["L4"].get("perspective"):
        p = c["L4"]["perspective"]
        lines.append("【L4 中外视角】")
        if p.get("a_focus"):
            lines.append(f"  A组关注: {p['a_focus']}")
        if p.get("b_focus"):
            lines.append(f"  B组关注: {p['b_focus']}")
        for d in p.get("key_differences", []):
            lines.append(f"  - {d}")

    return "\n".join(lines) if lines else "(差异分析无显著内容)"


def extract_key_facts(body):
    """从 body 里抽数字、人名（大写开头）、公司名等关键事实。"""
    if not body:
        return []
    facts = []
    # 数字带上下文
    for m in re.finditer(r'(\$\d[\d,.]*(?:\s*(?:million|billion|trillion|B|M))?|¥\d[\d,.]*|\d+(?:\.\d+)?\s*(?:年|月|日|小时|分钟|人|名|%|度|亿|万|公里|英里|吨|kg|lb))', body):
        ctx = body[max(0, m.start() - 25):min(len(body), m.end() + 25)].replace("\n", " ").strip()
        facts.append(f"数字 {m.group(1)}: ...{ctx}...")
    # 大写人名 + 公司名：首字母大写 空格 首字母大写
    NOISE = {
        "Policy Close", "Policy Posts", "Report Close", "Report Posts",
        "Tech Close", "Tech Posts", "Follow See", "Share Gift",
        "Gift Image", "Close Lauren", "Feiner Senior", "Policy Reporter",
        "Share Save", "Google Kali", "Lily Jamali", "North America",
        "General Counsel", "Affairs Committee", "Republican Brian",
        "The New", "New York", "South China", "Central Bank",
        "State Council", "People's Daily", "The Verge", "Bloomberg News",
        "World Bank", "European Union", "United Nations", "House Foreign",
        "All by", "Image Bloomberg", "via Getty",
    }
    for m in re.finditer(r'\b([A-Z][a-z]+ [A-Z][a-z]+)\b', body):
        name = m.group(1)
        if name in NOISE:
            continue
        # 过滤通用词（第二部分是常见名词的跳过）
        second = name.split()[1] if len(name.split()) > 1 else ""
        if second.lower() in ("close", "posts", "posts", "gift", "image", "share",
                              "follow", "save", "google", "all", "by", "via"):
            continue
        ctx = body[max(0, m.start() - 15):min(len(body), m.end() + 40)].replace("\n", " ").strip()
        facts.append(f"人名/实体 {name}: ...{ctx}...")
    # 去重 + 限长
    seen = set()
    unique = []
    for f in facts:
        key = f[:40]
        if key not in seen:
            seen.add(key)
            unique.append(f)
    return unique[:20]


def build_bodies(c):
    """每家前 700 字 + 关键事实区块（从完整 body 抽取）。"""
    blocks = []
    for t in c["titles"]:
        zh = t.get("title_zh") or t["title"]
        full_body = t.get("body") or ""
        body_preview = full_body[:700] or (t.get("summary") or "")[:700]
        facts = extract_key_facts(full_body)  # 从完整 body 抽，不受截断影响
        facts_block = ""
        if facts:
            facts_block = "\n  【关键事实（来自完整正文）】\n" + "\n".join(f"  - {f}" for f in facts)
        blocks.append(f"[{t['source']}]\n{zh}\n{body_preview}{facts_block}")
    return "\n\n".join(blocks)


def build_titles(c):
    """只放中文标题列表。"""
    return "\n".join(f"- [{t['source']}] {t.get('title_zh') or t['title']}" for t in c["titles"])


def write_md(out_path, picks, scripts):
    lines = [
        f"# NewsRadar 三热点评论稿 · {time.strftime('%Y-%m-%d')}", "",
        f"- 选中簇：{', '.join(p['sources'][0][:20] for p in picks)}",
        f"- 总字数：{sum(len(s) for s in scripts)} 字", "",
    ]
    for idx, (c, script) in enumerate(zip(picks, scripts), 1):
        main_title = c["titles"][0].get("title_zh") or c["titles"][0]["title"][:50]
        lines.append(f"\n## 热点 {idx}: {main_title}")
        lines.append(f"`{c['size']} 条 · {len(c['sources'])} 家 · groups={c['groups']}`")
        for t in c["titles"]:
            lines.append(f"- [{t['source']}] {(t.get('title_zh') or t['title'])[:60]}")
        lines.append("")
        lines.append("---")
        lines.append("")
        lines.append(script)
        lines.append("")
    open(out_path, "w", encoding="utf-8").write("\n".join(lines))


def build_prompt(c, model_llm=None):
    """组装完整 prompt，关键事实前置。"""
    model_llm = model_llm or local_llm_model()
    titles_block = build_titles(c)

    # 汇总所有关键事实，每源最多 6 条最值钱的
    all_facts = []
    for t in c["titles"]:
        full_body = t.get("body") or ""
        facts = extract_key_facts(full_body)
        for f in facts[:6]:
            all_facts.append(f"[{t['source']}] {f}")
    facts_block = "\n".join(all_facts) if all_facts else "(无特别关键数字/人名)"

    bodies_block = build_bodies(c)
    diff_block = build_diff_block(c)

    # 关键事实单独前置，让模型优先注意
    return (
        f"你要评论的事件标题：\n{titles_block}\n\n"
        f"【必须使用的独家素材 —— 来自完整正文的关键数字和人名】\n"
        f"（你的评论里必须至少引用其中 2 条）\n{facts_block}\n\n"
        f"【正文摘要】\n{bodies_block}\n\n"
        f"【差异分析】\n{diff_block}\n\n"
        f"---\n\n"
        f"{SCRIPT_PROMPT % (len(c['sources']), '', '', '')}"
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--diff", default="clusters-hybrid-diff.json")
    ap.add_argument("--pick", default=None, help="手动指定簇索引，逗号分隔，如 0,2,4")
    ap.add_argument("--out", default="script-draft")
    ap.add_argument("--minutes", type=int, default=10, help="总时长分钟数（用于选稿时参考）")
    a = ap.parse_args()

    clusters = json.load(open(a.diff, encoding="utf-8"))
    multi = [c for c in clusters if len(c["sources"]) > 1]
    print(f"加载 {len(clusters)} 簇，多源 {len(multi)} 个", file=sys.stderr)

    # 选 3 簇
    if a.pick:
        idxs = [int(x) for x in a.pick.split(",")]
        picks = [multi[i] for i in idxs if i < len(multi)]
    else:
        picks = multi[:3]

    print(f"选中 {len(picks)} 簇:", file=sys.stderr)
    for c in picks:
        main = c["titles"][0].get("title_zh") or c["titles"][0]["title"][:50]
        print(f"  - {main} ({c['size']}条/{len(c['sources'])}家)", file=sys.stderr)

    # 逐个生成
    scripts = []
    t0 = time.time()
    for idx, c in enumerate(picks, 1):
        print(f"\n📝 [{idx}/{len(picks)}] 生成评论稿...", file=sys.stderr)

        prompt = build_prompt(c)
        script = _llm(prompt)

        scripts.append(script)
        print(f"  ✅ {len(script)} 字", file=sys.stderr)

    elapsed = time.time() - t0

    # 输出
    write_md(a.out + ".md", picks, scripts)

    # JSON：机器可读，给 FR-14 用
    json_out = []
    for idx, (c, script) in enumerate(zip(picks, scripts), 1):
        main_title = c["titles"][0].get("title_zh") or c["titles"][0]["title"][:50]
        json_out.append({
            "index": idx,
            "topic": main_title,
            "size": c["size"],
            "sources": c["sources"],
            "word_count": len(script),
            "estimated_seconds": len(script) * 0.25,  # 约 4 字/秒
            "script": script,
        })
    json.dump(json_out, open(a.out + ".json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)

    # 打印统计
    total_chars = sum(s["word_count"] for s in json_out)
    total_sec = sum(s["estimated_seconds"] for s in json_out)
    print(f"\n⏱️ 生成 {elapsed:.0f}s", file=sys.stderr)
    print(f"📄 {total_chars} 字 / 约 {total_sec:.0f} 秒 ({total_sec/60:.1f} 分钟)", file=sys.stderr)
    print(f"✅ {a.out}.md + {a.out}.json", file=sys.stderr)
    for s in json_out:
        print(f"  #{s['index']} {s['topic'][:30]}  {s['word_count']}字 / {s['estimated_seconds']:.0f}s", file=sys.stderr)


if __name__ == "__main__":
    main()
