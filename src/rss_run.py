#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""RSS 通道抓取：40 个来源（含 RSSHub 本地代理 AP News）。"""
import argparse, gzip, json, os, re, ssl, sys, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from newsradar_core import configure_proxy

GEPROXY = os.environ.get("GEPROXY", "http://127.0.0.1:17890")

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36")


def fetch(url, timeout=15):
    for attempt in range(2):
        try:
            req = Request(url, headers={"User-Agent": UA, "Accept-Encoding": "gzip"})
            with urlopen(req, timeout=timeout) as r:
                raw = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
                return raw.decode("utf-8", "ignore")
        except (HTTPError, URLError, TimeoutError, ssl.SSLError):
            if attempt == 0:
                time.sleep(1.5)
    return ""


def clean(s):
    s = re.sub(r"<!\[CDATA\[(.*?)\]\]>", r"\1", s or "", flags=re.S)
    s = re.sub(r"<[^>]+>", " ", s)
    s = (s.replace("&nbsp;", " ").replace("&amp;", "&").replace("&quot;", '"')
          .replace("&#39;", "'").replace("&lt;", "<").replace("&gt;", ">"))
    return re.sub(r"\s+", " ", s).strip()


def parse_date(s):
    s = (s or "").strip()
    if not s:
        return None
    try:
        return parsedate_to_datetime(s).astimezone(timezone.utc)
    except Exception:
        pass
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            d = datetime.strptime(s.replace("Z", "+0000") if fmt.endswith("%z") else s, fmt)
            return d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d.astimezone(timezone.utc)
        except Exception:
            continue
    return None


def parse_feed(xml):
    items = []
    blocks = re.findall(r"<item\b.*?</item>", xml, re.S | re.I)
    if not blocks:
        blocks = re.findall(r"<entry\b.*?</entry>", xml, re.S | re.I)
    for b in blocks:
        t = re.search(r"<title[^>]*>(.*?)</title>", b, re.S | re.I)
        l = re.search(r"<link[^>]*>(.*?)</link>", b, re.S | re.I)
        if not l:
            l = re.search(r'<link[^>]*href=["\']([^"\']+)', b, re.I)
        d = re.search(r"<(pubDate|published|updated|dc:date)[^>]*>(.*?)</\1>", b, re.S | re.I)
        s = re.search(r"<(description|summary|content)[^>]*>(.*?)</\1>", b, re.S | re.I)
        link = clean(l.group(1)) if l else ""
        if not link:
            continue
        items.append({
            "title": clean(t.group(1)) if t else "",
            "link": link,
            "time": parse_date(clean(d.group(2)) if d else ""),
            "summary": clean(s.group(2))[:220] if s else "",
        })
    return items


def run_one(src, hours, per_source):
    xml = fetch(src["feed"])
    if not xml:
        return src, [], "获取失败"
    items = parse_feed(xml)
    if not items:
        return src, [], "无条目"
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
    fresh = [i for i in items if i["time"] and i["time"] >= cutoff]
    pick = fresh if fresh else items
    pick = sorted(pick, key=lambda x: x["time"] or datetime.min.replace(tzinfo=timezone.utc),
                  reverse=True)[:per_source]
    return src, pick, ("今日" if fresh else "窗口内无更新，取最新")


def main():
    configure_proxy(GEPROXY, bypass_local=True)
    ap = argparse.ArgumentParser()
    ap.add_argument("--survey", default="survey-result.json")
    ap.add_argument("--hours", type=int, default=48)
    ap.add_argument("--per-source", type=int, default=3)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--out", default="rss-digest")
    a = ap.parse_args()

    rows = json.load(open(a.survey, encoding="utf-8"))
    srcs = [r for r in rows if r.get("feed") and r.get("verdict") == "RSS可用"]
    print(f"RSS 来源：{len(srcs)} 个，时间窗 {a.hours} 小时", file=sys.stderr)

    results, done = [], 0
    with ThreadPoolExecutor(a.workers) as pool:
        futs = [pool.submit(run_one, s, a.hours, a.per_source) for s in srcs]
        for f in futs:
            src, items, note = f.result()
            results.append({"name": src["name"], "url": src["url"], "group": src["group"],
                            "region": src["region"], "feed": src["feed"],
                            "items": [], "note": note,
                            "_items": items})
            done += 1
            print(f"[{done:>2}/{len(srcs)}] {len(items):>2} 条  {src['name'][:34]}", file=sys.stderr)

    total = sum(len(r["_items"]) for r in results)
    groups = {}
    for r in results:
        groups.setdefault(r["group"], []).append(r)

    md = [f"# RSS 速览 · {datetime.now().strftime('%Y-%m-%d %H:%M')}", "",
          f"- RSS 来源 {len(srcs)} 个 · 条目 {total} 条 · 时间窗 {a.hours} 小时", ""]
    for g in groups:
        md.append(f"## {g}")
        for r in groups[g]:
            md.append(f"\n### {r['name']}  ·  {r['note']}")
            for it in r["_items"]:
                t = it["time"].strftime("%m-%d %H:%M") if it["time"] else "时间未知"
                md.append(f"- **{it['title']}**  `{t}`  \n  {it['link']}")
        md.append("")

    for r in results:
        r["items"] = [{"title": i["title"], "link": i["link"],
                       "time": i["time"].isoformat() if i["time"] else None,
                       "summary": i["summary"]} for i in r["_items"]]
        r.pop("_items")

    json.dump(results, open(a.out + ".json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    open(a.out + ".md", "w", encoding="utf-8").write("\n".join(md))

    empty = [r for r in results if not r["items"]]
    print("\n" + " = " * 16)
    print(f"  来源 {len(srcs)} · 条目 {total} · 空结果 {len(empty)}")
    for r in empty:
        print(f"    × {r['name']}  {r['note']}")
    print(f"\n  速览：{a.out}.md\n  数据：{a.out}.json")


if __name__ == "__main__":
    main()
