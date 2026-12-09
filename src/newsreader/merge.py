#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""合并 RSS 与列表两路结果，去重后抓取正文摘要，产出统一日报。"""
import argparse, gzip, html as htmllib, json, os, re, ssl, sys, time, unicodedata
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse, quote
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen, ProxyHandler, build_opener, install_opener

from newsreader.core import DEFAULT_PROXY, configure_proxy
from newsreader import incremental

# ========== 代理配置 ==========
# 设环境变量让 urllib / subprocess 都走 GeLink
def configure_network():
    proxy = os.environ.get("GEPROXY", DEFAULT_PROXY)
    configure_proxy(proxy, lowercase=True)
    # 给 urllib 也设 proxy handler（两套都设，保险）
    try:
        proxy_opener = build_opener(ProxyHandler({
            "http": proxy.replace("http://", ""),
            "https": proxy.replace("http://", ""),
        }))
        install_opener(proxy_opener)
    except Exception:
        pass


MEMORY_PATH = ".fetch-memory.json"

def load_memory():
    if os.path.exists(MEMORY_PATH):
        try:
            return json.load(open(MEMORY_PATH, "r", encoding="utf-8"))
        except Exception:
            pass
    return {"urls": {}, "sources": {}}  # url_or_domain → fail_count

def save_memory(m):
    json.dump(m, open(MEMORY_PATH, "w", encoding="utf-8"), ensure_ascii=False, indent=2)

def domain_of(url):
    try: return urlparse(url).netloc.lower()
    except: return ""

UAS = [
    ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
     "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"),
    ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
     "(KHTML, like Gecko) Version/17.1 Safari/605.1.15"),
    ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
     "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"),
]

# Bypass Paywall Clean 核心技巧（Python 版）：
# 针对 NYT/Bloomberg/FT/Wall Street Journal/Politico/FastCo/Ars Technica/Autocar
# 这些有严格付费墙的域名，用"清 cookie + 伪装浏览器"组合 header
BYPASS_PAYWALL_DOMAINS = {
    "www.nytimes.com",
    "www.bloomberg.com",
    "www.ft.com",
    "www.wsj.com",
    "www.politico.com",
    "www.fastcompany.com",
    "arstechnica.com",
    "www.autocar.co.uk",
    "www.economist.com",
}

def _bypass_headers(url):
    """给付费墙域名加 BPC 风格 headers（清 cookie + 伪装）。"""
    dom = domain_of(url)
    is_paywall = dom in BYPASS_PAYWALL_DOMAINS
    base = {
        "User-Agent": UAS[0],
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Accept-Encoding": "gzip, deflate, br",
        "Connection": "keep-alive",
        "Upgrade-Insecure-Requests": "1",
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Site": "none",
        "Sec-Fetch-User": "?1",
    }
    if is_paywall:
        # BPC 技巧: 清 cookie（不加 Cookie header）+ 加 Referer 伪装
        base.update({
            "Referer": "https://www.google.com/",
            "DNT": "1",
        })
    return base

def safe_url(url):
    """把 URL 里的非 ASCII 字符（如人民网 path 里的 ·）转成百分号编码，
    保留 URL 结构字符。否则 http.client 会对 request line 做 encode('ascii')
    直接抛 UnicodeEncodeError，导致整批抓取中断。"""
    if not url:
        return url
    return quote(url, safe=":/?#[]@!$&'()*+,;=%~._-")


def fetch_bytes(url, timeout=15):
    """策略 A: 带 BPC headers 的 Chrome UA"""
    headers = _bypass_headers(url)
    url = safe_url(url)
    for i in range(2):
        try:
            req = Request(url, headers=headers)
            with urlopen(req, timeout=timeout) as r:
                raw = r.read()
                if r.headers.get("Content-Encoding") in ("gzip", "br"):
                    try: raw = gzip.decompress(raw)
                    except: pass
                return raw, (r.headers.get_content_charset() or "")
        except Exception:  # 含 RemoteDisconnected/ConnectionReset 等网络瞬断；与策略 B/C/D/E 一致
            time.sleep(0.8)
    return b"", ""

def fetch_bytes_alt(url, ua_idx=1, timeout=15):
    """策略 B/C: 换 UA (Safari / Windows) + BPC headers"""
    try:
        headers = _bypass_headers(url)
        headers["User-Agent"] = UAS[ua_idx % len(UAS)]
        req = Request(safe_url(url), headers=headers)
        with urlopen(req, timeout=timeout) as r:
            raw = r.read()
            if r.headers.get("Content-Encoding") in ("gzip", "br"):
                try: raw = gzip.decompress(raw)
                except: pass
            return raw, (r.headers.get_content_charset() or "")
    except Exception:
        return b"", ""

