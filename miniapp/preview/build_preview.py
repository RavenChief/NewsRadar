#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成小程序手机壳预览 preview/index.html。

从真实数据层（data/*.js）与真实样式（app.wxss）渲染 5 屏：
    01 今日      数据概览 + 频道入口 + 今日最热 + 分类分组
    02 科技频道  5 个热词条 + 信源头条 + 全部报道
    03 报纸头条  按地区分栏的头版
    04 地缘政治  中国/亚洲视角 + 战争冲突
    05 分类清单  8 类速览

rpx → px 按 750rpx = 390px 换算（系数 0.52）。
"""
from __future__ import annotations

import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
PREVIEW = ROOT / "preview"
RPX = 0.52


def rpx_to_px(text: str) -> str:
    def rep(m: re.Match) -> str:
        return f"{float(m.group(1)) * RPX:.2f}px"
    return re.sub(r"(\d+(?:\.\d+)?)rpx", rep, text)


def load_css() -> str:
    css = (ROOT / "app.wxss").read_text(encoding="utf-8")
    css = re.sub(r"@import[^;]+;", "", css)
    # app.wxss 把 CSS 变量定义在 page{} 内；预览里改成 :root 才能继承。
    # 注意：注释里含 '}'，必须按括号配平提取，不能用非贪婪正则。
    block = _extract_block(css, "page")
    if block:
        start, inner, end = block
        css = css[:start] + css[end:]
        # 变量声明（--xxx）搬到 :root，其余属性留在 page
        decls = re.findall(r"(--[a-z0-9-]+\s*:\s*[^;]+;)", inner)
        vars = "".join(decls)
        css = ":root{" + vars + "}\n" + css
    return rpx_to_px(css)


def _extract_block(css: str, selector: str):
    """按括号配平提取 CSS 块，返回 (start, inner, end)。注释中的括号不参与配平。"""
    m = re.search(re.escape(selector) + r"\s*\{", css)
    if not m:
        return None
    idx = m.start()
    i = m.end()
    depth = 1
    out = []
    while i < len(css) and depth:
        ch = css[i]
        if css.startswith("/*", i):
            end = css.find("*/", i)
            if end < 0:
                break
            out.append(" " * 0)
            i = end + 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                break
        out.append(ch)
        i += 1
    return idx, "".join(out), i + 1


def load_js(path: pathlib.Path):
    src = path.read_text(encoding="utf-8")
    m = re.search(r"module\.exports = (\{.*\});", src, re.S)
    return json.loads(m.group(1))


