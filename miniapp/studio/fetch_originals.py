#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""抓取今日最热 20 条事件的「原文正文 + 配图」。

用途有两个：
  1. 事件多源差异比对：拿到每家源站的真实正文，才能比「谁说了什么、谁没说」；
  2. 配图：从源网页的 og:image / twitter:image / 正文大图里取，不生成图片。

产出：
  studio/originals/{eventId}.json   每条事件下各源站的标题、正文节选、图片地址
  assets/hot20/{eventId}.jpg        压缩后的封面图（本地，小程序可直接引用）

用法：
    python3 studio/fetch_originals.py             # 全部 20 条
    python3 studio/fetch_originals.py --only c042,c270
    python3 studio/fetch_originals.py --text-only  # 只抓正文，不下图
"""
from __future__ import annotations

import argparse
import gzip
import html as htmllib
import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from pathlib import Path

STUDIO = Path(__file__).resolve().parent
APP = STUDIO.parent
CONTENT = STUDIO / "content.json"
ORIG_DIR = STUDIO / "originals"
IMG_DIR = APP / "assets" / "hot20"

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36")

TAG_RE = re.compile(r"<[^>]+>")
P_RE = re.compile(r"<p[^>]*>(.*?)</p>", re.S | re.I)
SCRIPT_RE = re.compile(r"<(script|style|noscript|svg|iframe)[^>]*>.*?</\1>", re.S | re.I)
META_RE = re.compile(r"<meta\b[^>]*>", re.I)
ATTR_RE = re.compile(r'([\w:.-]+)\s*=\s*"([^"]*)"|([\w:.-]+)\s*=\s*\'([^\']*)\'')


# ---------------------------------------------------------------- 网络

def fetch(url: str, timeout: int = 25) -> tuple[str, dict]:
    """返回 (html, headers)。失败抛异常。"""
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8,ja;q=0.7,de;q=0.6",
        "Accept-Encoding": "gzip, deflate",
        "Referer": "https://www.google.com/",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        enc = (resp.headers.get("Content-Encoding") or "").lower()
        if "gzip" in enc:
            raw = gzip.decompress(raw)
        elif "deflate" in enc:
            raw = zlib.decompress(raw, -zlib.MAX_WBITS)
        ctype = resp.headers.get("Content-Type", "")
        charset = "utf-8"
        m = re.search(r"charset=([\w-]+)", ctype, re.I)
        if m:
            charset = m.group(1)
        else:
            m2 = re.search(rb'<meta[^>]+charset=["\']?([\w-]+)', raw[:4000], re.I)
            if m2:
                charset = m2.group(1).decode("ascii", "ignore")
        try:
            text = raw.decode(charset, "ignore")
        except LookupError:
            text = raw.decode("utf-8", "ignore")
        return text, dict(resp.headers)


JINA = "https://r.jina.ai/"


def fetch_jina(url: str, timeout: int = 60) -> tuple[str, str] | None:
    """直连被 403/401/405 或超时挡住时，走 r.jina.ai 阅读代理。

    返回 (markdown, 原文标题)；失败返回 None。
    """
    try:
        req = urllib.request.Request(JINA + url, headers={"User-Agent": UA,
                                                          "Accept": "text/plain"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            text = resp.read().decode("utf-8", "ignore").lstrip("\ufeff")
    except Exception:
        return None
    m = re.search(r"^Title:\s*(.+)$", text, re.M)
    return text, (m.group(1).strip() if m else "")


def md_text(md: str) -> str:
    """把 jina 返回的 markdown 收成正文纯文本 + 图片候选。"""
    body = md.split("Markdown Content:", 1)[-1]
    imgs = re.findall(r"!\[[^\]]*\]\((https?://[^)\s]+)", body)
    body = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", body)      # 去图片语法
    body = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", body)   # 链接留文字
    body = re.sub(r"^\s{0,3}[#>|*\-]{1,6}\s?", "", body, flags=re.M)
    body = re.sub(r"\n{2,}", "\n", body)
    return body.strip(), imgs


BAD_IMG_HOST = ("bat.bing.com", "google-analytics", "doubleclick", "googletagmanager",
                "facebook.com/tr", "scorecardresearch", "quantserve")

# 站内模板图 / 占位图 / 二维码：看着是图片，其实是台标或空白底，贴上去比没有更糟
JUNK_IMG = ("facebook-default", "shareimg", "otherentitiestemplates", "chrome/programs/logos",
            "npr-logo", "ewm.png", "qrcode", "qr-code", "/common/img/", "logo.svg",
            "/logo.", "_logo", "placeholder", "default-wide", "avatar", "icon-", "/blank.",
            "weixin_code", "code.jpg", "/qrcode", "share_", "sns_",
            "tesecode", "file/homepage/images", "templet", "photoalbum/page")


def ok_img_url(u: str) -> bool:
    """挡掉广告像素、站内模板图、以及文件名里写着「145_97」这种小缩略图的。"""
    if not u or u.startswith("data:"):
        return False
    low = u.lower()
    if any(b in low for b in BAD_IMG_HOST + JUNK_IMG):
        return False
    # 财新的 file.caixin.com 全是二维码/分享底图，正文图只在 img.caixin.com 上
    if low.startswith("https://file.caixin.com") or low.startswith("http://file.caixin.com"):
        return False
    if re.search(r"/(?:[^/]*code[^/]*)\.(?:png|jpe?g)$", low):
        return False
    m = re.search(r"_(\d{2,4})_(\d{2,4})\.(?:jpe?g|png|webp)", low)
    if m and int(m.group(1)) < 320:
        return False
    return u.startswith("http")


# 直连打不开时的等价域名（新华网正文只在 news.cn 上给静态 HTML）
MIRROR = [("www.xinhuanet.com", "www.news.cn")]


def mirrors(url: str) -> list[str]:
    out = []
    for a, b in MIRROR:
        if a in url:
            out.append(url.replace(a, b))
    return out


def fetch_binary(url: str, timeout: int = 30) -> tuple[bytes, str] | None:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": "https://www.google.com/"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read(), resp.headers.get("Content-Type", "")
    except Exception:
        return None


# ---------------------------------------------------------------- 解析

def metas(html: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for tag in META_RE.findall(html):
        attrs = {}
        for m in ATTR_RE.finditer(tag):
            k = (m.group(1) or m.group(3) or "").lower()
            v = m.group(2) if m.group(1) else m.group(4)
            attrs[k] = htmllib.unescape(v or "")
        key = (attrs.get("property") or attrs.get("name") or "").lower()
        if key and "content" in attrs:
            out.setdefault(key, attrs["content"])
    return out


def clean_text(fragment: str) -> str:
    fragment = SCRIPT_RE.sub(" ", fragment)
    fragment = TAG_RE.sub(" ", fragment)
    fragment = htmllib.unescape(fragment)
    fragment = re.sub(r"\s+", " ", fragment).strip()
    return fragment


def paragraphs(html: str) -> list[str]:
    body = SCRIPT_RE.sub(" ", html)
    ps = []
    for frag in P_RE.findall(body):
        t = clean_text(frag)
        # 过滤导航 / 版权 / cookie 之类碎片
        if len(t) < 40:
            continue
        if re.search(r"(cookie|subscribe|newsletter|sign up|all rights reserved|"
                     r"关注我们|点击下载|版权所有)", t, re.I):
            continue
        ps.append(t)
    return ps


def article(html: str) -> tuple[str, str, str]:
    m = metas(html)
    title = m.get("og:title") or ""
    if not title:
        mt = re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I)
        title = clean_text(mt.group(1)) if mt else ""
    og = (m.get("og:image:secure_url") or m.get("og:image") or
          m.get("twitter:image") or m.get("twitter:image:src") or "")
    ps = paragraphs(html)
    return title, og, "\n\n".join(ps)


def guess_lang(url: str, html: str) -> str:
    m = re.search(r'<html[^>]+lang=["\']([\w-]+)', html, re.I)
    if m:
        return m.group(1).lower()
    return ""


# ---------------------------------------------------------------- 图片

def shrink(src: Path, dst: Path, width: int = 750) -> bool:
    """sips 压缩；失败则原样拷贝。"""
    try:
        subprocess.run(["sips", "-Z", str(width), "-s", "format", "jpeg",
                        "-s", "formatOptions", "68", str(src), "--out", str(dst)],
                       check=True, capture_output=True, timeout=40)
        return True
    except Exception:
        try:
            dst.write_bytes(src.read_bytes())
            return True
        except Exception:
            return False


def grab_image(event_id: str, cands: list[str]) -> dict:
    """按优先级试每个候选图，成功即返回 {path, bytes, w}。"""
    IMG_DIR.mkdir(parents=True, exist_ok=True)
    for url in cands:
        if not url or url.startswith("data:"):
            continue
        if url.startswith("//"):
            url = "https:" + url
        got = fetch_binary(url)
        if not got:
            continue
        blob, ctype = got
        if not ctype.lower().startswith("image") or len(blob) < 6000:
            continue
        tmp = IMG_DIR / f".{event_id}.tmp"
        tmp.write_bytes(blob)
        out = IMG_DIR / f"{event_id}.jpg"
        if not shrink(tmp, out):
            tmp.unlink(missing_ok=True)
            continue
        tmp.unlink(missing_ok=True)
        size = out.stat().st_size
        if size < 4000:
            out.unlink(missing_ok=True)
            continue
        return {"local": f"/assets/hot20/{event_id}.jpg", "bytes": size, "from": url}
    return {}


# ---------------------------------------------------------------- 主流程

def daynum(s: str) -> int:
    m = re.search(r"(20\d{2})[-/]?(\d{2})[-/]?(\d{2})", s or "")
    return int("".join(m.groups())) if m else 0


def drop_stale(cands: list[str], links: list[dict]) -> list[str]:
    """旧图清理：图片 URL 里的日期若比任何一篇原文都早两年以上，判定为「相关阅读」旧图。

    og:image 也照查——财新把 og 指到了往期专题图上，照搬会张冠李戴。
    """
    arts = [daynum(l.get("url", "")) for l in links]
    arts = [d for d in arts if d]
    if not arts:
        return cands
    keep = []
    for u in cands:
        d = daynum(u)
        if d and all(abs(d - a) > 20000 for a in arts):
            continue
        keep.append(u)
    return keep


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    ap.add_argument("--text-only", action="store_true")
    ap.add_argument("--max-links", type=int, default=6,
                    help="每条事件最多读几篇原文（默认 6，够做多源比对）")
    args = ap.parse_args()

    data = json.loads(CONTENT.read_text(encoding="utf-8"))
    hot = data.get("hot20") or []
    want = {x.strip() for x in args.only.split(",") if x.strip()}
    ORIG_DIR.mkdir(parents=True, exist_ok=True)

    report = []
    for n, item in enumerate(hot, 1):
        eid = item.get("id")
        if want and eid not in want:
            continue
        links = item.get("links") or []
        if not links and item.get("url"):
            links = [{"url": item["url"], "source": item.get("sources", [""])[0],
                      "title": item.get("titleEn") or item.get("title")}]
        arts, fail = [], []
        img_cands: list[str] = []
        for link in links[: args.max_links]:
            url = link.get("url") or ""
            if not url:
                continue
            doc, err, used = "", None, url
            for cand in [url] + mirrors(url):
                try:
                    doc, _ = fetch(cand)
                    used = cand
                    break
                except Exception as e:  # noqa: BLE001
                    err = f"{type(e).__name__}: {e}"
            ti, og, body = article(doc) if doc else ("", "", "")
            # 直连拿到的东西太少（付费墙/反爬给了空壳）→ 走代理补一次
            if len(body.split()) < 150:
                for cand in [used] + mirrors(url):
                    got = fetch_jina(cand)
                    if not got:
                        continue
                    md, jtitle = got
                    jtext, jimgs = md_text(md)
                    if len(jtext.split()) > len(body.split()):
                        body, ti = jtext, (ti or jtitle)
                    img_cands.extend([u for u in jimgs if ok_img_url(u)][:3])
                    if body:
                        err = None
                        break
            if body:
                if og and ok_img_url(og):
                    img_cands.insert(0, og)
                # 末位兜底：正文里的大图（og 缺失时靠它）
                # 新华网正文页里混着大量「相关推荐」配图，串图概率极高 —— 只认 og，不兜底
                if not re.search(r"xinhuanet\.com|news\.cn", used):
                    art_day = re.search(r"(20\d{2})[-/]?(\d{2})[-/]?(\d{2})", used)
                    for m in re.finditer(r'<img[^>]+src="([^"]+)"', doc):
                        u = urllib.parse.urljoin(used, htmllib.unescape(m.group(1)))
                        if not ok_img_url(u) or u in img_cands:
                            continue
                        # 正文页底部的「相关阅读」会挂几年前的旧图（财新尤其多）
                        img_day = re.search(r"(20\d{2})[-/]?(\d{2})[-/]?(\d{2})", u)
                        if art_day and img_day:
                            a = int("".join(art_day.groups()))
                            b = int("".join(img_day.groups()))
                            if abs(a - b) > 20000:      # 差出两年以上，当旧图丢掉
                                continue
                        img_cands.append(u)
                arts.append({
                    "source": link.get("source"),
                    "url": url,
                    "rssTitle": link.get("title"),
                    "title": ti,
                    "lang": guess_lang(url, doc),
                    "words": len(body.split()),
                    "text": body[:6000],
                })
            else:
                fail.append({"url": url, "source": link.get("source"),
                             "err": err or "empty"})
        img = {}
        if not args.text_only:
            # 首图优先用「主页那篇」（url 字段），再退到其它源
            img = grab_image(eid, drop_stale(img_cands, links))
            stale = IMG_DIR / f"{eid}.jpg"
            if not img and stale.exists():
                stale.unlink()   # 上一轮选中的图这轮被判定不能用，别留在包里
        rec = {"id": eid, "title": item.get("title"), "articles": arts,
               "failed": fail, "image": img}
        (ORIG_DIR / f"{eid}.json").write_text(
            json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
        ok_img = img.get("bytes", 0)
        print(f"[{n}/20] {eid} 原文 {len(arts)}/{min(len(links), args.max_links)} 篇 "
              f"失败 {len(fail)}  图 {'%dKB' % (ok_img // 1024) if ok_img else '—'}")
        report.append({"id": eid, "ok": len(arts), "fail": len(fail), "img": bool(img)})
        time.sleep(0.4)

    (ORIG_DIR / "_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n完成：{len(report)} 条事件，"
          f"{sum(r['ok'] for r in report)} 篇正文，"
          f"{sum(1 for r in report if r['img'])} 张图")
    return 0


if __name__ == "__main__":
    sys.exit(main())
