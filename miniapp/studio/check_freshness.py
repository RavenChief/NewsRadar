#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""时效性检查与时间补全。

背景：
  · 列表页抓取（list-digest.json）没有记录发布时间，导致 222/424 条缺时间。
  · 本脚本从各来源的 RSS feed 重新抓取 pubDate，按 URL 回填缺时间的条目。

用法:
    python3 studio/check_freshness.py            # 只检查，不改数据
    python3 studio/check_freshness.py --fill     # 抓 RSS 回填时间
    python3 studio/check_freshness.py --fill --max-age 30   # 同时按天数过滤

输出：
    studio/freshness.json  —— 每条的时间、年龄、时效等级
"""
from __future__ import annotations

import argparse
import json
import re
import ssl
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parent.parent
CONTENT = ROOT / "studio" / "content.json"
RSS = Path("/Users/ericzhang/Raven_projects/temp_20261203_01/rss-digest.json")
OUT = ROOT / "studio" / "freshness.json"

TRACKING = {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
            "fbclid", "gclid", "sref", "cmp", "ito", "ocid", "CMP",
            # RSS 附加的追踪参数
            "at_medium", "at_campaign", "at_custom1", "at_custom2", "at_custom3",
            "at_custom4", "at_link_id", "at_link_name", "at_link_type"}

# 同一媒体的域名变体（RSS 与列表页域名常不一致）
DOMAIN_ALIAS = {
    "bbc.co.uk": "bbc.com",
    "bbci.co.uk": "bbc.com",
    "feeds.bbci.co.uk": "bbc.com",
    "feeds.bbci.co.uk": "bbc.com",
    "m.bbc.com": "bbc.com",
    "www.bbc.com": "bbc.com",
    "edition.cnn.com": "cnn.com",
    "amp.cnn.com": "cnn.com",
    "mobile.cnn.com": "cnn.com",
}

# 时效等级（按天数）
FRESH_DAYS = 3      # 新鲜
STALE_DAYS = 14     # 稍旧


def norm_url(u: str) -> str:
    """归一化 URL：去协议差异、去追踪参数、去锚点、域名别名归一。

    域名别名很关键：RSS 用 bbc.co.uk，列表页用 bbc.com，不归一会匹配不上。
    """
    if not u:
        return ""
    p = urlsplit(u.strip())
    q = sorted((k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
               if k not in TRACKING)
    host = p.netloc.lower()
    # 去掉 www 前缀后查别名
    bare = host[4:] if host.startswith("www.") else host
    host = DOMAIN_ALIAS.get(bare, DOMAIN_ALIAS.get(host, bare))
    path = p.path.rstrip("/") or "/"
    return urlunsplit(("https", host, path, urlencode(q), ""))


def parse_time(t: str | None) -> datetime | None:
    """解析时间戳，统一为带时区的 UTC。

    注意：URL 反解出来的是「YYYY-MM-DD」这类 naive 日期，
    这里统一补 UTC 时区，否则与 aware datetime 相减会抛 TypeError。
    """
    if not t:
        return None
    raw = t.strip()
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        # 纯日期：YYYY-MM-DD
        try:
            dt = datetime.strptime(raw[:10], "%Y-%m-%d")
        except ValueError:
            return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


DATE_RE = re.compile(
    r"<(pubDate|published|updated|dc:date)[^>]*>(.*?)</\1>", re.S | re.I)
LINK_RE = re.compile(r"<link[^>]*>(.*?)</link>", re.S | re.I)
GUID_RE = re.compile(r"<guid[^>]*>(.*?)</guid>", re.S | re.I)

# 网页元数据里的发布时间（RSS 未命中时的兜底）
META_PATTERNS = [
    re.compile(r'"datePublished"\s*:\s*"([^"]+)"'),
    re.compile(r'"dateModified"\s*:\s*"([^"]+)"'),
    re.compile(r'property="article:published_time"\s+content="([^"]+)"'),
    re.compile(r'<meta[^>]+property="og:published_time"[^>]+content="([^"]+)"'),
    re.compile(r'<time[^>]+datetime="([^"]+)"'),
]


def parse_rss_datetime(text: str) -> datetime | None:
    """解析 RSS 常见日期格式。"""
    text = text.strip()
    if not text:
        return None
    # RFC 822: Mon, 07 Dec 2026 02:28:30 -0500
    for fmt in ("%a, %d %b %Y %H:%M:%S %z", "%a, %d %b %Y %H:%M:%S %Z",
                "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d %H:%M:%S"):
        try:
            dt = datetime.strptime(text, fmt)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def fetch_feed_times(feed_url: str, timeout: int = 25) -> dict[str, datetime]:
    """抓取 RSS，解析出 {url: 发布时间}。"""
    if not feed_url or feed_url.startswith("http://localhost"):
        return {}
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    try:
        req = urllib.request.Request(
            feed_url, headers={"User-Agent": "Mozilla/5.0 (NewsRadar freshness check)"})
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
            body = r.read().decode("utf-8", errors="ignore")
    except Exception:  # noqa: BLE001 - 单个 feed 失败不应中断整体
        return {}

    out: dict[str, datetime] = {}
    # 按 item 块切分
    for block in re.findall(r"<item\b.*?</item>|<entry\b.*?</entry>", body, re.S | re.I):
        dm = DATE_RE.search(block)
        if not dm:
            continue
        dt = parse_rss_datetime(dm.group(2))
        if not dt:
            continue
        lm = LINK_RE.search(block) or GUID_RE.search(block)
        if not lm:
            continue
        link = lm.group(1).strip()
        if not link:
            continue
        out[norm_url(link)] = dt
    return out


def fetch_page_time(url: str, timeout: int = 45) -> datetime | None:
    """抓网页元数据取发布时间。RSS 未命中时的兜底。

    注意：慢站（华盛顿邮报等）read 阶段容易超时，所以：
      · 超时放宽到 45s
      · 分块读取，只读前 400KB
      · 失败重试一次
    """
    if not url or not url.startswith("http"):
        return None
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Accept": "text/html,application/xhtml+xml",
    }
    body = ""
    for attempt in range(2):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
                # 分块读取，只取前 400KB
                chunks = []
                total = 0
                while total < 400_000:
                    chunk = r.read(64_000)
                    if not chunk:
                        break
                    chunks.append(chunk)
                    total += len(chunk)
                body = b"".join(chunks).decode("utf-8", errors="ignore")
            break
        except Exception:  # noqa: BLE001 - 单页失败不应中断整体
            if attempt == 1:
                return None
            time.sleep(1)
    if not body:
        return None
    for pat in META_PATTERNS:
        m = pat.search(body)
        if m:
            dt = parse_time(m.group(1))
            if dt:
                return dt
    return None


def collect_feeds() -> dict[str, str]:
    """来源 → RSS feed 地址。"""
    if not RSS.exists():
        return {}
    data = json.loads(RSS.read_text(encoding="utf-8"))
    feeds: dict[str, str] = {}
    for g in data:
        name = g.get("name", "")
        feed = g.get("feed", "")
        if name and feed:
            feeds.setdefault(name, feed)
    return feeds


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fill", action="store_true", help="从 RSS 回填缺失时间")
    ap.add_argument("--max-age", type=int, default=0, help="超过 N 天的条目视为过期（0=不筛选）")
    ap.add_argument("--workers", type=int, default=6)
    a = ap.parse_args()

    content = json.loads(CONTENT.read_text(encoding="utf-8"))
    news = content["news"]
    now = datetime.now(timezone.utc)

    # 1) 统计现状
    missing = [n for n in news if not parse_time(n.get("time"))]
    print(f"总条目 {len(news)}｜有时间 {len(news) - len(missing)}｜缺时间 {len(missing)}")

    # 2) 回填
    filled_rss = 0
    filled_page = 0
    if a.fill and missing:
        # --- 第一级：RSS ---
        feeds = collect_feeds()
        print(f"[1/2] RSS feed 数 {len(feeds)}，抓取中…")
        cache: dict[str, dict[str, datetime]] = {}

        def work(feed: str):
            if feed not in cache:
                cache[feed] = fetch_feed_times(feed)
            return feed, cache[feed]

        index: dict[str, datetime] = {}
        with ThreadPoolExecutor(max_workers=a.workers) as pool:
            for _, times in pool.map(work, list(feeds.values())):
                index.update(times)
        print(f"  RSS 解析出 {len(index)} 条带时间的条目")

        for n in missing:
            key = norm_url(n.get("url", ""))
            dt = index.get(key)
            if dt:
                n["time"] = dt.isoformat()
                filled_rss += 1
        print(f"  RSS 回填 {filled_rss} 条")

        # --- 第二级：网页元数据 ---
        still = [n for n in news if not parse_time(n.get("time"))]
        if still:
            print(f"[2/2] 剩余 {len(still)} 条改抓网页元数据…")

            def grab(item: dict[str, Any]):
                return item, fetch_page_time(item.get("url", ""))

            with ThreadPoolExecutor(max_workers=a.workers) as pool:
                for item, dt in pool.map(grab, still):
                    if dt:
                        item["time"] = dt.isoformat()
                        filled_page += 1
            print(f"  网页回填 {filled_page} 条")

        # 写回 content.json
        CONTENT.write_text(
            json.dumps(content, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"已写回 {CONTENT}")
        print(f"合计回填 {filled_rss + filled_page} 条（RSS {filled_rss} + 网页 {filled_page}）")

    # 3) 生成时效报告
    rows = []
    for n in news:
        dt = parse_time(n.get("time"))
        age_days = None
        level = "未知"
        if dt:
            age_days = (now - dt).total_seconds() / 86400
            if age_days <= FRESH_DAYS:
                level = "新鲜"
            elif age_days <= STALE_DAYS:
                level = "稍旧"
            else:
                level = "过期"
        rows.append({
            "id": n["id"],
            "title": n.get("title", ""),
            "source": (n.get("sources") or [""])[0],
            "time": n.get("time", ""),
            "ageDays": round(age_days, 2) if age_days is not None else None,
            "level": level,
            "region": n.get("region", ""),
        })

    counts = Counter(r["level"] for r in rows)
    print("\n时效分布:")
    for k in ("新鲜", "稍旧", "过期", "未知"):
        print(f"  {k}: {counts.get(k, 0)}")

    OUT.write_text(json.dumps({
        "generatedAt": now.isoformat(),
        "counts": dict(counts),
        "rows": rows,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n报告 → {OUT}")

    if a.max_age:
        stale = [r for r in rows if r["ageDays"] is not None and r["ageDays"] > a.max_age]
        print(f"\n超过 {a.max_age} 天的条目 {len(stale)} 条：")
        for r in sorted(stale, key=lambda x: -x["ageDays"])[:20]:
            print(f"  {r['ageDays']:>7.2f}d  {r['source'][:20]:22} {r['title'][:40]}")
    return 0


from collections import Counter  # noqa: E402  (放在末尾避免影响主流程)

if __name__ == "__main__":
    raise SystemExit(main())
