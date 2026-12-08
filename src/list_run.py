#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""列表页解析通道：对 21 个无 RSS 来源按站点规则提取文章链接。"""
import argparse, gzip, json, re, ssl, sys, time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin, urlparse
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36")

# 每个来源的正文链接特征（作用于 path）
RULES = {
    "bbc.com": [r"/news/articles/", r"/news/live/"],
    "washingtonpost.com": [r"/\d{4}/\d{2}/\d{2}/"],
    "wsj.com": [r"-[0-9a-f]{6,}/?$"],
    "time.com": [r"/article/\d{4}/\d{2}/\d{2}/"],
    "cnn.com": [r"/\d{4}/\d{2}/\d{2}/"],
    "mainichi.jp": [r"/articles/\d{8}/"],
    "nikkei.com": [r"/article/"],
    "yomiuri.co.jp": [r"/article/\d{8}-"],
    "chunichi.co.jp": [r"/article/"],
    "sankei.com": [r"/article/\d{8}-"],
    "asahi.com": [r"/articles/"],
    "xinhuanet.com": [r"/\d{8}/", r"/(politics|world|fortune|tech)/\d"],
    "people.com.cn": [r"/n1/\d{4}/\d{4}/"],
    "jiemian.com": [r"/article/\d+"],
    "guancha.cn": [r"/\d{4}_\d{2}_\d{2}_\d{6}\.shtml"],
    "caixin.com": [r"/\d{4}-\d{2}-\d{2}/"],
    "cctv.com": [r"/\d{4}/\d{2}/\d{2}/"],
    "zaobao.com.sg": [r"/story\d{8}-"],
    "zaobao.com": [r"/story\d{8}-"],
    "cna.com.tw": [r"/news/"],
    "autonews.com": [r"/[a-z0-9-]{8,}-\d{3,}/$"],
    "xtech.nikkei.com": [r"/atcl/"],
}
NAV = re.compile(r"/(tag|tags|topic|topics|author|authors|search|video|videos|photo|photos|"
                 r"about|contact|privacy|terms|subscribe|login|signin|account|help|faq)/", re.I)


# ---- 发布时间提取 ----
# 列表页抓取此前只记录 title + url，导致大量条目没有发布时间，
# 时效性无从判断。多数站点的正文 URL 本身带日期，这里按特征反解。
DATE_PATTERNS = (
    (re.compile(r"/(\d{4})/(\d{2})/(\d{2})/"), (1, 2, 3)),
    (re.compile(r"/(\d{4})-(\d{2})-(\d{2})/"), (1, 2, 3)),
    (re.compile(r"/(\d{4})/(\d{2})(\d{2})/"), (1, 2, 3)),
    (re.compile(r"/n1/(\d{4})/(\d{2})(\d{2})/"), (1, 2, 3)),
    # 20261204 紧凑形态：/articles/20261204/、/story20261204-、_20261204_
    (re.compile(r"/(\d{4})(\d{2})(\d{2})[-/]"), (1, 2, 3)),
    (re.compile(r"story(\d{4})(\d{2})(\d{2})-"), (1, 2, 3)),
    # /2026_12_04_123456.shtml（观察者网形态）
    (re.compile(r"/(\d{4})_(\d{2})_(\d{2})_"), (1, 2, 3)),
    # /article/12345678.html 形态：无法反解日期，返回空
)


def time_from_url(url):
    """从 URL 反解发布时间（YYYY-MM-DD），失败返回 ""。

    年份必须落在合理窗口内（2020-2030），否则视为误判：
      · /atcl/nxt/info/18/... 里的 "18" 是章节号不是年份
      · 一些站点用两位数年份表示更早的存档文章
    """
    for pat, (yi, mi, di) in DATE_PATTERNS:
        m = pat.search(url)
        if not m:
            continue
        try:
            y, mo, d = int(m.group(yi)), int(m.group(mi)), int(m.group(di))
            if not (2020 <= y <= 2030 and 1 <= mo <= 12 and 1 <= d <= 31):
                continue
            return f"{y:04d}-{mo:02d}-{d:02d}"
        except (ValueError, IndexError):
            continue
    return ""


