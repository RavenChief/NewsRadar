#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Reuters 后处理：Google News RSS → 解码原始 Reuters URL + 清理标题后缀。
在 rss_run.py 之后、merge_fetch.py 之前运行。
"""
import json, re, sys, time
import urllib.request

from newsradar_core import configure_proxy

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/158.0.0.0 Safari/537.36"


def decode_gnews_url(gn_url):
    """Google News 跳转链接 → RPC 解码 → 原始 Reuters URL。"""
    try:
        # 1. GET 拿 signature + timestamp
        req = urllib.request.Request(gn_url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=10) as r:
            html = r.read().decode("utf-8", "ignore")
        sg = re.search(r'data-n-a-sg="([^"]+)"', html)
        ts = re.search(r'data-n-a-ts="([^"]+)"', html)
        if not sg or not ts:
            return gn_url

        # 2. 从 URL 提取 guid
        guid = gn_url.rsplit("/", 1)[-1].split("?")[0]

        # 3. RPC 调用
        rpc_payload = [["Fbv4je",
            f'["garturlreq",[["en-US","US",["FINANCE_TOP_INDICES","WEB_TEST_1_0_0"],null,null,1,1,"US:en",null,180,null,null,null,null,null,0,null,null,[1608992183,723341000]],"en-US","US",1,[2,3,4,8],1,0,"655000234",0,0,null,0],"{guid}","{ts.group(1)}","{sg.group(1)}"]',
            None, "generic"]]
        body = f"f.req={json.dumps([rpc_payload])}"
        req2 = urllib.request.Request(
            "https://news.google.com/_/DotsSplashUi/data/batchexecute",
            data=body.encode(),
            headers={"User-Agent": UA, "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"},
        )
        with urllib.request.urlopen(req2, timeout=10) as r:
            resp = r.read().decode("utf-8", "ignore")
        m = re.search(r'https?://[^\s"\'<>\\]+reuters\.com[^\s"\'<>\\]*', resp)
        if m:
            return m.group(0)
    except Exception:
        pass
    return gn_url


def main():
    configure_proxy("http://127.0.0.1:17890")
    rss = json.load(open("rss-digest.json", encoding="utf-8"))
    fixed = 0
    for r in rss:
        if "Reuters" not in r["name"]:
            continue
        for it in r["items"]:
            # 1. 标题去 " - Reuters" 后缀
            title = it.get("title", "")
            title = re.sub(r"\s*-\s*Reuters\s*$", "", title).strip()
            it["title"] = title

            # 2. Google 跳转链接 → 原始 Reuters URL
            link = it.get("link", "")
            if "news.google.com" in link:
                real_url = decode_gnews_url(link)
                it["link"] = real_url
                it["gnews_decoded"] = real_url != link
                fixed += 1
                print(f"  ✅ {title[:50]} → {real_url[:70]}", file=sys.stderr)
                time.sleep(0.5)  # RPC 限速

            # 3. summary 清空（Google News RSS 的 description 只是链接包装）
            it["summary"] = ""

    json.dump(rss, open("rss-digest.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"\n✅ Reuters 后处理完成：{fixed} 条 URL 已解码", file=sys.stderr)


if __name__ == "__main__":
    main()
