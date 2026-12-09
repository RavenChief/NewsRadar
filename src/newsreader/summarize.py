#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""新闻一句话概述生成。

用法:
  python3 gen_summary.py                # 全量扫 summary-zh.json，修不合格的
  python3 gen_summary.py --audit-only   # 只审计，不生成
  python3 gen_summary.py --source nytimes   # 只修特定来源

入口: summary-zh.json (url → 概述)、daily-digest.json (正文)
出口: 同文件 summary-zh.json 原地更新
"""
import argparse, json, os, re, subprocess

from newsreader.core import load_env_file, local_llm_model


def _env():
    proxy = os.environ.get("GEPROXY", "http://127.0.0.1:17890")
    return {**os.environ, "HTTP_PROXY": proxy}

# 原文疑似企业 PR / 新闻稿（容易脑补"广受关注"）
PR_SIGNALS = [
    r"contact us", r"official website", r"register or log",
    r"[Cc]opyright", r"press release", r"product launch",
    r"欢迎访问", r"联系我们", r"官方网站",
]
PR_RE = re.compile("|".join(PR_SIGNALS), re.I)

# 禁止使用的脑补词
HALLUCINATION = [
    "广受关注", "受到行业", "行业广泛关注",
    "备受瞩目", "广受好评", "生动演绎", "精彩呈现",
    "引发讨论", "引发热议", "反响热烈",
]


def audit_summary(sm, title, body):
    """返回 (ok: bool, issues: list[str])"""
    issues = []
    if not sm or len(sm) < 20:
        issues.append("过短/缺失")
    elif len(sm) > 70:
        issues.append("过长")
    if sm.endswith("…") or sm.endswith("..."):
        issues.append("截断")
    if sm and not re.search(r"[。！？]$", sm):
        issues.append("无句末标点")
    if sm:
        for h in HALLUCINATION:
            if h in sm:
                issues.append(f"脑补词「{h}」")
                break
    if sm and any(w in sm for w in ["可能", "或许", "或将"]) and not any(w in title for w in ["可能", "或许", "或将", "?", "？", "吗"]):
        issues.append("推测语气")
    # PR 稿检测：正文像企业 PR → 概述不能出现"行业/广受/关注"
    if body and PR_RE.search(body[:500]):
        for w in ["行业", "广受", "受到", "备受"]:
            if w in (sm or ""):
                issues.append("PR稿禁止评价")
                break
    return len(issues) == 0, issues


def gen(title_zh, title_en, body, source=""):
    load_env_file()
    model = local_llm_model()
    terms = re.findall(r"[\u4e00-\u9fff]{2,4}|[A-Z][a-zA-Z]{2,}|(\d+[-/]\d+|\d+)", title_zh)
    terms = [t for t in terms if len(t) >= 2][:4]
    terms_str = "、".join(terms) if terms else title_zh[:15]

    pr_hint = ""
    if body and PR_RE.search(body[:500]):
        pr_hint = "⚠️ 原文疑似企业PR/产品稿，禁止使用「广受关注、行业关注、备受好评」等评价词。"

    prompt = f"""你是新闻编辑。请用中文写一句话新闻概述（30-55字）：

必须:
1. 回答：谁 在哪里 做了什么 有什么结果
2. 必须包含核心词：{terms_str}
3. 完整一句话，以句号/感叹号/问号结尾
4. 中文写作，专有名词（技术词、组织名）保留原文或准确译法

禁止:
- 用"可能""或许""或将"等推测词
- 加原文没有的主观评价（如"广受关注""生动演绎""备受行业关注"）
- 用模糊词替换专有术语（如原文是"敌对蒸馏应对"不要模糊成"保护策略"）
- 省略号、半截话

{pr_hint}

标题: {title_zh}
英文标题: {title_en[:100]}
来源: {source}
正文: {body[:400]}"""

    for attempt in range(2):
        r = subprocess.run(
            ["ollama", "run", model, prompt],
            capture_output=True, text=True, timeout=30, env=_env(),
        )
        out = r.stdout.strip()
        out = re.sub(r"\x1b\[[0-9;]*[a-zA-Z]|\[\x1bK|\[K", "", out)
        out = re.sub(r'^[""\'"]|[""\'"]$', "", out)
        out = re.sub(r"^概述[:：]\s*", "", out)
        out = re.sub(r"\s+", " ", out)

        ok, issues = audit_summary(out, title_zh, body)
        if ok:
            return out, "ok"

        # retry：把问题告诉模型
        if attempt == 0:
            prompt = f"上一版概述有问题：{', '.join(issues)}。请严格按要求重写。" \
                     f"\n标题: {title_zh}\n正文: {body[:300]}"

    return out, "retry_failed"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--audit-only", action="store_true")
    ap.add_argument("--source", default="", help="只修特定来源（子串匹配）")
    a = ap.parse_args(argv)

    summary_map = json.load(open("summary-zh.json"))
    dd = json.load(open("daily-digest.json"))
    ddzh = json.load(open("daily-digest-zh.json"))
    zh_map = {d["url"]: d.get("title_zh", "") for d in ddzh}

    audit_count, fix_count = 0, 0
    for d in dd:
        url = d["url"]
        sm = summary_map.get(url, "")
        title = zh_map.get(url, "") or d["title"]
        body = d.get("body", "") or ""
        # 少数正文抓到二进制内容（如 PDF），其中的 NUL 会让 ollama 子进程报错中断。
        body = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", " ", body)
        src = d.get("source", "")

        if a.source and a.source not in src:
            continue

        ok, issues = audit_summary(sm, title, body)
        audit_count += 1
        if ok:
            continue

        if a.audit_only:
            print(f"  [{','.join(issues)}] {src[:14]:14s} | {title[:45]}")
            continue

        if body and len(body) >= 150:
            new_sm, status = gen(title, d["title"], body, src)
            if status == "ok":
                summary_map[url] = new_sm
                fix_count += 1
                print(f"✅ {src[:12]:12s} | {title[:42]}")
                print(f"   旧: {sm[:60]}")
                print(f"   新: {new_sm}")
            else:
                print(f"⚠️  {src[:12]:12s} | {title[:42]} → retry仍不合格")
        else:
            print(f"⏭️  {src[:12]:12s} | {title[:42]} → 无正文，跳过")

    json.dump(summary_map, open("summary-zh.json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    if a.audit_only:
        print(f"\n审计 {audit_count} 条，{sum(1 for _ in 'x' * audit_count)} 条有问题")
    else:
        print(f"\n✅ 修好 {fix_count} 条 / 审计 {audit_count} 条")


if __name__ == "__main__":
    main()
