#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""标题翻译：本机 Ollama 优先，云端免费额度兜底。产出带 title_zh 的数据文件。"""
import argparse, json, os, re, sys, time
from urllib.error import URLError
from urllib.request import Request, urlopen

from newsreader.core import load_env_file, local_llm_model

OLLAMA = "http://127.0.0.1:11434/api/generate"
PROMPT = ("把下面这条新闻标题翻译成简体中文。专有名词保留通用中文译名。"
          "只输出译文本身，不要引号、不要解释、不要重复原文。\n标题：%s")

CJK = re.compile(r"[\u4e00-\u9fff]")


def is_zh(t):
    if re.search(r"[\u3040-\u30ff]", t):  # 含假名 → 日文，需翻译
        return False
    return len(CJK.findall(t)) >= max(4, len(t) // 6)


def is_jp(t):
    """含平假名/片假名 → 日文标题。"""
    return bool(re.search(r"[\u3040-\u30ff]", t))


def ollama(text, model, timeout=60):
    body = json.dumps({"model": model, "prompt": PROMPT % text, "stream": False,
                       "options": {"temperature": 0, "num_predict": 120}}).encode()
    req = Request(OLLAMA, data=body, headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=timeout) as r:
        out = json.loads(r.read().decode()).get("response", "")
    return clean(out)


def gtrans(text, timeout=12):
    """Chrome 同源的 Google 翻译接口，免费无 key，但存在限流。"""
    from urllib.parse import quote
    u = ("https://translate.googleapis.com/translate_a/single?client=gtx&sl=auto&tl=zh-CN"
         "&dt=t&q=" + quote(text))
    try:
        with urlopen(Request(u, headers={"User-Agent": "Mozilla/5.0"}), timeout=timeout) as r:
            d = json.loads(r.read().decode())
        return clean("".join(x[0] for x in d[0] if x[0]))
    except Exception:
        return ""


def quality_ok(zh, orig):
    """粗略质量门槛：有中文、长度不离谱，否则视为失败并切下一通道。"""
    if not zh or len(zh) < 2:
        return False
    if len(CJK.findall(zh)) < 3:
        return False
    ratio = len(zh) / max(len(orig), 1)
    return 0.15 <= ratio <= 3.5


def cloud(text):
    """云端兜底：需设置 GEMINI_API_KEY 或 GROQ_API_KEY。"""
    if os.getenv("GROQ_API_KEY"):
        url = "https://api.groq.com/openai/v1/chat/completions"
        key, model = os.getenv("GROQ_API_KEY"), "llama-3.1-8b-instant"
    elif os.getenv("GEMINI_API_KEY"):
        url = ("https://generativelanguage.googleapis.com/v1beta/models/"
               "gemini-1.5-flash:generateContent?key=" + os.getenv("GEMINI_API_KEY"))
        key, model = None, None
    else:
        return ""
    if model:
        body = json.dumps({"model": model, "temperature": 0, "messages": [
            {"role": "user", "content": PROMPT % text}]}).encode()
        headers = {"Content-Type": "application/json", "Authorization": "Bearer " + key}
    else:
        body = json.dumps({"contents": [{"parts": [{"text": PROMPT % text}]}],
                           "generationConfig": {"temperature": 0}}).encode()
        headers = {"Content-Type": "application/json"}
    try:
        req = Request(url, data=body, headers=headers)
        with urlopen(req, timeout=30) as r:
            d = json.loads(r.read().decode())
        if model:
            return clean(d["choices"][0]["message"]["content"])
        return clean(d["candidates"][0]["content"]["parts"][0]["text"])
    except Exception:
        return ""


def clean(s):
    s = re.sub(r"^[\s\"'「『]+|[\s\"'」』]+$", "", (s or "").strip())
    s = re.sub(r"^(译文|翻译)[:：]\s*", "", s)
    return s.split("\n")[0].strip()[:160]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="daily-digest.json")
    ap.add_argument("--out", default="daily-digest-zh.json")
    ap.add_argument("--model", default=None, help="默认取 NEWSRADAR_LOCAL_MODEL")
    ap.add_argument("--limit", type=int, default=0, help="只翻前 N 条，0 为全部")
    ap.add_argument("--provider", default="auto",
                    choices=["auto", "local", "gtrans", "cloud"],
                    help="auto=本机→Google→云端依次降级")
    a = ap.parse_args(argv)
    load_env_file()                       # 独立运行时也要读到 .env 的本地模型配置
    model = a.model or local_llm_model()

    docs = json.load(open(a.data, encoding="utf-8"))
    if a.limit:
        docs = docs[:a.limit]

    chain = ["local", "gtrans", "cloud"] if a.provider == "auto" else [a.provider]

    def attempt(prov, text):
        try:
            if prov == "local":
                return ollama(text, model)
            if prov == "gtrans":
                return gtrans(text)
            return cloud(text)
        except (URLError, OSError, TimeoutError):
            return ""

    ok = skip = fail = 0
    used = {}
    t0 = time.time()
    for i, d in enumerate(docs, 1):
        title = d["title"]
        if is_zh(title):
            d["title_zh"], d["tr"] = title, "原文"
            skip += 1
            continue

        # auto 模式下日文标题仍优先走 Google；显式 --provider local 时严格只用本机模型。
        if is_jp(title) and a.provider == "auto":
            chain = ["gtrans", "cloud", "local"]
        else:
            chain = (["local", "gtrans", "cloud"]
                     if a.provider == "auto" else [a.provider])

        zh = ""
        for prov in chain:
            cand = attempt(prov, title)
            if quality_ok(cand, title):
                zh, d["tr"] = cand, {"local": "本机", "gtrans": "Google", "cloud": "云端"}[prov]
                break
        d["title_zh"] = zh or title
        if zh:
            ok += 1
            used[d["tr"]] = used.get(d["tr"], 0) + 1
        else:
            fail += 1
            d["tr"] = "失败"
        if i % 10 == 0:
            print(f"  {i}/{len(docs)}  成功 {ok}  失败 {fail}  {time.time()-t0:.0f}s  {used}",
                  file=sys.stderr)

    json.dump(docs, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"\n条目 {len(docs)} · 翻译 {ok} · 中文跳过 {skip} · 失败 {fail} · "
          f"通道 {used or '无'} · 耗时 {time.time()-t0:.0f}s → {a.out}")
    if fail:
        print("  失败条目沿用原标题，不阻断后续聚类。")


if __name__ == "__main__":
    main()