def fetch(url, timeout=20):
    for i in range(2):
        try:
            req = Request(url, headers={
                "User-Agent": UA,
                "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8,ja;q=0.7",
                "Accept-Encoding": "gzip",
            })
            with urlopen(req, timeout=timeout) as r:
                raw = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
                cs = r.headers.get_content_charset() or "utf-8"
                return r.geturl(), raw.decode(cs, "ignore")
        except (HTTPError, URLError, TimeoutError, ssl.SSLError):
            if i == 0:
                time.sleep(1.2)
    return url, ""


def clean(s):
    s = re.sub(r"<[^>]+>", " ", s or "")
    s = (s.replace("&nbsp;", " ").replace("&amp;", "&").replace("&quot;", '"')
          .replace("&#39;", "'").replace("&lt;", "<").replace("&gt;", ">"))
    return re.sub(r"\s+", " ", s).strip()


def same_site(host, netloc):
    h = host.replace("www.", "")
    n = netloc.replace("www.", "")
    if h in n:
        return True
    alias = {"zaobao.com.sg": "zaobao.com"}
    return bool(alias.get(h) and alias[h] in n)


def extract(base, html, host):
    pats = [re.compile(p) for p in RULES.get(host, [])]
    seen, out = set(), []
    for m in re.finditer(r'<a\s[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', html, re.I | re.S):
        href, text = m.group(1), clean(m.group(2))
        text = re.sub(r"^(\d+\s*(分前|時間前|小时前|分钟前|天前|秒前))\s*", "", text)
        if len(text) < 6 or href.startswith(("#", "javascript:", "mailto:")):
            continue
        full = urljoin(base, href).split("?")[0]
        u = urlparse(full)
        if not same_site(host, u.netloc):
            continue
        if NAV.search(u.path):
            continue
        ok = any(p.search(u.path) for p in pats) if pats else (
            u.path.count("/") >= 2 and (re.search(r"\d{5,}", u.path) or len(u.path) > 40))
        if not ok or full in seen:
            continue
        seen.add(full)
        out.append({"title": text[:120], "url": full, "time": time_from_url(full)})
    return out


def run_one(src, limit):
    host = urlparse(src["url"]).netloc.replace("www.", "")
    base, html = fetch(src["url"])
    if not html:
        return src, [], "获取失败"
    arts = extract(base, html, host)[:limit]
    if not arts:
        return src, [], "未匹配到文章链接"
    return src, arts, f"{len(arts)} 条"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--survey", default="survey-result.json")
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--out", default="list-digest")
    a = ap.parse_args()

    rows = json.load(open(a.survey, encoding="utf-8"))
    srcs = [r for r in rows if r.get("verdict") == "列表可解析"]
    print(f"列表来源：{len(srcs)} 个", file=sys.stderr)

    res = []
    with ThreadPoolExecutor(a.workers) as pool:
        futs = [pool.submit(run_one, s, a.limit) for s in srcs]
        done = 0
        for f in futs:
            src, arts, note = f.result()
            res.append({"name": src["name"], "url": src["url"], "group": src["group"],
                        "region": src["region"], "items": arts, "note": note})
            done += 1
            print(f"[{done:>2}/{len(srcs)}] {len(arts):>2} 条  {src['name'][:32]}  {note if not arts else ''}",
                  file=sys.stderr)

    total = sum(len(r["items"]) for r in res)
    md = [f"# 列表解析速览 · {time.strftime('%Y-%m-%d %H:%M')}", "",
          f"- 来源 {len(srcs)} 个 · 链接 {total} 条", ""]
    for g in dict.fromkeys(r["group"] for r in res):
        md.append(f"## {g}")
        for r in [x for x in res if x["group"] == g]:
            md.append(f"\n### {r['name']}  ·  {r['note']}")
            for it in r["items"]:
                md.append(f"- {it['title']}  \n  {it['url']}")
        md.append("")
    json.dump(res, open(a.out + ".json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    open(a.out + ".md", "w", encoding="utf-8").write("\n".join(md))

    empty = [r for r in res if not r["items"]]
    print("\n" + " = " * 16)
    print(f"  来源 {len(srcs)} · 链接 {total} · 空结果 {len(empty)}")
    for r in empty:
        print(f"    × {r['name']}  {r['note']}")
    print(f"\n  速览：{a.out}.md\n  数据：{a.out}.json")


if __name__ == "__main__":
    main()