def fetch_google_cache(url, timeout=20):
    """策略 D: Google Cache（BPC 核心技巧，实测对 NYT/Bloomberg 有效）"""
    try:
        gurl = f"https://webcache.googleusercontent.com/search?q=cache:{quote(url)}"
        with urlopen(Request(gurl, headers={
            "User-Agent": UAS[0],
            "Accept": "text/html",
            "Accept-Language": "en-US,en;q=0.9",
        }), timeout=timeout) as r:
            raw = r.read()
            if r.headers.get("Content-Encoding") in ("gzip", "br"):
                try: raw = gzip.decompress(raw)
                except: pass
            return raw, (r.headers.get_content_charset() or "")
    except Exception:
        pass
    return b"", ""

def fetch_archive(url, timeout=20):
    """策略 E: archive.org 镜像 fallback"""
    try:
        api = f"https://archive.org/wayback/available?url={quote(url)}"
        with urlopen(Request(api, headers={"User-Agent": UAS[0]}), timeout=timeout) as r:
            data = json.loads(r.read())
        snap = data.get("archived_snapshots", {}).get("closest", {})
        if snap.get("available"):
            snap_url = snap["url"]
            with urlopen(Request(safe_url(snap_url), headers=_bypass_headers(url)), timeout=timeout) as r:
                raw = r.read()
                if r.headers.get("Content-Encoding") in ("gzip", "br"):
                    try: raw = gzip.decompress(raw)
                    except: pass
                return raw, (r.headers.get_content_charset() or "")
    except Exception:
        pass
    return b"", ""

def fetch_with_retry(url, body_threshold=200):
    """最多 5 次尝试：
    A(Chrome+BPC headers) → B(Safari) → C(Windows) → D(Google Cache) → E(archive.org)。
    返回 (raw_bytes, charset, body, status, attempts)"""
    attempts = [
        (lambda: fetch_bytes(url), 15),
        (lambda: fetch_bytes_alt(url, 1), 15),
        (lambda: fetch_bytes_alt(url, 2), 15),
        (lambda: fetch_google_cache(url), 20),  # ✅ Google Cache 实测有效
        (lambda: fetch_archive(url), 20),
    ]

    last_body, last_status = "", ""
    for idx, (fn, to) in enumerate(attempts, 1):
        time.sleep(0.6 if idx > 1 else 0)
        raw, cs = fn()
        html = decode(raw, cs)
        body, status = parse_body(html)
        last_body, last_status = body, status
        if body and len(body) >= body_threshold and not PAYWALL.search(body):
            return raw, cs, body, status, idx

    return b"", "", last_body, last_status, len(attempts)

PAYWALL = re.compile(r"(subscribe to (continue|read)|subscription required|订阅后继续|"
                     r"登录后(继续|阅读)|付费(阅读|内容)|本文为付费|会员专享|继续阅读全文)", re.I)


def decode(raw, cs):
    if not raw:
        return ""
    for enc in [cs, "utf-8", "gb18030", "shift_jis", "euc-jp"]:
        if not enc:
            continue
        try:
            return raw.decode(enc, "ignore")
        except LookupError:
            continue
    return raw.decode("utf-8", "ignore")


def clean(s):
    s = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", s or "")
    s = re.sub(r"<[^>]+>", " ", s)
    s = (s.replace("&nbsp;", " ").replace("&quot;", '"').replace("&#39;", "'"))
    return re.sub(r"\s+", " ", htmllib.unescape(s)).strip()


def parse_body(html):
    if not html:
        return "", "获取失败"
    for pat in (r"(?is)<article[^>]*>(.*?)</article>", r"(?is)<main[^>]*>(.*?)</main>"):
        m = re.search(pat, html)
        if m:
            ps = [clean(x) for x in re.findall(r"(?is)<p[^>]*>(.*?)</p>", m.group(1))]
            ps = [p for p in ps if len(p) >= 30]
            if sum(len(p) for p in ps) >= 200:
                return "\n".join(ps)[:1800], "ok"
    ps = [clean(x) for x in re.findall(r"(?is)<p[^>]*>(.*?)</p>", html)]
    ps = [p for p in ps if len(p) >= 40]
    text = "\n".join(ps)[:1800]
    if len(text) < 200:
        return "", "付费/反爬（正文过短）" if PAYWALL.search(html) else "正文过短"
    return text, "ok"


def norm_key(t):
    t = unicodedata.normalize("NFKC", t or "").lower()
    t = re.sub(r"[\s\W_]+", "", t)
    return t[:60]


