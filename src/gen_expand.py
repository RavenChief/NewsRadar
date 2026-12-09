#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""扩展单簇成 10 分钟完整评论稿（2400-2800 字）。

用法:
    python3 gen_expand.py              # 自动选热度最高的 1 簇
    python3 gen_expand.py --pick 0     # 手动指定簇索引（从 0 起）
    python3 gen_expand.py --pick 1 --minutes 12
"""
import argparse, json, sys, time

from newsradar_core import load_env_file, local_llm_model, ollama_generate

# ---------- 复用 gen_script.py 的核心函数 ----------
import gen_script as GS


EXPAND_PROMPT = (
    "你是一位资深视频评论员，要把一条新闻扩展成 10 分钟（约 2600 字）的深度口播稿。\n\n"
    "【严格边界】\n"
    "只评论下面这一件事。只能用提供的材料。不能编数据、不能扯无关类比。\n\n"
    "【结构】10 分钟 = 2600 字：\n"
    "1. 开场钩子（40s / ~100 字）：从最反直觉的具体细节切入\n"
    "2. 事件全景（2min / ~520 字）：完整还原——时间线、关键人物、各方声明\n"
    "3. 多源差异解读（核心，3min / ~780 字）：必须用到所有 L2 独家细节 + L3 框架差异 + 如果有 L1 冲突也要展开\n"
    "4. 深层解读（2min / ~520 字）：这件事真正意味着什么？——行业影响、政策影响、历史参照\n"
    "5. 走向推演（1.5min / ~390 字）：接下来可能发生的 3 种情况，每种的概率和触发条件\n"
    "6. 收尾（30s / ~90 字）：一个让观众回味的观察，不是口号\n\n"
    "【强制要求】\n"
    "- 必须正文中出现至少 4 条提供的「关键事实」（数字、人名、公司名）\n"
    "- 必须对比至少 3 家媒体的框架差异\n"
    "- 中立客观，不站队。不说「我认为」「我觉得」——用「值得注意的是」「从 X 角度看」\n"
    "- 口语化但专业。像跟朋友聊天，但不随便\n"
    "- 总字数 2400-2800 字。可以多不能少。\n\n"
    "【素材】\n"
    "事件标题：\n%s\n\n"
    "关键事实（必须用上至少 4 条）：\n%s\n\n"
    "正文摘要（每家完整）：\n%s\n\n"
    "差异分析（L1-L4）：\n%s\n\n"
    "现在开始写完整稿。只输出评论正文，不要标题、不要分节、不要标注、不要字数统计。"
)


def _llm(prompt, timeout=600):
    load_env_file()
    t0 = time.time()
    out = ollama_generate(
        prompt,
        local_llm_model(),
        temperature=0.35,
        num_predict=3800,
        timeout=timeout,
    )
    print(f"    LLM {time.time()-t0:.0f}s → {len(out)} 字", file=sys.stderr)
    return out


def build_expand_prompt(c):
    titles_block = GS.build_titles(c)

    # 汇总关键事实（去重后按信息量排序，不限量）
    all_facts = []
    seen_keys = set()
    for t in c["titles"]:
        full_body = t.get("body") or ""
        facts = GS.extract_key_facts(full_body)
        for f in facts:
            key = f[f.index(":")+1:f.index("...")].strip()[:30] if "..." in f else f
            if key not in seen_keys:
                seen_keys.add(key)
                all_facts.append(f"[{t['source']}] {f}")

    # 差异分析里的 L2 独家也加进关键事实（保证模型注意到）
    if c["L2"].get("increments"):
        for inc in c["L2"]["increments"]:
            src = inc.get("source", "?")
            for excl in inc.get("exclusives", [])[:5]:
                all_facts.append(f"[L2 独家 {src}] {excl}")

    facts_block = "\n".join(all_facts[:30]) if all_facts else "(无特别关键素材)"
    bodies_block = GS.build_bodies(c)
    diff_block = GS.build_diff_block(c)

    return EXPAND_PROMPT % (titles_block, facts_block, bodies_block, diff_block)


def rate_cluster(c):
    """热度评分：簇大小 × 多源 × 框架差异丰富度。"""
    size_score = c["size"] * 10
    source_score = len(c["sources"]) * 15
    frame_score = 0
    for fr in c["L3"].get("frames", []):
        frame_score += len(fr.get("frames", [])) * 5
    inc_score = sum(len(i.get("exclusives", [])) for i in c["L2"].get("increments", [])) * 3
    has_conflict = 20 if (c["L1"].get("conflicts") or c["L1"].get("status", "").startswith("发现")) else 0
    has_l4 = 15 if c["L4"].get("perspective") else 0
    return size_score + source_score + frame_score + inc_score + has_conflict + has_l4


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--diff", default="clusters-hybrid-diff.json")
    ap.add_argument("--pick", default=None, help="手动指定簇索引")
    ap.add_argument("--minutes", type=int, default=10)
    ap.add_argument("--out", default="expand-script")
    a = ap.parse_args()

    clusters = json.load(open(a.diff, encoding="utf-8"))
    multi = [c for c in clusters if len(c["sources"]) > 1]
    print(f"加载 {len(clusters)} 簇，多源 {len(multi)} 个", file=sys.stderr)

    # 选簇
    if a.pick is not None:
        idx = int(a.pick)
        c = multi[idx]
    else:
        scored = [(rate_cluster(c), c) for c in multi]
        scored.sort(key=lambda x: -x[0])
        c = scored[0][1]
        print(f"热度排序 Top 1:", file=sys.stderr)
        for s, cc in scored[:3]:
            print(f"  热度 {s}: {cc['titles'][0].get('title_zh') or cc['titles'][0]['title'][:40]}", file=sys.stderr)

    main_title = c["titles"][0].get("title_zh") or c["titles"][0]["title"][:50]
    print(f"\n🔥 选中: {main_title} ({c['size']}条/{len(c['sources'])}家)", file=sys.stderr)

    # 生成（带自动补写到目标字数）
    target_words = a.minutes * 260  # 10min → 2600 字
    print(f"\n📝 扩展成 {a.minutes} 分钟 / 目标 {target_words} 字完整稿...", file=sys.stderr)
    t0 = time.time()

    prompt = build_expand_prompt(c)
    script = _llm(prompt)

    # 补写：如果不够 80%，要求模型继续写完整
    if len(script) < target_words * 0.8:
        print(f"  ⚠️ 首稿 {len(script)} 字，远低于目标 {target_words}，补写...", file=sys.stderr)
        continue_prompt = (
            f"下面是一篇刚写了一半的新闻评论稿，目前只有 {len(script)} 字，"
            f"需要补写到完整的 {target_words} 字（约 {a.minutes} 分钟）。\n\n"
            f"要求：\n"
            f"- 不要重写开头！从你停下的位置继续往下写\n"
            f"- 补写 6 段：事件时间线细节、外交反应深度、多家媒体框架对比、"
            f"历史参照（二战后柏林空袭/巴以空袭平民）、未来推演、收尾金句\n"
            f"- 必须再用到至少 3 个提供的关键事实数字\n"
            f"- 语气跟已有部分保持一致：口语化、克制、中立\n\n"
            f"已有正文：\n{script}\n\n"
            f"现在从你停下的地方继续写。"
        )
        script = script + "\n\n" + _llm(continue_prompt)

    elapsed = time.time() - t0

    word_count = len(script)
    est_sec = word_count * 0.25
    print(f"\n⏱️ 生成 {elapsed:.0f}s", file=sys.stderr)
    print(f"📄 {word_count} 字 / 约 {est_sec:.0f} 秒 ({est_sec/60:.1f} 分钟)", file=sys.stderr)

    # 输出
    out_md = a.out + ".md"
    lines = [
        f"# NewsRadar 深度评论稿 · {time.strftime('%Y-%m-%d')}", "",
        f"**选题**: {main_title}",
        f"**来源**: {len(c['sources'])} 家",
        f"**字数**: {word_count} 字 / 约 {est_sec/60:.1f} 分钟", "",
        "## 原始来源",
    ]
    for t in c["titles"]:
        lines.append(f"- [{t['source']}] {(t.get('title_zh') or t['title'])[:60]}")
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append("## 评论稿正文")
    lines.append("")
    lines.append(script)
    open(out_md, "w", encoding="utf-8").write("\n".join(lines))

    # JSON
    json_out = {
        "topic": main_title,
        "sources": c["sources"],
        "source_list": [{"source": t["source"], "title_zh": t.get("title_zh"), "url": t["url"]} for t in c["titles"]],
        "word_count": word_count,
        "estimated_seconds": est_sec,
        "groups": c["groups"],
        "diff": {"L1": c["L1"], "L2": c["L2"], "L3": c["L3"], "L4": c["L4"]},
        "script": script,
    }
    json.dump(json_out, open(a.out + ".json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)

    print(f"✅ {out_md} + {a.out}.json", file=sys.stderr)


if __name__ == "__main__":
    main()
