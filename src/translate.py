#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""标题翻译：统一接入层优先，零积分通道兼底。产出带 title_zh 的数据文件。

模型选型
--------
翻译也走统一接入层（``writing_agent.llm``），**不再默认使用项目原先的
``qwen2.5:7b-instruct``**：默认通道是 Google 翻译（零积分）→ 用户选中的模型
（``NEWSRADAR_MODEL``）。本机 Ollama 保留为**显式开启**的零积分通道
（``--local-model`` / ``NEWSRADAR_LOCAL_MODEL``）。

繁简处理
--------
原实现用 `is_zh()` 判断「是否已是中文」——繁体中文也会被判为真中文而**跳过翻译**，
于是台湾、香港媒体的繁体标题原样进入 `title_zh`（如「沈伯洋競總最後開放日」）。
现在改为：繁体标题做**繁简转换**（opencc），转换失败才回落原文。
"""
import argparse, json, os, re, sys, time
from urllib.error import URLError
from urllib.request import Request, urlopen

from writing_agent.llm import build_client

OLLAMA = "http://127.0.0.1:11434/api/generate"
PROMPT = ("把下面这条新闻标题翻译成简体中文。专有名词保留通用中文译名。"
          "只输出译文本身，不要引号、不要解释、不要重复原文。\n标题：%s")
CLOUD_SYSTEM = "你是专业的中文新闻标题翻译，忠实原意，只输出译文本身。"

CJK = re.compile(r"[\u4e00-\u9fff]")

# 繁体特征字（简体里基本不出现）——用于判定「已是繁体，需转换」
TRAD_CHARS = re.compile(
    r"[競總開領東區應點們這來時說會麼經過還進讓為與國學產業經濟觀點問題]"
    r"|[應該們這個時間開始發現實際體驗現實點擊數據統計報導]"
)

# opencc（可选依赖）：用于繁简转换
try:
    from opencc import OpenCC as _OpenCC

    _CC = _OpenCC("t2s")
except Exception:  # noqa: BLE001 - 缺依赖时回落
    _CC = None


def is_traditional(t):
    """标题是否为繁体中文。

    首选 opencc 判定：转简后内容变化即说明原文含繁体字。
    没有 opencc 时退回特征字表（命中 ≥2 个即判为繁体）。
    """
    if not t:
        return False
    if re.search(r"[\u3040-\u30ff]", t):  # 日文假名
        return False
    if _CC is not None:
        try:
            return _CC.convert(t) != t
        except Exception:  # noqa: BLE001
            pass
    return len(TRAD_CHARS.findall(t)) >= 2


def to_simplified(t):
    """繁转简；无 opencc 时原样返回。"""
    if not t or _CC is None:
        return t
    try:
        return _CC.convert(t)
    except Exception:  # noqa: BLE001
        return t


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


_CLOUD_CLIENT = None


def _load_env_once():
    """把项目根目录的 .env 补进环境变量。

    launchd 启动时只带 plist 里那几个变量，.env 不会被自动读取——
    翻译走云端时就会报"缺少 API Key"。这里补一次，且不覆盖已有值。
    """
    try:
        from newsradar_core import load_env_file

        load_env_file()
    except Exception:  # noqa: BLE001 - 读不到 .env 不应中断翻译
        pass


def _cloud_client():
    """懒加载统一模型客户端（模型由 NEWSRADAR_MODEL / NEWSRADAR_PROVIDERS 决定）。"""
    global _CLOUD_CLIENT
    if _CLOUD_CLIENT is None:
        _load_env_once()
        _CLOUD_CLIENT = build_client()
    return _CLOUD_CLIENT


def cloud(text):
    """云端兜底：走统一接入层，消耗的是用户自己 WorkBuddy 积分。

    旧的 Groq / Gemini 硬编码分支已移除 —— 那两个 endpoint 连同各自的 key
    属于「项目原先的模型」，不在用户选定的模型体系内。
    """
    try:
        # 标题译文最长也就 160 字；把 max_tokens 压到 200，
        # 避免 Groq 这类按「预留 max_tokens」计 TPM 的通道被 429。
        return clean(_cloud_client().call(CLOUD_SYSTEM, PROMPT % text, max_tokens=200))
    except Exception:  # noqa: BLE001 - 翻译失败不应中断整条流水线
        return ""


def clean(s):
    s = re.sub(r"^[\s\"'「『]+|[\s\"'」』]+$", "", (s or "").strip())
    s = re.sub(r"^(译文|翻译)[:：]\s*", "", s)
    return s.split("\n")[0].strip()[:160]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="daily-digest.json")
    ap.add_argument("--out", default="daily-digest-zh.json")
    ap.add_argument("--local-model", default=os.environ.get("NEWSRADAR_LOCAL_MODEL", ""),
                    help="本机 Ollama 模型名；留空则不启用本地通道（零积分通道仍可用）")
    ap.add_argument("--limit", type=int, default=0, help="只翻前 N 条，0 为全部")
    ap.add_argument("--provider", default="auto",
                    choices=["auto", "local", "gtrans", "cloud"],
                    help="auto=Google→云端→本机依次降级")
    a = ap.parse_args()

    docs = json.load(open(a.data, encoding="utf-8"))
    if a.limit:
        docs = docs[:a.limit]

    def default_chain():
        chain = ["gtrans", "cloud"]
        if a.local_model:
            chain.append("local")
        return chain

    def attempt(prov, text):
        try:
            if prov == "local":
                return ollama(text, a.local_model)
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
            # 繁体中文：做繁简转换而非直接跳过。
            # 台湾/香港媒体的繁体标题原本会被标成「原文」原样保留，
            # 导致 title_zh 里出现「沈伯洋競總最後開放日」这类未转换文本。
            if is_traditional(title):
                simplified = to_simplified(title)
                if simplified and simplified != title:
                    d["title_zh"], d["tr"] = simplified, "繁转简"
                    skip += 1
                    continue
                # 转换失败：仍按原文处理，但标记出来便于人工核查
                d["title_zh"], d["tr"] = title, "原文(繁体未转换)"
                skip += 1
                continue
            d["title_zh"], d["tr"] = title, "原文"
            skip += 1
            continue

        # 日文标题 → gtrans 优先（Google 翻日文质量远好于通用模型）
        if is_jp(title):
            chain = ["gtrans", "cloud"] + (["local"] if a.local_model else [])
        else:
            chain = default_chain() if a.provider == "auto" else [a.provider]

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
