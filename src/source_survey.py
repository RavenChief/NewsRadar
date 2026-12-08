#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
来源普查脚本 —— 对 Chrome 书签里的新闻/科技来源做一次可用性体检。

用途：在开发 NewsRadar 之前，先确认每个来源到底能不能拿到内容、能拿到多少、只能拿标题还是要人工处理。

用法：
    python3 source_survey.py                       # 自动读取 Chrome 账号书签库
    python3 source_survey.py --bookmarks ~/Downloads/bookmarks.html
    python3 source_survey.py --workers 12 --timeout 20
    python3 source_survey.py --only 新闻           # 只查新闻类
    python3 source_survey.py --out survey          # 输出文件前缀

输出：
    <out>.json    机器可读结果（供后续导入配置）
    <out>.md      分组表格报告
"""

import argparse
import gzip
import json
import os
import re
import ssl
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36")

CHROME_DIR = os.path.expanduser("~/Library/Application Support/Google/Chrome/Default")

INCLUDE_FOLDERS = ("新闻", "科技")
EXCLUDE_FOLDERS = ("学习", "网络安全", "学术文献")

BLOCK_HINTS = ["just a moment", "attention required", "access denied", "403 forbidden",
               "验证码", "captcha", "请开启 javascript", "enable javascript and cookies",
               "verify you are human", "unusual traffic"]
PAYWALL_HINTS = ["subscribe to continue", "subscribers only", "sign in to read",
                 "register to continue", "already a subscriber", "订阅后", "付费阅读",
                 "登录后阅读", "成为会员", "开通会员"]

DATE_IN_URL = re.compile(r"(/20\d{2}[/_-]?\d{2}[/_-]?\d{2})|(/article/)|(/news/)|(/story/)", re.I)


# ---------------------------------------------------------------- 书签读取

def load_bookmarks(path=None):
    """按 账号书签库 → 本地书签文件 → 导出 HTML 的顺序读取，返回 (json_like_roots, source)"""
    candidates = []
    if path:
        candidates = [path]
    else:
        candidates = [
            os.path.join(CHROME_DIR, "AccountBookmarks"),
            os.path.join(CHROME_DIR, "Bookmarks"),
        ]

    for p in candidates:
        if not os.path.exists(p):
            continue
        try:
            raw = open(p, "rb").read()
        except PermissionError:
            print(f"[跳过] 无权限读取：{p}", file=sys.stderr)
            continue

        if p.lower().endswith((".html", ".htm")):
            return parse_bookmark_html(raw.decode("utf-8", "ignore")), p

        try:
            return json.loads(raw.decode("utf-8")), p
        except Exception:
            continue

    raise SystemExit(
        "未找到可读的书签数据。\n"
        "请任选一种：\n"
        "  1) 在 Chrome 打开 chrome://bookmarks → 右上角 ⋮ → 导出书签，存为 HTML；\n"
        "     然后运行：python3 source_survey.py --bookmarks ~/Downloads/bookmarks.html\n"
        "  2) 给终端/Trae 开启「完全磁盘访问权限」后重试。"
    )


def parse_bookmark_html(html):
    """从浏览器导出的书签 HTML 中还原出与 Chrome 相同的 roots 结构（够用即可）。"""
    root = {"type": "folder", "name": "root", "children": []}
    stack = [root]
    token = re.compile(r"<(/?dl|dt|h3)[^>]*>|<a\s[^>]*href=\"([^\"]*)\"[^>]*>(.*?)</a>", re.I | re.S)
    for m in token.finditer(html):
        tag = (m.group(1) or "").lower()
        if m.group(2) is not None:
            stack[-1]["children"].append({
                "type": "url", "name": re.sub(r"<[^>]+>", "", m.group(3)).strip(),
                "url": m.group(2),
            })
        elif tag == "dl":
            if m.group(0).startswith("</"):
                if len(stack) > 1:
                    stack.pop()
            else:
                folder = {"type": "folder", "name": "未命名", "children": []}
                stack[-1]["children"].append(folder)
                stack.append(folder)
        elif tag == "h3":
            # H3 出现在其后的 DL 之前，挂到最近一个空文件夹上
            m2 = re.search(r">(.*?)</h3>", m.group(0), re.S)
            if m2 and stack[-1]["children"]:
                last = stack[-1]["children"][-1]
                if last["type"] == "folder" and last["name"] == "未命名":
                    last["name"] = re.sub(r"<[^>]+>", "", m2.group(1)).strip()
    return {"roots": {"bookmark_bar": root}}


def collect_sources(roots, only=None):
    """遍历书签树，只保留新闻/科技文件夹，返回来源列表。"""
    sources = []

    def walk(node, path):
        if node.get("type") == "url":
            group = " · ".join(path[-2:]) if len(path) >= 2 else (path[-1] if path else "")
            if any(x in group for x in EXCLUDE_FOLDERS):
                return
            if not any(x in group for x in INCLUDE_FOLDERS):
                return
            if only and only not in group:
                return
            sources.append({
                "name": node.get("name", "").strip(),
                "url": node.get("url", "").strip(),
                "group": group,
                "path": " / ".join(path),
                "region": infer_region(group, node.get("url", "")),
            })
            return
        for child in node.get("children", []):
            walk(child, path + [node.get("name", "")] if node.get("name") else path)

    for key, v in roots.items():
        if isinstance(v, dict) and v.get("type") == "folder":
            walk(v, [])
    return sources


def infer_region(group, url):
    host = urlparse(url).netloc.lower()
    if "zaobao" in host:
        return "其他华语"
    if "台湾" in group:
        return "台湾地区"
    if "日本" in group:
        return "日本"
    if "中文" in group:
        return "中国大陆"
    if "欧美" in group:
        return "欧美"
    return "其他"


# ---------------------------------------------------------------- 抓取

def make_ctx(verify):
    ctx = ssl.create_default_context()
    if not verify:
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    return ctx


def fetch(url, timeout=15, retries=1):
    """返回 dict(status, body, final_url, elapsed, error, size)"""
    last_err = None
    for attempt in range(retries + 1):
        started = time.time()
        try:
            req = Request(url, headers={
                "User-Agent": UA,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8,ja;q=0.7",
                "Accept-Encoding": "gzip",
                "Connection": "close",
            })
            with urlopen(req, timeout=timeout, context=make_ctx(True)) as r:
                raw = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
                charset = r.headers.get_content_charset() or sniff_charset(raw)
                return {
                    "status": r.status, "body": raw.decode(charset, "ignore"),
                    "final_url": r.geturl(), "size": len(raw),
                    "elapsed": round(time.time() - started, 2), "error": None,
                }
        except ssl.SSLError as e:
            last_err = f"SSL: {e.reason or e}"
            try:
                with urlopen(Request(url, headers={"User-Agent": UA}), timeout=timeout,
                             context=make_ctx(False)) as r:
                    raw = r.read()
                    if r.headers.get("Content-Encoding") == "gzip":
                        raw = gzip.decompress(raw)
                    return {"status": r.status, "body": raw.decode("utf-8", "ignore"),
                            "final_url": r.geturl(), "size": len(raw),
                            "elapsed": round(time.time() - started, 2), "error": "证书链异常(已忽略)"}
            except Exception as e2:
                last_err = f"SSL: {e2}"
        except HTTPError as e:
            body = ""
            try:
                body = e.read().decode("utf-8", "ignore")
            except Exception:
                pass
            return {"status": e.code, "body": body, "final_url": url, "size": len(body),
                    "elapsed": round(time.time() - started, 2), "error": f"HTTP {e.code}"}
        except URLError as e:
            last_err = f"网络: {e.reason}"
        except Exception as e:
            last_err = f"{type(e).__name__}: {e}"
        time.sleep(1.2 * (attempt + 1))
    return {"status": 0, "body": "", "final_url": url, "size": 0,
            "elapsed": round(time.time() - started, 2), "error": last_err}


def sniff_charset(raw):
    head = raw[:2048].decode("ascii", "ignore").lower()
    m = re.search(r'charset=["\']?([a-z0-9_-]+)', head)
    return m.group(1) if m else "utf-8"


# ---------------------------------------------------------------- 解析

def find_feed(html, base):
    for m in re.finditer(r"<link[^>]+>", html, re.I):
        tag = m.group(0)
        if re.search(r'type=["\']application/(rss|atom)\+xml', tag, re.I):
            href = re.search(r'href=["\']([^"\']+)', tag, re.I)
            if href:
                return urljoin(base, href.group(1))
    for m in re.finditer(r'<a[^>]+href=["\']([^"\']*(?:/rss|/feed|\.xml|/atom)[^"\']*)["\']', html, re.I):
        return urljoin(base, m.group(1))
    return None


def count_feed_items(xml):
    items = re.findall(r"<item\b", xml, re.I) + re.findall(r"<entry\b", xml, re.I)
    titles = re.findall(r"<title[^>]*>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>", xml, re.I | re.S)
    return len(items), [clean_text(t) for t in titles[:4]]


def article_links(html, base):
    """首页里像文章的链接：有一定标题长度、路径有层级。"""
    seen, out = set(), []
    for m in re.finditer(r'<a\s[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', html, re.I | re.S):
        href, text = m.group(1), clean_text(m.group(2))
        if len(text) < 10 or href.startswith(("#", "javascript:", "mailto:")):
            continue
        full = urljoin(base, href)
        host = urlparse(full).netloc
        if urlparse(base).netloc.replace("www.", "") not in host:
            continue
        path = urlparse(full).path
        if path.count("/") < 2 or path.rstrip("/") in ("", "/news", "/index.html"):
            continue
        if full in seen:
            continue
        seen.add(full)
        out.append({"title": text[:80], "url": full})
    return out


def clean_text(s):
    s = re.sub(r"<[^>]+>", "", s or "")
    s = re.sub(r"&nbsp;|&amp;|&quot;|&#\d+;", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def guess_lang(text):
    sample = text[:20000]
    ja = len(re.findall(r"[\u3040-\u30ff]", sample))
    zh = len(re.findall(r"[\u4e00-\u9fff]", sample))
    if ja > 60 and ja > zh * 0.3:
        return "日文"
    if zh > 100:
        return "中文"
    return "英文"


# ---------------------------------------------------------------- 单源体检

def probe(src, timeout):
    t0 = time.time()
    home = fetch(src["url"], timeout=timeout)
    res = dict(src)
    res.update({"status": home["status"], "elapsed": home["elapsed"],
                "bytes": home["size"], "error": home["error"], "feed": None,
                "feed_items": 0, "article_links": 0, "paywall": False,
                "blocked": False, "lang": "", "samples": [], "verdict": ""})

    if home["status"] == 0:
        res["verdict"] = "不可达"
        res["note"] = home["error"] or "连接失败"
        return res

    body = home["body"]
    low = body.lower()
    res["blocked"] = any(h in low for h in BLOCK_HINTS)
    res["paywall"] = any(h in low for h in PAYWALL_HINTS)
    res["lang"] = guess_lang(body)

    if home["status"] >= 400:
        res["verdict"] = "被拦截" if res["blocked"] else f"HTTP {home['status']}"
        return res
    if len(body) < 2000 and res["blocked"]:
        res["verdict"] = "被拦截"
        return res

    feed = find_feed(body, home["final_url"])
    if not feed:
        for suffix in ("/rss", "/feed"):
            cand = urljoin(home["final_url"], suffix)
            f = fetch(cand, timeout=min(timeout, 10), retries=0)
            head = f["body"][:2000].lower()
            if f["status"] == 200 and ("<rss" in head or "<feed" in head):
                feed = cand
                break
    if feed:
        f = fetch(feed, timeout=min(timeout, 12), retries=0)
        if f["status"] == 200:
            n, titles = count_feed_items(f["body"])
            res.update({"feed": feed, "feed_items": n, "samples": titles})
            if n > 0:
                res["verdict"] = "RSS可用"
                res["note"] = f"最新 {n} 条"
                return res

    links = article_links(body, home["final_url"])
    res["article_links"] = len(links)
    res["samples"] = [x["title"] for x in links[:4]]
    if len(links) >= 8:
        res["verdict"] = "列表可解析"
        res["note"] = f"首页可识别 {len(links)} 条文章链接"
    elif len(links) >= 3:
        res["verdict"] = "弱列表"
        res["note"] = f"仅识别 {len(links)} 条，需定制规则"
    else:
        res["verdict"] = "需人工"
        res["note"] = "首页未发现可用列表，可能依赖 JS 渲染"
    if res["paywall"]:
        res["note"] += "；页面含订阅提示"
    return res


# ---------------------------------------------------------------- 报告

ORDER = ["RSS可用", "列表可解析", "弱列表", "需人工", "被拦截", "不可达"]
GROUP_ORDER = ["新闻类 · 欧美综合新闻", "新闻类 · 日本新闻媒体", "新闻类 · 中文新闻媒体",
               "新闻类 · 台湾地区新闻媒体", "科技类 · 欧美硬核科技·汽车工程",
               "科技类 · 日本科技与汽车产业"]


def rank(verdict):
    return ORDER.index(verdict) if verdict in ORDER else 90


def write_markdown(results, path, bookmark_path):
    counts = {}
    for r in results:
        counts[r["verdict"]] = counts.get(r["verdict"], 0) + 1
    total = len(results)

    lines = ["# 来源普查报告", "",
             f"- 来源数：{total}",
             f"- 书签来源：`{bookmark_path}`",
             f"- 生成时间：{time.strftime('%Y-%m-%d %H:%M')}", ""]

    lines += ["## 汇总", "", "| 结论 | 数量 | 占比 |", "| --- | ---: | ---: |"]
    for k in ORDER:
        if counts.get(k):
            lines.append(f"| {k} | {counts[k]} | {counts[k] * 100 // total}% |")
    for k, v in counts.items():
        if k not in ORDER:
            lines.append(f"| {k} | {v} | {v * 100 // total}% |")
    lines.append("")

    groups = {}
    for r in results:
        groups.setdefault(r["group"], []).append(r)
    for g in sorted(groups, key=lambda x: GROUP_ORDER.index(x) if x in GROUP_ORDER else 99):
        rows = groups[g]
        lines += [f"## {g}（{len(rows)}）", "",
                  "| 来源 | 结论 | 方式/条目 | 语言 | 耗时 | 备注 |",
                  "| --- | --- | --- | --- | ---: | --- |"]
        for r in sorted(rows, key=lambda x: rank(x["verdict"])):
            how = r["feed"] or r["url"]
            detail = f"{r['feed_items']} 条" if r["feed_items"] else (
                f"{r['article_links']} 链接" if r["article_links"] else "—")
            note = (r.get("note") or "").replace("|", "/")
            lines.append(f"| [{r['name']}]({r['url']}) | {r['verdict']} | {detail} | "
                         f"{r['lang']} | {r['elapsed']}s | {note} |")
        lines.append("")

    open(path, "w", encoding="utf-8").write("\n".join(lines))


def main():
    ap = argparse.ArgumentParser(description="新闻/科技来源可用性普查")
    ap.add_argument("--bookmarks", help="书签文件路径（Chrome 的 AccountBookmarks/Bookmarks，或导出的 HTML）")
    ap.add_argument("--workers", type=int, default=10)
    ap.add_argument("--timeout", type=int, default=15)
    ap.add_argument("--only", help="只查包含该关键词的分组，如 新闻 / 科技 / 日本")
    ap.add_argument("--out", default="survey-result")
    args = ap.parse_args()

    roots_doc, bm_path = load_bookmarks(args.bookmarks)
    sources = collect_sources(roots_doc["roots"], only=args.only)
    if not sources:
        raise SystemExit("没有匹配到任何来源，检查 --only 关键词或书签结构。")

    print(f"书签：{bm_path}", file=sys.stderr)
    print(f"来源：{len(sources)} 个，并发 {args.workers}，超时 {args.timeout}s\n", file=sys.stderr)

    results, done = [], 0
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(probe, s, args.timeout): s for s in sources}
        for fut in as_completed(futures):
            r = fut.result()
            results.append(r)
            done += 1
            print(f"[{done:>2}/{len(sources)}] {r['verdict']:<6} {r['name'][:38]}", file=sys.stderr)

    order = {g: i for i, g in enumerate(GROUP_ORDER)}
    results.sort(key=lambda r: (order.get(r["group"], 99), rank(r["verdict"])))

    json_path = f"{args.out}.json"
    md_path = f"{args.out}.md"
    json.dump(results, open(json_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    write_markdown(results, md_path, bm_path)

    counts = {}
    for r in results:
        counts[r["verdict"]] = counts.get(r["verdict"], 0) + 1
    print("\n" + " = " * 18)
    for k in ORDER:
        if counts.get(k):
            print(f"  {k:<8} {counts[k]:>3}")
    print(f"\n  报告：{md_path}\n  数据：{json_path}")


if __name__ == "__main__":
    main()
