#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""小程序实时预览渲染器。

把后台「当前编辑中的内容」（含未保存改动）渲染成小程序首屏的静态 HTML，
供后台的「预览小程序」按钮在新窗口查看。

设计要点：
- 数据源是传入的 content dict（后台内存态），不是磁盘文件 —— 因此预览能反映未保存的改动。
- 视觉复用 app.wxss 真实令牌（rpx → px 0.52 换算），所见即所得。
- 预览只渲染首屏（今日）+ 分类速览 + 频道摘要，保持轻量、秒开。
"""
from __future__ import annotations

import html
import re
from collections import Counter
from pathlib import Path
from typing import Any

import edition

APP = Path(__file__).resolve().parent.parent
RPX = 0.52

# 与 build_channels.py 保持一致的判定信号
GEO_WARS = [
    "战争", "军事", "导弹", "空袭", "停火", "和谈", "冲突", "军队", "部队", "士兵",
    "以色列", "加沙", "乌克兰", "俄罗斯", "北约", "台海", "解放军", "演习", "无人机",
    "制裁", "军演", "防线", "占领", "伤亡", "袭击", "爆炸", "政变", "选举", "议会",
    "外交部", "峰会", "访问", "边境", "军费", "核试验", "斩首", "撤军", "难民",
]
TECH_SIGNALS = [
    "AI", "人工智能", "芯片", "半导体", "算法", "模型", "云计算", "数据中心", "量子",
    "机器人", "自动驾驶", "新能源", "电动车", "电池", "软件", "操作系统", "开源",
    "网络安全", "漏洞", "黑客", "编程", "代码", "苹果", "英伟达", "谷歌", "微软",
    "特斯拉", "比亚迪", "光刻", "卫星", "航天", "火箭", "浏览器", "数据库",
]


def esc(t: Any) -> str:
    return html.escape(str(t or ""), quote=True)


def rpx_to_px(text: str) -> str:
    return re.sub(r"(\d+(?:\.\d+)?)rpx",
                  lambda m: f"{float(m.group(1)) * RPX:.2f}px", text)


def load_css() -> str:
    """提取 app.wxss 的变量与规则，变量搬到 :root 以便预览继承。"""
    css = (APP / "app.wxss").read_text(encoding="utf-8")
    css = re.sub(r"@import[^;]+;", "", css)
    m = re.search(r"page\s*\{", css)
    if m:
        i = m.end()
        depth = 1
        inner: list[str] = []
        while i < len(css) and depth:
            if css.startswith("/*", i):
                end = css.find("*/", i)
                if end < 0:
                    break
                i = end + 2
                continue
            ch = css[i]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    break
            inner.append(ch)
            i += 1
        decls = re.findall(r"(--[a-z0-9-]+\s*:\s*[^;]+;)", "".join(inner))
        css = css[:m.start()] + css[i:] + "\n:root{" + "".join(decls) + "}"
    return rpx_to_px(css)


def is_tech(x: dict[str, Any]) -> bool:
    if x.get("category") == "科技":
        return True
    blob = " ".join([x.get("title", ""), x.get("titleEn", ""),
                     " ".join(x.get("keywords") or [])])
    return sum(1 for w in TECH_SIGNALS if w in blob) >= 2


def is_geo(x: dict[str, Any]) -> bool:
    if x.get("category") == "地缘政治与战争":
        return True
    if x.get("region") in {"中国大陆", "台湾地区", "其他华语"}:
        return True
    blob = " ".join([x.get("title", ""), x.get("titleEn", ""),
                     " ".join(x.get("keywords") or [])])
    return sum(1 for w in GEO_WARS if w in blob) >= 2


def war_score(x: dict[str, Any]) -> int:
    blob = " ".join([x.get("title", ""), x.get("titleEn", ""),
                     " ".join(x.get("keywords") or [])])
    return sum(1 for w in GEO_WARS if w in blob)


def scoped_news(content: dict[str, Any]) -> list[dict[str, Any]]:
    """当期新闻。期次缺失/非法时退回全量，保证后台预览不会因配置问题白屏。"""
    news = content.get("news") or []
    try:
        date = edition.edition_date(content)
    except Exception:
        return news
    scoped = [n for n in news if edition.in_edition(n, date)]
    return scoped or news


def build_payload(content: dict[str, Any]) -> dict[str, Any]:
    """从 content dict 派生预览所需的所有统计与分组。"""
    news = scoped_news(content)
    included = [n for n in news if n.get("included")]
    included.sort(key=lambda n: (n.get("order", 0), n.get("id", "")))

    hot = [n for n in (content.get("hot20") or [])
           if n.get("id") in {x.get("id") for x in news}]
    hot.sort(key=lambda n: (n.get("order", 0), n.get("id", "")))

    cats: dict[str, list[dict[str, Any]]] = {}
    for n in news:
        if n.get("summary"):
            cats.setdefault(n.get("category") or "其他", []).append(n)
    groups = sorted(
        ({"name": k, "items": v, "count": len(v),
          "sourceCount": len({s for x in v for s in (x.get("sources") or [])})}
         for k, v in cats.items()),
        key=lambda g: -g["count"],
    )

    tech = [n for n in news if is_geo(n) is False and is_tech(n)]
    geo = [n for n in news if is_geo(n)]
    kw = Counter()
    for n in tech:
        for k in (n.get("keywords") or []):
            if len(k.strip()) >= 2:
                kw[k.strip()] += 1
    hot_kw = [{"word": k, "count": v} for k, v in kw.most_common(5)]

    sources = content.get("sources") or []
    regions = Counter(n.get("region", "") for n in news if n.get("region"))

    return {
        "included": included,
        "hot": hot,
        "groups": groups,
        "techTotal": len(tech),
        "geoTotal": len(geo),
        "hotKw": hot_kw,
        "sourceCount": len(sources),
        "regions": regions.most_common(6),
        "warTop": sorted(geo, key=war_score, reverse=True)[:6],
    }


def _nrow(idx: str, x: dict[str, Any]) -> str:
    src = (x.get("sources") or [""])[0]
    tags = ""
    if x.get("category"):
        cls = "rtag hot" if x["category"] == "地缘政治与战争" else "rtag"
        tags = f'<span class="{cls}">{esc(x["category"])}</span>'
    url = x.get("url") or ""
    origin = (f'<a class="nrow-origin" href="{esc(url)}" target="_blank" '
              f'rel="noopener noreferrer">原文</a>') if url else ""
    # 封面图：content.json 里存的是 /assets/hot20/xx.jpg，去掉前导斜杠后
    # 无论以文件打开还是 /preview 访问都能相对定位
    img = (x.get("image") or "").lstrip("/")
    thumb = f'<img class="nrow-thumb" src="{esc(img)}" alt="">' if img else ""
    return (f'<div class="nrow"><span class="nrow-idx">{esc(idx)}</span>'
            f'<div class="nrow-body">'
            f'<span class="nrow-title">{esc(x.get("title", ""))}</span>'
            f'<span class="nrow-sum">{esc(x.get("summary", ""))}</span>'
            f'<div class="nrow-meta">{tags}'
            f'<span class="nrow-src">{esc(src)}</span>'
            f'<span class="nrow-sep">|</span><span>{esc(x.get("region", ""))}</span>'
            f'{origin}'
            f'</div></div>{thumb}</div>')


def render(content: dict[str, Any], dirty: bool = False) -> str:
    """渲染预览 HTML。dirty=True 时顶部加未保存提示条。"""
    p = build_payload(content)
    css = load_css()
    meta = content.get("meta") or {}
    news = scoped_news(content)
    try:
        date = edition.edition_date(content)
    except Exception:
        date = meta.get("date", "")
    total = len(news)
    clusters = len({n.get("eventId") or n.get("id") for n in news})

    banner = ""
    if dirty:
        banner = ('<div class="pv-banner">预览基于当前未保存的编辑内容 · '
                  '点击「应用到小程序」后才会写入小程序工程</div>')
    # 头条：优先用 hot 第一条，否则用收录第一条
    lead = p["hot"][0] if p["hot"] else (p["included"][0] if p["included"] else None)
    lead_html = ""
    if lead:
        lead_html = f"""<div class="pv-lead">
  <div class="pv-kicker"><span class="pv-kicker-t">头条</span><span class="pv-kicker-line"></span>
  <span class="pv-kicker-c">{esc(lead.get('category') or '今日焦点')}</span></div>
  <h1 class="pv-lead-title">{esc(lead.get('title', ''))}</h1>
  <p class="pv-lead-sum">{esc(lead.get('summary', ''))}</p>
  <div class="pv-lead-meta"><span class="pv-lead-src">{esc((lead.get('sources') or [''])[0])}</span>
  <span class="pv-lead-dot">·</span><span>{esc(lead.get('region', ''))}</span></div>