def esc(t) -> str:
    return (str(t or "")
            .replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def navbar(title: str) -> str:
    return (f'<div class="navbar"><span class="nb-back"></span>'
            f'<span class="nb-title">{esc(title)}</span>'
            f'<span class="nb-caps"></span></div>')


def tabbar(active: int = 0) -> str:
    tabs = ["今日", "选题", "脉络", "深评", "收藏"]
    cells = "".join(
        f'<div class="tb-cell{" on" if i == active else ""}">'
        f'<span class="tb-dot"></span><span class="tb-t">{t}</span></div>'
        for i, t in enumerate(tabs)
    )
    return f'<div class="tabbar">{cells}</div>'


def sec_head(name: str, en: str, n: str = "") -> str:
    right = f'<span class="sec-n">{esc(n)}</span>' if n else ""
    return (f'<div class="sec-head"><div><span class="sec-name">{esc(name)}</span>'
            f'<span class="sec-en">{esc(en)}</span></div>{right}</div>')


def masthead(date: str, saved: int = 0, sources: int = 0) -> str:
    digits = "".join(ch for ch in str(date) if ch.isdigit())
    issue = digits[:8] if len(digits) >= 8 else "001"
    return f"""<div class="masthead">
  <div class="mast-row">
    <div class="mast-brand"><div class="radar-mark"></div><span class="mast-name">NewsRadar</span></div>
    <div class="mast-save"><span>收藏</span><span class="mast-save-n">{saved}</span></div>
  </div>
  <div class="mast-sub"><div class="mast-tick"></div><span>THE DAILY BRIEF</span>
  <span class="mast-dot">·</span><span>{esc(date)}</span></div>
  <div class="mast-meta">
    <div class="mast-meta-l"><span>每日新闻热点</span><span class="mast-dot">·</span><span>{sources} 家信源</span></div>
    <div class="mast-meta-r"><span>NO.{issue}</span><span class="mast-dot">·</span><span class="mast-ed">今日头版</span></div>
  </div>
</div>"""


def nrow(idx: str, title: str, summary: str, source: str, meta: str = "") -> str:
    if meta:
        meta_html = (f'<span class="nrow-src">{esc(source)}</span>'
                     f'<span class="nrow-sep">|</span><span>{esc(meta)}</span>')
    else:
        meta_html = f'<span class="nrow-src">{esc(source)}</span>'
    return (f'<div class="nrow"><span class="nrow-idx">{esc(idx)}</span><div class="nrow-body">'
            f'<span class="nrow-title">{esc(title)}</span>'
            f'<span class="nrow-sum">{esc(summary)}</span>'
            f'<div class="nrow-meta">{meta_html}</div></div></div>')


# ---------------- 各屏 ----------------

def screen_today(wf, ch, hot) -> str:
    ov = wf["overview"]
    cats = ch["categories"]
    kw = ch["tech"]["keywords"][:3]
    tags = ["战争", "军事", "制裁"]

    cat_html = ""
    for c in cats[:4]:
        rows = "".join(
            nrow(str(i + 1), r["title"], r["summary"], r.get("source", ""), r.get("region", ""))
            for i, r in enumerate(c["top"][:3])
        )
        cat_html += (f'<div class="cat-group"><div class="cat-head"><div class="cat-rule"></div>'
                     f'<span class="cat-name">{esc(c["name"])}</span>'
                     f'<span class="cat-count">{c["count"]} 条 · {c["sourceCount"]} 家</span></div>'
                     f'{rows}</div>')

    hot_rows = "".join(
        nrow(h["no"], h["title"], h["summary"], (h.get("sources") or [""])[0], h.get("region", ""))
        for h in hot["items"][:5]
    )

    # 头版头条：取最热第一条
    lead = hot["items"][0] if hot["items"] else None
    front_html = ""
    if lead:
        front_html = f"""<div class="front">
  <div class="front-plate"><div class="front-plate-mark"></div>
  <span class="front-plate-cap">NEWSRADAR · FRONT PAGE</span></div>
  <div class="front-kicker"><span class="front-kicker-t">头条</span>
  <div class="front-kicker-line"></div>
  <span class="front-kicker-c">{esc(lead.get('category') or '今日焦点')}</span></div>
  <span class="front-title">{esc(lead['title'])}</span>
  <span class="front-sum">{esc(lead['summary'])}</span>
  <div class="front-meta"><span class="front-src">{esc((lead.get('sources') or [''])[0])}</span>
  <span class="front-dot">·</span><span>{esc(lead.get('region',''))}</span></div>
</div>"""

    return f"""{masthead(wf['date'], 0, ov['totalSources'])}
<div class="container">
  <div class="data-panel">
    <span class="dp-eyebrow">TODAY AT A GLANCE · 今日一览</span>
    <div class="dp-grid">
      <div class="dp-cell"><span class="dp-num">{ov['totalItems']}</span><span class="dp-label">采集新闻</span></div>
      <div class="dp-cell"><span class="dp-num">{ov['totalSources']}</span><span class="dp-label">来源报纸</span></div>
      <div class="dp-cell"><span class="dp-num">{ov['totalClusters']}</span><span class="dp-label">聚类事件</span></div>
    </div>
  </div>
  {sec_head("频道", "Channels")}
  <div class="ch-grid">
    <div class="ch-card"><span class="ch-card-k">TECH</span><span class="ch-card-t">科技</span>
      <span class="ch-card-n">{ch['tech']['total']} 条 · {ch['tech']['sourceCount']} 家</span>
      {"".join(f'<span class="ch-card-kw">{esc(k["word"])}</span>' for k in kw)}</div>
    <div class="ch-card"><span class="ch-card-k">GEO</span><span class="ch-card-t">地缘政治</span>
      <span class="ch-card-n">{ch['geo']['total']} 条 · {ch['geo']['sourceCount']} 家</span>
      {"".join(f'<span class="ch-card-kw">{esc(t)}</span>' for t in tags)}</div>
  </div>
  {front_html}
  {sec_head("今日最热 20 条", "Most Read", f"{hot['count']} 条")}
  {hot_rows}
  {sec_head("分类速览", "By Section", f"{len(cats)} 类")}
  {cat_html}
</div>"""


def screen_tech(ch) -> str:
    t = ch["tech"]
    kw_html = "".join(
        f'<div class="kw"><span class="kw-no">{i+1}</span><div class="kw-body">'
        f'<span class="kw-word">{esc(k["word"])}</span>'
        f'<span class="kw-meta">{k["count"]} 条相关报道 · {k["sources"]} 家信源提及</span>'
        f'</div></div>' for i, k in enumerate(t["keywords"]))

    papers = "".join(
        f'<div class="paper"><span class="paper-name">{esc(p["source"])}</span>'
        f'<span class="paper-region">{esc(p["region"])}</span><div class="paper-rule"></div>'
        f'<span class="paper-title">{esc(p["title"])}</span>'
        f'<span class="paper-sum">{esc(p["summary"])}</span></div>'
        for p in t["heads"][:6])

    rows = "".join(
        nrow(str(i + 1), p["title"], p["summary"], p["source"], p["region"])
        for i, p in enumerate(t["heads"][:6]))

    return f"""{navbar("科技频道")}
<div class="container">
  <div class="ch-head"><span class="ch-kicker">TECH · 科技</span><span class="ch-title">科技频道</span>
  <div class="ch-meta"><span>{t['total']} 条报道</span><span class="ch-dot">·</span><span>{t['sourceCount']} 家科技信源</span></div></div>
  {sec_head("今日热词", "Top Keywords", f"{len(t['keywords'])} 条")}
  <div class="kw-list">{kw_html}</div>
  <div class="jump-card"><div class="jump-l"><span class="jump-t">各报纸科技头条</span>
  <span class="jump-d">{t['sourceCount']} 家科技媒体的今日头版</span></div><div class="jump-arrow"></div></div>
  {sec_head("信源头条", "Front Pages", f"{len(t['heads'])} 家")}
</div>
<div class="paper-rail">{papers}</div>
<div class="container">{sec_head("全部报道", "All Reports", f"{t['total']} 条")}{rows}</div>"""


def merge_heads(ch) -> list[dict]:
    """全部来源的头条：科技 + 地缘 + 亚洲视角合并，同一家报纸只留一条。

    与 pages/papers/papers.js 的 mergeHeads() 保持同一口径 ——
    预览必须和真机一致，否则会误导「来源只有 2 家」。
    """
    seen: set[str] = set()
    out: list[dict] = []
    papers = ch.get("papers") or {}
    if papers.get("heads"):
        return list(papers["heads"])
    for lst in (ch["geo"]["heads"], ch["tech"]["heads"],
                (ch["geo"].get("asia") or {}).get("heads", [])):
        for h in lst:
            key = h.get("source") or h.get("id")
            if not key or key in seen:
                continue
            seen.add(key)
            out.append(h)
    return out


def screen_papers(ch) -> str:
    heads = merge_heads(ch)
    by_region: dict[str, list] = {}
    for h in heads:
        by_region.setdefault(h.get("region") or "其他", []).append(h)
    order = ["中国大陆", "台湾地区", "其他华语", "日本", "欧美"]
    names = sorted(by_region, key=lambda r: (order.index(r) if r in order else 99))

    groups = ""
    for name in names:
        ps = by_region[name]
        rows = "".join(
            f'<div class="nrow"><div class="paper-mark"></div><div class="nrow-body">'
            f'<div class="nrow-meta"><span class="nrow-src">{esc(p["source"])}</span>'
            f'<span class="nrow-sep">|</span><span>{esc(p["region"])}</span></div>'
            f'<span class="nrow-title" style="margin-top:8rpx">{esc(p["title"])}</span>'
            f'<span class="nrow-sum">{esc(p["summary"])}</span></div></div>'
            for p in ps[:5])
        groups += (f'<div class="cat-group"><div class="cat-head"><div class="cat-rule"></div>'
                   f'<span class="cat-name">{esc(name)}</span>'
                   f'<span class="cat-count">{len(ps)} 家</span></div>{rows}</div>')

    return f"""{navbar("各报纸头条")}
<div class="container">
  <div class="ch-head"><span class="ch-kicker">FRONT PAGES · 各报头版</span><span class="ch-title">各报纸头条</span>
  <div class="ch-meta"><span>{len(heads)} 家报纸</span><span class="ch-dot">·</span><span>{len(heads)} 条头条</span></div></div>
  {groups}
</div>"""


def screen_geo(ch) -> str:
    g = ch["geo"]
    asia = g["asia"]
    papers = "".join(
        f'<div class="paper"><span class="paper-name">{esc(p["source"])}</span>'
        f'<span class="paper-region">{esc(p["region"])}</span><div class="paper-rule"></div>'
        f'<span class="paper-title">{esc(p["title"])}</span>'
        f'<span class="paper-sum">{esc(p["summary"])}</span></div>'
        for p in asia["heads"][:6])

    war = next((c for c in ch["categories"] if c["name"] == "地缘政治与战争"), None)
    war_rows = ""
    if war:
        war_rows = "".join(
            nrow(str(i + 1), r["title"], r["summary"], r.get("source", ""), r.get("region", ""))
            for i, r in enumerate(war["top"][:6]))

    return f"""{navbar("地缘政治")}
<div class="container">
  <div class="ch-head"><span class="ch-kicker">GEO · 地缘政治</span><span class="ch-title">地缘政治频道</span>
  <div class="ch-meta"><span>{g['total']} 条报道</span><span class="ch-dot">·</span><span>{g['sourceCount']} 家信源</span></div></div>
  {sec_head("中国 · 亚洲视角", "China & Asia", f"{asia['total']} 条 / {asia['sourceCount']} 家")}
</div>
<div class="paper-rail">{papers}</div>
<div class="container">
  {sec_head("战争与冲突", "Wars & Conflicts", f"{war['count'] if war else 0} 条")}
  {war_rows}
</div>"""


def screen_cats(ch) -> str:
    rows = ""
    for c in ch["categories"]:
        items = "".join(
            f'<div class="nrow"><span class="nrow-idx">{i+1}</span><div class="nrow-body">'
            f'<span class="nrow-title">{esc(r["title"])}</span>'
            f'<span class="nrow-sum">{esc(r["summary"])}</span>'
            f'<div class="nrow-meta"><span class="nrow-src">{esc(r.get("source",""))}</span>'
            f'<span class="nrow-sep">|</span><span>{esc(r.get("region",""))}</span></div></div></div>'
            for i, r in enumerate(c["top"][:3]))
        rows += (f'<div class="cat-group"><div class="cat-head"><div class="cat-rule"></div>'
                 f'<span class="cat-name">{esc(c["name"])}</span>'
                 f'<span class="cat-count">{c["count"]} 条 · {c["sourceCount"]} 家</span></div>{items}</div>')
    return f"""{navbar("分类清单")}
<div class="container">
  <div class="ch-head"><span class="ch-kicker">SECTIONS · 分类</span><span class="ch-title">新闻分类清单</span>
  <div class="ch-meta"><span>{len(ch['categories'])} 类</span><span class="ch-dot">·</span>
  <span>{ch['stats']['total']} 条</span><span class="ch-dot">·</span><span>{ch['stats']['sources']} 家来源</span></div></div>
  {rows}
</div>"""


def main() -> None:
    wf = load_js(ROOT / "data" / "workflow.js")
    ch = load_js(ROOT / "data" / "channels.js")
    hot = load_js(ROOT / "data" / "hot.js")
    css = load_css()

    screens = [
        ("01 · 今日（概览 · 频道 · 最热 · 分类）", screen_today(wf, ch, hot)),
        ("02 · 科技频道（5 热词 + 信源头条）", screen_tech(ch)),
        ("03 · 各报纸头条（按地区分栏）", screen_papers(ch)),
        ("04 · 地缘政治（中国亚洲视角 + 冲突）", screen_geo(ch)),
        ("05 · 分类清单（8 类速览）", screen_cats(ch)),
    ]

    frames = "\n".join(
        f'<div class="frame"><div class="frame-label">{lbl}</div>'
        f'<div class="phone">{html}{tabbar(0)}</div></div>'
        for lbl, html in screens)

    page = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>NewsRadar · 小程序预览</title>
<style>
:root {{ --bg:#EFEDE6; --ink:#262B31; --paper-line:#C9C6BA; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; padding:40px 32px 64px; background:#DAD8D0;
  font-family:-apple-system,"PingFang SC","Helvetica Neue",sans-serif; }}
.page-head {{ max-width:1560px; margin:0 auto 30px; }}
.page-head h1 {{ font-family:"Songti SC",Georgia,serif; font-size:34px; margin:0 0 8px; color:#262B31; }}
.page-head p {{ margin:0; color:#6A7078; font-size:14px; line-height:1.7; }}
.frames {{ max-width:1560px; margin:0 auto; display:flex; gap:26px; flex-wrap:wrap; }}
.frame {{ flex:0 0 auto; }}
.frame-label {{ font-size:13px; color:#6A7078; margin-bottom:12px; letter-spacing:.5px; }}
.phone {{ width:390px; min-height:844px; background:var(--bg); border-radius:34px; overflow:hidden;
  border:9px solid #262B31; box-shadow:0 16px 40px rgba(38,43,49,.26); position:relative;
  background-image:
    repeating-linear-gradient(0deg, rgba(90,96,104,.038) 0, rgba(90,96,104,.038) 1px, transparent 1px, transparent 5px),
    radial-gradient(ellipse at 12% 8%, rgba(120,132,142,.075) 0, transparent 38%),
    radial-gradient(ellipse at 88% 62%, rgba(104,116,126,.06) 0, transparent 42%); }}
.navbar {{ height:44px; display:flex; align-items:center; justify-content:center; position:relative;
  background:#E4E2D9; border-bottom:1px solid #C9C6BA; }}
.nb-title {{ font-family:"Songti SC",Georgia,serif; font-size:16px; font-weight:600; color:#262B31; }}
.nb-back {{ position:absolute; left:14px; width:10px; height:10px;
  border-left:2px solid #262B31; border-bottom:2px solid #262B31; transform:rotate(45deg); }}
.nb-caps {{ position:absolute; right:14px; width:22px; height:9px; border-radius:5px; background:rgba(38,43,49,.2); }}
.tabbar {{ position:absolute; left:0; right:0; bottom:0; height:56px; display:flex;
  background:rgba(248,246,241,.97); border-top:1px solid rgba(38,43,49,.13); }}
.tb-cell {{ flex:1; display:flex; flex-direction:column; align-items:center; justify-content:center; gap:4px; }}
.tb-dot {{ width:7px; height:7px; border-radius:50%; background:rgba(38,43,49,.2); }}
.tb-t {{ font-size:10px; color:#8A9097; }}
.tb-cell.on .tb-dot {{ background:#1F4E5F; }} .tb-cell.on .tb-t {{ color:#262B31; font-weight:600; }}
.paper-rail {{ white-space:nowrap; overflow-x:auto; padding:12px 16px 4px; }}
{css}
</style></head><body>
<div class="page-head">
  <h1>NewsRadar · 微信小程序预览</h1>
  <p>老报纸质感 · {hot['count']} 条今日最热 · {ch['stats']['total']} 条分类新闻 ·
     {ch['stats']['sources']} 家来源报纸 · 摘要 100% 中文化</p>
</div>
<div class="frames">{frames}</div>
</body></html>"""

    PREVIEW.mkdir(parents=True, exist_ok=True)
    (PREVIEW / "index.html").write_text(page, encoding="utf-8")
    print(f"WROTE {PREVIEW / 'index.html'} ({len(page)} bytes) · {len(screens)} 屏")


if __name__ == "__main__":
    main()