def load(path, channel):
    try:
        rows = json.load(open(path, encoding="utf-8"))
    except FileNotFoundError:
        return []
    out = []
    for r in rows:
        for i, it in enumerate(r.get("items", [])):
            out.append({"source": r["name"], "group": r["group"], "region": r["region"],
                        "channel": channel, "title": it["title"], "url": it["url"] if "url" in it else it["link"],
                        "time": it.get("time"), "order": i,
                        "summary": it.get("summary", "")})
    return out


def main(argv=None):
    configure_network()
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-source", type=int, default=3)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--out", default="daily-digest")
    ap.add_argument("--no-incremental", action="store_true",
                    help="关闭增量去重，退回全量采集（原逻辑）")
    a = ap.parse_args(argv)

    items = load("rss-digest.json", "RSS") + load("list-digest.json", "列表")
    seen, merged, dup = set(), [], 0
    for it in items:
        k = (it["source"], it["url"])
        if k in seen:
            dup += 1
            continue
        seen.add(k)
        merged.append(it)
    print(f"合并 {len(items)} 条 → 去重后 {len(merged)} 条（重复 {dup}）", file=sys.stderr)

    # === 增量判定（在每源截断之前，避免新稿被同源旧稿挤掉）===
    inc_state = None
    fetch_at = incremental.now_utc()
    if not a.no_incremental:
        inc_state = incremental.load_state()
        baseline_n = incremental.build_initial_baseline(inc_state)
        if baseline_n:
            print(f"  首次基线：以 content.json 建 {baseline_n} 条 url 记录", file=sys.stderr)
        inc_stats: dict = {}
        merged = incremental.judge_items(merged, inc_state, fetch_at=fetch_at, stats=inc_stats)
        print(f"  增量判定：有期新 {inc_stats['l1_new']} / 有期旧 {inc_stats['l1_old']} / "
              f"无期新 {inc_stats['l2_new']} / 无期重 {inc_stats['l2_dup']} / "
              f"连载判重 {inc_stats['l3_dup']}（14B 调用 {inc_stats['l3_calls']}）", file=sys.stderr)
        print(f"  → 新增 {len(merged)} 条进入抓取", file=sys.stderr)
    else:
        print("  --no-incremental：跳过增量判定，全量抓取", file=sys.stderr)

    # 每个来源按 时间(有则新到旧) → 页面顺序 取前 N
    picked, buckets = [], {}
    for it in merged:
        buckets.setdefault(it["source"], []).append(it)
    for src, arr in buckets.items():
        arr.sort(key=lambda x: (x["time"] is None, x["time"] or "", -x["order"]))
        picked.extend(arr[:a.per_source])
    print(f"选取 {len(picked)} 条抓正文（每源上限 {a.per_source}）", file=sys.stderr)

    memory = load_memory()
    MEM_THRESHOLD = 3  # 域名失败 ≥ 3 次 → 下次直接跳过
    SAVE_EVERY = 20

    # 严格付费墙域名：只有这些才进记忆库（其他开放站点即使失败也不拉黑）
    STRICT_PAYWALL = {
        "www.nytimes.com", "www.wsj.com", "www.bloomberg.com", "www.ft.com",
        "www.politico.com", "www.fastcompany.com", "arstechnica.com",
        "www.autocar.co.uk", "www.economist.com", "www.reuters.com",
    }

    def work(it):
        src = it["source"]
        url = it["url"]
        dom = domain_of(url)

        # 记忆库：仅严格付费墙域名跳过
        if dom in STRICT_PAYWALL and memory["sources"].get(dom, 0) >= MEM_THRESHOLD:
            return it, "", "黑名单跳过", 0

        if "Hacker News" in src:
            return it, "", "聚合站（仅线索）", 0

        # Reuters 特殊处理：全站 401 抓不到正文，保留标题-only
        if "Reuters" in src or "路透" in src:
            return it, "", "标题only（Reuters 全站反爬）", 0

        raw, cs, body, status, attempts = fetch_with_retry(url, body_threshold=200)

        # RSS summary fallback：抓正文失败 + RSS 自带 summary ≥ 100 字 → 用 summary
        if (not body or len(body) < 100) and it.get("summary") and len(it["summary"]) >= 100:
            summary_text = it["summary"]
            # summary 可能带 HTML
            from html import unescape
            summary_text = unescape(re.sub(r"<[^>]+>", "", summary_text)).strip()
            if len(summary_text) >= 80:
                body = summary_text[:2000]
                status = "RSS摘要兜底"

        # 记忆库更新：仅严格付费墙域名
        if dom in STRICT_PAYWALL:
            if body and len(body) >= 200:
                memory["urls"].pop(url, None)
                memory["sources"].pop(dom, None)
            else:
                memory["urls"][url] = memory["urls"].get(url, 0) + 1
                memory["sources"][dom] = memory["sources"].get(dom, 0) + 1

        return it, body, status, attempts

    done = 0
    with ThreadPoolExecutor(a.workers) as pool:
        for it, body, status, attempts in pool.map(work, picked):
            it["body"], it["body_status"] = body, status
            it["fetch_attempts"] = attempts  # 0 = 跳过
            done += 1
            if done % SAVE_EVERY == 0:
                save_memory(memory)  # 中途保存防止崩溃丢记忆
            if done % 10 == 0:
                print(f"  正文 {done}/{len(picked)}", file=sys.stderr)

    save_memory(memory)

    # === 构建前自检 + 删除 ===
    # 规则：
    #   1) body 有效（≥80字）→ 不管 body_status 是什么都留着（含 RSS summary 兜底）
    #   2) body 无效 + attempts >= 3（3 次全失败）+ 非聚合站 → 删除
    #   3) 标题过短（< 8 字符）→ 删除
    #   4) 标题疑似图片 alt / 纯导航 → 删除
    DELETED = []
    SURVIVE = []
    for it in picked:
        body_text = it.get("body", "") or ""
        body_has_content = len(body_text.strip()) >= 80
        attempts = it.get("fetch_attempts", 0)

        src = it.get("source", "")
        is_hn = "聚合站" in it.get("body_status", "")
        is_title_only = "标题only" in it.get("body_status", "")

        # 规则 1 & 2：没正文 → 有兜底留着；聚合站/标题only 例外；其余删
        if not body_has_content and not is_hn and not is_title_only:
            DELETED.append((it, f"无正文({attempts}次失败)"))
            continue

        # 规则 3: 标题过短
        title = it.get("title", "") or ""
        if len(title) < 8:
            DELETED.append((it, f"标题过短({len(title)}字)"))
            continue

        # 规则 4: 标题疑似图片/导航
        en_only = bool(re.match(r'^[A-Za-z\s/,.\-:;&()!\'\"]+$', title.strip()))
        if en_only and len(title) < 50 and any(k in title.lower() for k in ["bloomberg", "getty", "reuters", "associated press", "photo", "/"]):
            DELETED.append((it, "标题疑似图片/导航"))
            continue

        SURVIVE.append(it)

    # 更新 picked 为过滤后的
    picked = SURVIVE
    bad_after = [(it, reason) for it, reason in DELETED if reason != "3次抓取失败"]
    print(f"\n🗑️  自检删除 {len(DELETED)} 条：正文失败 {sum(1 for _,r in DELETED if '抓取失败' in r)} / 标题问题 {sum(1 for _,r in DELETED if '抓取失败' not in r)}", file=sys.stderr)
    for it, reason in DELETED[:10]:
        print(f"    × {it['source'][:18]:<20} {reason} → {it.get('title','')[:50]}", file=sys.stderr)

    ok = sum(1 for i in picked if i["body_status"] == "ok")
    groups = {}
    for it in picked:
        groups.setdefault(it["group"], {}).setdefault(it["source"], []).append(it)

    md = [f"# NewsRadar 每日汇总 · {time.strftime('%Y-%m-%d %H:%M')}", "",
          f"- 来源 {len(buckets)} · 条目 {len(picked)} · 正文成功 {ok}（{ok*100//max(len(picked),1)}%）", ""]
    for g, srcs in groups.items():
        md.append(f"## {g}")
        for src, arr in srcs.items():
            md.append(f"\n### {src}")
            for it in arr:
                t = it["time"][:16].replace("T", " ") if it["time"] else "时间未知"
                md.append(f"\n**{it['title']}**  \n`{t}` · {it['channel']} · {it['body_status']}")
                if it["body"]:
                    md.append(f"\n> {it['body'][:400].replace(chr(10), ' ')}…")
                md.append(f"\n<{it['url']}>")
        md.append("")

    json.dump(picked, open(a.out + ".json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    open(a.out + ".md", "w", encoding="utf-8").write("\n".join(md))

    # 采集产物写出成功后才提交水位（避免采集失败丢掉「昨天抓过」的记录）
    if inc_state is not None:
        incremental.commit_fetch(inc_state, fetch_at)
        print(f"  水位已提交：{incremental.iso(fetch_at)}", file=sys.stderr)

    bad = [i for i in picked if i["body_status"] != "ok"]
    print("\n" + " = " * 16)
    print(f"  条目 {len(picked)} · 正文成功 {ok} · 失败 {len(bad)}")
    for i in bad[:12]:
        print(f"    × {i['source'][:18]:<20} {i['body_status']}")
    print(f"\n  日报：{a.out}.md\n  数据：{a.out}.json")


if __name__ == "__main__":
    main()
