#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""四层差异分析：L1 事实冲突 / L2 信息增量 / L3 表述框架 / L4 中外视角。

输入：clusters-hybrid.json + daily-digest-zh.json（body 回灌）
输出：clusters-hybrid-diff.json + .md
"""
import argparse, json, re, sys, time

from newsreader.core import load_env_file, local_llm_model, ollama_generate

# R8 地区分组
# 注：方案 2 —— 「其他华语（新加坡）」临时并入 A 组，只为验证 L4 功能。
# 正式版应按 PRD R8：其他华语地区 → C 组
REGION_GROUP = {
    "中国大陆": "A",
    "其他华语": "A",       # 临时并入 A，让联合早报能构成 L4
    "其他华语地区": "C",
    "台湾地区": "C",
    "台湾": "C",
    "欧美": "B",
    "日本": "B",
}


# ---------- LLM 调用 ----------

def _llm(prompt, model=None, timeout=180):
    try:
        load_env_file()
        return ollama_generate(prompt, model or local_llm_model(), timeout=timeout)
    except Exception as e:
        print(f"  [LLM 调用失败] {e}", file=sys.stderr)
        return ""


# ---------- 基础工具 ----------

def fix_json(raw):
    """修复 LLM 输出中常见的 JSON 问题：未转义引号、全角引号、换行。"""
    # 去掉 markdown code fence
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.M).strip()
    # 全角引号 → 半角
    raw = raw.replace("\u201c", '"').replace("\u201d", '"')
    raw = raw.replace("\u2018", "'").replace("\u2019", "'")
    # 控制字符
    raw = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", raw)
    # 尝试直接 parse
    try:
        return json.loads(raw)
    except Exception:
        pass
    # 回退：逐个字符串值做转义
    try:
        # 找所有 JSON string value 的位置，把里面的裸双引号转义
        result = []
        in_str = False
        escape = False
        i = 0
        while i < len(raw):
            ch = raw[i]
            if escape:
                result.append(ch)
                escape = False
            elif ch == "\\" and in_str:
                result.append(ch)
                escape = True
            elif ch == '"' and not in_str:
                in_str = True
                result.append(ch)
            elif ch == '"' and in_str:
                # 看看下一个非空白是不是 JSON 结构字符
                j = i + 1
                while j < len(raw) and raw[j] in " \t\n\r":
                    j += 1
                if j < len(raw) and raw[j] in ",:}]":
                    in_str = False
                    result.append(ch)
                else:
                    # 裸引号，转义
                    result.append('\\"')
            elif ch == "\n" and in_str:
                result.append("\\n")
            elif ch == "\r" and in_str:
                result.append("")
            else:
                result.append(ch)
            i += 1
        return json.loads("".join(result))
    except Exception:
        return None


def region_to_group(region):
    return REGION_GROUP.get(region, "?")


def inject_body(clusters, digest):
    """从 daily-digest 按 url 把 body/summary/tr 回灌到 cluster titles。"""
    url_map = {}
    for d in digest:
        url_map.setdefault(d["url"], d)
    for c in clusters:
        for t in c["titles"]:
            src = url_map.get(t["url"], {})
            t["body"] = src.get("body", "")
            t["body_status"] = src.get("body_status", "")
            t["summary"] = src.get("summary", "")
            t["group"] = region_to_group(t.get("region", ""))
    return clusters


# ---------- L1 事实冲突 ----------

NUM_PAT = re.compile(r"([\d０-９][\d０-９,\.．]*)")

UNITS = set("亿 万 万亿 % ％ 人 位 名 家 个 起 宗 案 次 架 艘 辆 门 年 日 月 时 号 台 吨 千克 公里 美元 欧元 日元 人民币 镑 人".split())

ZEN2HAN = str.maketrans("０１２３４５６７８９．，", "0123456789.,")


def extract_numbers(text, context_chars=30):
    """从文本抽数字 + 上下文 + 单位，返回 list[dict]。"""
    if not text:
        return []
    results = []
    for m in NUM_PAT.finditer(text):
        val = m.group(1).translate(ZEN2HAN).replace(",", "").replace(".", "")
        if not val.isdigit():
            continue
        after = text[m.end():m.end() + 8]
        unit = ""
        for u in UNITS:
            if u and after.startswith(u):
                unit = u
                break
        start = max(0, m.start() - context_chars)
        end = min(len(text), m.end() + context_chars)
        ctx = text[start:end].replace("\n", " ").strip()
        results.append({"value": val, "unit": unit, "context": ctx})
    return results


L1_PROMPT_BASE = (
    "下面是同一事件的不同来源报道中的数字信息。请判断哪些是「同一事实的不同表述」（即存在冲突），"
    "哪些是「不同维度的数字」（不构成冲突）。\n\n"
    "冲突示例：\n"
    "- 来源A：死亡24人 / 来源B：死亡10人 → 冲突（同一字段不同值）\n"
    "- 来源A：枪击13人 / 来源B：死刑执行 → 不同维度，不算冲突\n"
    "- 来源A：预算增加5%% / 来源B：投入10亿美元 → 不同维度，不算冲突\n"
    "\n不冲突示例：\n"
    "- 来源A：神奈川53署确认 / 来源B：10府県确认 → 不同范围，不算冲突\n"
    "\n请用 JSON 输出，格式：\n"
    "{\"conflicts\": [{\"field\": \"字段名\", \"items\": [{\"source\": \"来源\", \"value\": \"数字\", \"context\": \"原文片段\"}]}]}\n"
    "如果没有冲突，输出 {\"conflicts\": []}\n\n"
    "输入：\n__DATA__\n"
    "只输出 JSON，不要其他文字。"
)


def l1_fact_conflict(titles):
    """检测 L1 事实冲突。"""
    # 门槛：≥2 篇
    if len(titles) < 2:
        return None, "不满足门槛：<2 篇"

    # 规则层：抽数字
    num_blocks = []
    for t in titles:
        text = (t.get("title_zh") or t["title"]) + "\n" + (t.get("body") or "")[:600]
        nums = extract_numbers(text)
        if nums:
            num_blocks.append(f"【{t['source']}】\n" + "\n".join(
                f"- {n['value']}{n['unit']}  ...{n['context']}..." for n in nums[:12]))

    if not num_blocks:
        return None, "无数字信息"

    # 模型层判定
    prompt = L1_PROMPT_BASE.replace("__DATA__", "\n\n".join(num_blocks))
    raw = _llm(prompt)
    if not raw:
        return None, "LLM 不可用"

    # 解析 JSON
    data = fix_json(raw)
    if data is None:
        print(f"  [L1 JSON 解析失败] 原文前200字: {raw[:200]}", file=sys.stderr)
        return None, f"LLM 输出不可解析: {raw[:80]}"
    conflicts = data.get("conflicts", [])
    if not conflicts:
        return [], "无事实冲突"
    # 过滤掉明显的误判：同一来源自相矛盾不算
    cleaned = []
    for c in conflicts:
        items = c.get("items", [])
        sources_in = {it.get("source", "") for it in items}
        if len(sources_in) >= 2:
            cleaned.append(c)
    return cleaned, f"发现 {len(cleaned)} 组冲突"


# ---------- L2 信息增量 ----------

def extract_entities(text):
    """粗抽实体：大写词串、中文 2-6 字专有词、机构名后缀。"""
    if not text:
        return set()
    text = text.replace("\n", " ")
    ents = set()
    # 中文 2-6 字连续名词（简单启发：非停用词的连续字）
    zh_nouns = re.findall(r"[\u4e00-\u9fff]{2,6}(?:市|省|县|区|署|府|党|部|司|院|会|军|社|银行|科技|大学|医院|公司)", text)
    ents.update(zh_nouns)
    # 大写英文开头的实体（机构名、人名）
    en_ents = re.findall(r"[A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,4}", text)
    ents.update(e.strip() for e in en_ents if len(e) >= 6)
    # 带组织后缀
    org_suffix = re.findall(
        r"[A-Z][\w\.\s]{2,40}?(?:Inc|Corp|Co\.|Ltd|LLC|Group|Association|Foundation|"
        r"Agency|Commission|Bureau|Ministry|Department|Office|Institute|University|"
        r"Tech|Technologies|Holdings|Ventures)", text)
    ents.update(o.strip() for o in org_suffix)
    return ents


L2_PROMPT_BASE = (
    "下面是同一事件的 __COUNT__ 个来源报道（标题+正文前300字）。\n"
    "请找出每个来源中「其他来源没有提到的关键信息点」。\n\n"
    "关键信息点 = 人物、机构、地点、数字、事件细节中，该来源独有的内容。\n"
    "例如：如果日经提到「神奈川53署」而其他来源只说「10府县」，那「神奈川53署」就是日经的信息增量。\n\n"
    "输出格式：每行一个来源，用 | 分隔。没有增量的来源跳过。\n"
    "每行格式：来源名 | 独有信息点1, 独有信息点2\n\n"
    "示例：\n"
    "联合早报 | 中国10月下旬测试反卫星武器, 未产生太空碎片\n"
    "Vox | Will Trump sign the bill\n\n"
    "输入：\n__DATA__\n\n"
    "只输出结果行，不要其他文字。"
)


def l2_info_increment(titles):
    """检测 L2 信息增量。"""
    if len(titles) < 2:
        return None, "不满足门槛：<2 个不同来源"

    blocks = []
    for t in titles:
        zh = t.get("title_zh") or t["title"]
        body = (t.get("body") or t.get("summary") or "")[:300]
        blocks.append(f"【{t['source']}】\n标题: {zh}\n正文: {body}")

    prompt = L2_PROMPT_BASE.replace("__COUNT__", str(len(titles))).replace("__DATA__", "\n\n".join(blocks))
    raw = _llm(prompt)
    if not raw:
        return None, "LLM 不可用"

    # 解析纯文本行
    lines = [l.strip() for l in raw.split("\n") if "|" in l and not l.strip().startswith("-")]
    increments = []
    for line in lines:
        parts = line.split("|", 1)
        if len(parts) == 2:
            src = parts[0].strip()
            excs = [e.strip() for e in parts[1].split(",") if e.strip() and len(e.strip()) > 1]
            # 匹配回原始来源名（模型可能输出简称）
            matched = _match_source(src, titles)
            if matched and excs:
                increments.append({"source": matched, "exclusives": excs})
    if not increments:
        return [], "无信息增量"
    return increments, f"{len(increments)} 个来源有信息增量"


def _match_source(name, titles):
    """模糊匹配来源名。"""
    name = name.strip().lower()
    for t in titles:
        full = t["source"].lower()
        if name == full or name in full or full in name:
            return t["source"]
    return name  # 找不到就用原名称


# ---------- L3 表述框架 ----------

L3_PROMPT_BASE = (
    "下面是同一事件的 __COUNT__ 个来源报道。请为每个来源标注「表述框架」——即该来源叙事的角度和侧重。\n\n"
    "框架标签要简洁（3-6字），每个来源给 1-2 个标签。可选标签参考：\n"
    "法律程序 / 受害者 / 政治影响 / 技术细节 / 市场反应 / 产业影响 / 监管态度 / 地缘解读 / 军事动态 / 当地反应\n\n"
    "输出格式：每行一个来源，用 | 分隔。\n"
    "每行格式：来源名 | 标签1, 标签2 | 一句话概括叙事侧重\n\n"
    "示例：\n"
    "纽约时报 | 法律程序, 受害者 | 侧重法院判决和受害者影响\n"
    "明镜 | 法律程序 | 侧重德国视角下的司法程序\n\n"
    "输入：\n__DATA__\n\n"
    "只输出结果行，不要其他文字。"
)


def l3_frame(titles):
    """检测 L3 表述框架。"""
    if len(titles) < 2:
        return None, "不满足门槛：<2 个不同来源"

    blocks = []
    for t in titles:
        zh = t.get("title_zh") or t["title"]
        body = (t.get("body") or t.get("summary") or "")[:250]
        blocks.append(f"【{t['source']} · {t.get('group', '?')}组】\n标题: {zh}\n正文: {body}")

    prompt = L3_PROMPT_BASE.replace("__COUNT__", str(len(titles))).replace("__DATA__", "\n\n".join(blocks))
    raw = _llm(prompt)
    if not raw:
        return None, "LLM 不可用"

    # 解析纯文本行
    lines = [l.strip() for l in raw.split("\n") if "|" in l]
    frames = []
    for line in lines:
        parts = line.split("|")
        if len(parts) >= 2:
            src = parts[0].strip()
            matched = _match_source(src, titles)
            tags = [t.strip() for t in parts[1].split(",") if t.strip()]
            summary = parts[2].strip() if len(parts) >= 3 else ""
            grp = ""
            for t in titles:
                if t["source"] == matched:
                    grp = t.get("group", "")
                    break
            if matched and tags:
                frames.append({"source": matched, "group": grp, "frames": tags, "summary": summary})
    if not frames:
        return None, "框架标注失败"
    return frames, f"{len(frames)} 个来源有框架标注"


# ---------- L4 中外视角 ----------

L4_PROMPT_BASE = (
    "下面是同一事件的两组来源报道，A 组是中国大陆来源（含华语视角延伸），B 组是欧美/日本来源。\n"
    "请分析两组的系统性视角差异。关注：\n"
    "1. 选题角度：A 组是否更关注与中国相关的部分？\n"
    "2. 叙事重心：A 组和 B 组分别把什么放在标题/开头？\n"
    "3. 解读框架：A 组是否有特定的地缘/意识形态解读？B 组是否有特定的西方媒体框架？\n\n"
    "输出格式：\n"
    "第一行：A组关注焦点 | 一句话概括\n"
    "第二行：B组关注焦点 | 一句话概括\n"
    "第三行起：每行一个差异点，用 - 开头。如果差异不明显，差异点可以空着。\n\n"
    "示例：\n"
    "A组关注 | 强调中国作为太空军备竞赛新参与者，突出中方和平立场\n"
    "B组关注 | 指责中国太空武器威胁，强调美国太空部队预算需求\n"
    "- A组用「据报」表述，B组用「指责」表述，立场预设不同\n"
    "- A组提及测试未产生碎片，B组未提及此细节\n"
    "- A组关注「加剧竞赛担忧」，B组关注「引发前所未有争论」\n\n"
    "输入：\n__DATA__\n\n"
    "只输出结果，不要其他文字。"
)


def l4_perspective(titles):
    """检测 L4 中外视角。"""
    a_srcs = [t for t in titles if t.get("group") == "A"]
    b_srcs = [t for t in titles if t.get("group") == "B"]
    if not a_srcs or not b_srcs:
        return None, "不满足门槛：需同时有 A 组和 B 组来源"

    a_block = []
    for t in a_srcs:
        zh = t.get("title_zh") or t["title"]
        body = (t.get("body") or "")[:200]
        a_block.append(f"- 【{t['source']}】{zh} · {body[:120]}")

    b_block = []
    for t in b_srcs:
        zh = t.get("title_zh") or t["title"]
        body = (t.get("body") or "")[:200]
        b_block.append(f"- 【{t['source']}】{zh} · {body[:120]}")

    combined = f"A 组（中国大陆/华语视角）：\n" + "\n".join(a_block) + f"\n\nB 组（欧美/日本）：\n" + "\n".join(b_block)
    prompt = L4_PROMPT_BASE.replace("__DATA__", combined)
    raw = _llm(prompt)
    if not raw:
        return None, "LLM 不可用"

    # 解析纯文本
    lines = [l.strip() for l in raw.split("\n") if l.strip()]
    a_focus, b_focus = "", ""
    diffs = []
    for line in lines:
        if line.startswith("-"):
            d = line.lstrip("- ").strip()
            if d and len(d) > 3:
                diffs.append(d)
        elif "|" in line and not a_focus:
            a_focus = line.split("|", 1)[1].strip()
        elif "|" in line and not b_focus and a_focus:
            b_focus = line.split("|", 1)[1].strip()

    if not a_focus and not diffs:
        return [], "中外视角差异不明显"

    return {"a_focus": a_focus, "b_focus": b_focus, "key_differences": diffs}, f"发现 {len(diffs)} 个视角差异"


# ---------- 单簇分析入口 ----------

def analyze_cluster(cluster):
    """对一个簇执行四层差异分析。"""
    titles = cluster["titles"]
    result = {
        "size": cluster["size"],
        "sources": cluster["sources"],
        "regions": cluster["regions"],
        "groups": sorted({t.get("group", "?") for t in titles}),
        "titles": titles,
    }

    print(f"\n  📊 分析簇 {cluster['sources'][:3]} ({len(titles)} 条)")

    # L1 事实冲突
    l1, l1_msg = l1_fact_conflict(titles)
    result["L1"] = {"status": l1_msg, "conflicts": l1}
    print(f"    L1: {l1_msg}")

    # L2 信息增量
    l2, l2_msg = l2_info_increment(titles)
    result["L2"] = {"status": l2_msg, "increments": l2}
    print(f"    L2: {l2_msg}")

    # L3 表述框架
    l3, l3_msg = l3_frame(titles)
    result["L3"] = {"status": l3_msg, "frames": l3}
    print(f"    L3: {l3_msg}")

    # L4 中外视角
    l4, l4_msg = l4_perspective(titles)
    result["L4"] = {"status": l4_msg, "perspective": l4}
    print(f"    L4: {l4_msg}")

    return result


# ---------- Markdown 输出 ----------

def render_md(results):
    lines = ["# 四层差异分析结果", "",
             f"- 多源簇 {len(results)} 个",
             f"- L1 有冲突: {sum(1 for r in results if r['L1']['conflicts'])}",
             f"- L2 有增量: {sum(1 for r in results if r['L2']['increments'])}",
             f"- L3 有框架: {sum(1 for r in results if r['L3']['frames'])}",
             f"- L4 中外差异: {sum(1 for r in results if r['L4']['perspective'])}", ""]

    for idx, r in enumerate(results, 1):
        lines.append(f"## {idx}. {r['titles'][0].get('title_zh') or r['titles'][0]['title'][:50]}")
        lines.append(f"`{r['size']} 条 · {len(r['sources'])} 家 · 组 {r['groups']}`")

        # 列源
        for t in r["titles"]:
            grp = t.get("group", "?")
            lines.append(f"- [{t['source']}] `{grp}` {t.get('title_zh') or t['title'][:60]}")

        lines.append("")

        # L1
        l1 = r["L1"]
        if l1["conflicts"]:
            lines.append("**L1 事实冲突**")
            for c in l1["conflicts"]:
                lines.append(f"- ⚠️ {c.get('field', '')}")
                for it in c.get("items", []):
                    src = it.get("source", "?")
                    val = it.get("value", "?")
                    ctx = it.get("context", "")[:80]
                    lines.append(f"  - {src}: **{val}**  ({ctx})")
            lines.append("")
        else:
            lines.append(f"~~L1~~ · {l1['status']}")

        # L2
        l2 = r["L2"]
        if l2["increments"]:
            lines.append("**L2 信息增量**")
            for inc in l2["increments"]:
                src = inc.get("source", "?")
                lines.append(f"- ✨ {src}: {', '.join(inc.get('exclusives', []))}")
            lines.append("")
        else:
            lines.append(f"~~L2~~ · {l2['status']}")

        # L3
        l3 = r["L3"]
        if l3["frames"]:
            lines.append("**L3 表述框架**")
            for f in l3["frames"]:
                src = f.get("source", "?")
                grp = f.get("group", "?")
                tags = "/".join(f.get("frames", []))
                summary = f.get("summary", "")[:60]
                lines.append(f"- `{grp}` {src}: **{tags}** — {summary}")
            lines.append("")
        else:
            lines.append(f"~~L3~~ · {l3['status']}")

        # L4
        l4 = r["L4"]
        if l4["perspective"]:
            p = l4["perspective"]
            lines.append("**L4 中外视角**")
            lines.append(f"- A组（中国大陆）关注: {p.get('a_focus', '')}")
            lines.append(f"- B组（海外）关注: {p.get('b_focus', '')}")
            for d in p.get("key_differences", []):
                lines.append(f"  - 📌 {d}")
            lines.append("")
        else:
            lines.append(f"~~L4~~ · {l4['status']}")

        lines.append("---")

    return "\n".join(lines)


# ---------- main ----------

def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--clusters", default="clusters-hybrid.json")
    ap.add_argument("--digest", default="daily-digest-zh.json")
    ap.add_argument("--out", default="clusters-hybrid-diff")
    ap.add_argument("--only-multi", action="store_true", default=True,
                    help="只分析多源簇 (default)")
    ap.add_argument("--all", dest="only_multi", action="store_false",
                    help="分析所有簇（含单源）")
    a = ap.parse_args(argv)

    clusters = json.load(open(a.clusters, encoding="utf-8"))
    digest = json.load(open(a.digest, encoding="utf-8"))
    print(f"加载: {len(clusters)} 簇 · {len(digest)} 条摘要", file=sys.stderr)

    # 回灌 body + 分组
    clusters = inject_body(clusters, digest)

    # 选多源簇
    targets = [c for c in clusters if len({t["source"] for t in c["titles"]}) > 1] if a.only_multi else clusters
    print(f"目标: {len(targets)} 个多源簇", file=sys.stderr)

    t0 = time.time()
    results = []
    for c in targets:
        r = analyze_cluster(c)
        results.append(r)

    elapsed = time.time() - t0
    print(f"\n⏱️ 总耗时 {elapsed:.0f}s  {elapsed/max(len(results),1):.0f}s/簇", file=sys.stderr)

    # 输出
    json.dump(results, open(a.out + ".json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    open(a.out + ".md", "w", encoding="utf-8").write(render_md(results))
    print(f"\n✅ {a.out}.json + .md", file=sys.stderr)


if __name__ == "__main__":
    main()