</div>"""

    hot_html = ""
    if p["hot"]:
        rows = "".join(_nrow(f"{i+1:02d}", x) for i, x in enumerate(p["hot"][:10]))
        hot_html = (f'<div class="sec-head"><div><span class="sec-name">今日最热</span>'
                    f'<span class="sec-en">Most Read</span></div>'
                    f'<span class="sec-n">{len(p["hot"])} 条</span></div>{rows}')

    ch_html = f"""<div class="sec-head"><div><span class="sec-name">频道</span>
<span class="sec-en">Channels</span></div></div>
<div class="ch-grid">
  <div class="ch-card"><span class="ch-card-k">TECH</span><span class="ch-card-t">科技</span>
  <span class="ch-card-n">{p['techTotal']} 条报道</span>
  {"".join(f'<span class="ch-card-kw">{esc(k["word"])}</span>' for k in p['hotKw'][:3])}</div>
  <div class="ch-card"><span class="ch-card-k">GEO</span><span class="ch-card-t">地缘政治</span>
  <span class="ch-card-n">{p['geoTotal']} 条报道</span>
  <span class="ch-card-kw">战争</span><span class="ch-card-kw">军事</span><span class="ch-card-kw">制裁</span></div>
</div>"""

    cat_html = ""
    for g in p["groups"][:5]:
        rows = "".join(_nrow(str(i + 1), x) for i, x in enumerate(g["items"][:4]))
        cat_html += (f'<div class="cat-group"><div class="cat-head"><div class="cat-rule"></div>'
                     f'<span class="cat-name">{esc(g["name"])}</span>'
                     f'<span class="cat-count">{g["count"]} 条 · {g["sourceCount"]} 家</span></div>'
                     f'{rows}</div>')

    region_html = "".join(
        f'<div class="dp-cell"><span class="dp-num">{c}</span>'
        f'<span class="dp-label">{esc(r)}</span></div>'
        for r, c in p["regions"][:3])

    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>NewsRadar · 小程序预览</title>
<style>
:root {{ --bg:#EFEDE6; --ink:#262B31; --paper-line:#C9C6BA; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; padding:34px 24px 60px; background:#DAD8D0;
  font-family:-apple-system,"PingFang SC","Helvetica Neue",sans-serif; }}
.pv-wrap {{ max-width:1400px; margin:0 auto; }}
.pv-head {{ display:flex; align-items:flex-end; justify-content:space-between;
  gap:20px; margin-bottom:22px; flex-wrap:wrap; }}
.pv-head h1 {{ font-family:"Songti SC",Georgia,serif; font-size:26px; margin:0 0 6px;
  color:#262B31; letter-spacing:-.3px; white-space:nowrap; }}
.pv-head p {{ margin:0; color:#6A7078; font-size:13px; line-height:1.7; }}
.pv-frames {{ display:flex; gap:26px; flex-wrap:wrap; align-items:flex-start; }}
.pv-col {{ flex:0 0 auto; }}
.pv-col-label {{ font-size:12px; color:#6A7078; margin-bottom:10px; letter-spacing:.5px; }}
/* 提示条：置于页面顶部，不覆盖手机预览 */
.pv-banner {{ background:#9C4A2F; color:#fff; padding:10px 18px; border-radius:3px;
  font-size:13px; margin:0 auto 18px; max-width:1400px;
  box-shadow:0 4px 14px rgba(38,43,49,.18); }}
.phone {{ width:390px; height:844px; background:var(--bg); border-radius:34px; overflow:hidden;
  border:9px solid #262B31; box-shadow:0 16px 40px rgba(38,43,49,.26); position:relative;
  background-image:
    repeating-linear-gradient(0deg, rgba(90,96,104,.038) 0, rgba(90,96,104,.038) 1px, transparent 1px, transparent 5px),
    radial-gradient(ellipse at 12% 8%, rgba(120,132,142,.075) 0, transparent 38%),
    radial-gradient(ellipse at 88% 62%, rgba(104,116,126,.06) 0, transparent 42%); }}
.pv-scroll {{ height:100%; overflow-y:auto; padding-bottom:60px; }}
.pv-scroll::-webkit-scrollbar {{ width:0; }}
.navbar {{ height:44px; display:flex; align-items:center; justify-content:center; position:relative;
  background:#E4E2D9; border-bottom:1px solid #C9C6BA; }}
.nb-title {{ font-family:"Songti SC",Georgia,serif; font-size:16px; font-weight:600; color:#262B31; }}
.nb-caps {{ position:absolute; right:14px; width:22px; height:9px; border-radius:5px; background:rgba(38,43,49,.2); }}
.tabbar {{ position:absolute; left:0; right:0; bottom:0; height:56px; display:flex;
  background:rgba(248,246,241,.97); border-top:1px solid rgba(38,43,49,.13); }}
.tb-cell {{ flex:1; display:flex; flex-direction:column; align-items:center; justify-content:center; gap:4px; }}
.tb-dot {{ width:7px; height:7px; border-radius:50%; background:rgba(38,43,49,.2); }}
.tb-t {{ font-size:10px; color:#8A9097; }}
.tb-cell.on .tb-dot {{ background:#1F4E5F; }} .tb-cell.on .tb-t {{ color:#262B31; font-weight:600; }}

/* ---- 头版头条 ---- */
.pv-lead {{ padding:30px 26px 26px; border-bottom:2px solid #262B31; }}
.pv-kicker {{ display:flex; align-items:center; gap:10px; margin-bottom:14px; }}
.pv-kicker-t {{ font-size:11px; letter-spacing:4px; font-weight:700; color:#9C4A2F; }}
.pv-kicker-line {{ flex:1; height:1px; background:#C9C6BA; }}
.pv-kicker-c {{ font-size:11px; letter-spacing:2px; color:#7B6A52; }}
.pv-lead-title {{ font-family:"Songti SC",Georgia,serif; font-size:31px; line-height:1.28;
  font-weight:700; color:#262B31; margin:0; letter-spacing:-.3px; }}
.pv-lead-sum {{ font-size:15px; line-height:1.72; color:#5A6169; margin:14px 0 0; }}
.pv-lead-meta {{ display:flex; align-items:center; gap:8px; margin-top:14px; font-size:12px; color:#949AA1; }}
.pv-lead-src {{ color:#7B6A52; font-weight:600; }}
.pv-lead-dot {{ color:#C9C6BA; }}
{css}
</style></head><body>
<div class="pv-wrap">
  {banner}
  <div class="pv-head">
    <div><h1>NewsRadar · 小程序实时预览</h1>
    <p>渲染自后台当前内容（含未保存改动）· 共 {total} 条新闻 / {p['sourceCount']} 家来源 · 聚类 {clusters}</p></div>
  </div>
  <div class="pv-frames">
    <div class="pv-col"><div class="pv-col-label">01 · 今日（头版 + 频道 + 最热 + 分类）</div>
      <div class="phone"><div class="pv-scroll">
        <div class="navbar"><span class="nb-title">NewsRadar</span><span class="nb-caps"></span></div>
        <div class="container">
          <div class="data-panel"><span class="dp-eyebrow">TODAY AT A GLANCE</span>
            <div class="dp-grid">
              <div class="dp-cell"><span class="dp-num">{total}</span><span class="dp-label">采集新闻</span></div>
              <div class="dp-cell"><span class="dp-num">{p['sourceCount']}</span><span class="dp-label">来源报纸</span></div>
              <div class="dp-cell"><span class="dp-num">{clusters}</span><span class="dp-label">聚类事件</span></div>
            </div></div>
          {lead_html}
          {ch_html}
          {hot_html}
          {cat_html}
        </div>
        <div class="tabbar">
          <div class="tb-cell on"><span class="tb-dot"></span><span class="tb-t">今日</span></div>
          <div class="tb-cell"><span class="tb-dot"></span><span class="tb-t">选题</span></div>
          <div class="tb-cell"><span class="tb-dot"></span><span class="tb-t">脉络</span></div>
          <div class="tb-cell"><span class="tb-dot"></span><span class="tb-t">深评</span></div>
          <div class="tb-cell"><span class="tb-dot"></span><span class="tb-t">收藏</span></div>
        </div>
      </div></div>
    </div>
  </div>
</div>
</body></html>"""
