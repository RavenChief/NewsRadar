#!/usr/bin/env python3
"""日报 HTML 生成器 v4 — Seafood 配色 + Agency 版面 + 折叠三热点 + 60/页。"""
import argparse
import collections
import html
import json
import os
from datetime import datetime
from pathlib import Path

# 分类 → 颜色（Seafood 配色体系内的点缀色）
CAT_COLOR = {
    "科技": "#2D7FD4",      # 深蓝
    "政治": "#8B5CF6",      # 紫罗兰
    "商业经济": "#D946EF",  # 品红
    "国际地缘": "#DC2626",  # 红色
    "汽车": "#F59E0B",      # 琥珀
    "文娱健康": "#10B981",  # 翠绿
    "其他": "#6B83A0",
}

# 打包后随可执行文件分发的只读配置（来源清单 / 分类 / 国别 / 中文名）
RESOURCE_DIR = Path(__file__).resolve().parent / "resources"


def hotspot_image(script, index):
    """取深度评论配图；没有则回退到旧版素材命名。"""
    image = (script.get("image") or {}).get("local_path")
    legacy = [
        "images/v6-topic-1.jpg",
        "images/v6-topic-2.jpg",
        "images/v6-topic-3.jpg",
        "images/v6-topic-4.jpg",
        None,
    ]
    return image or legacy[index]


def load_inputs():
    def read_data(name, default):
        path = Path(name)
        if not path.is_file():
            return default
        return json.loads(path.read_text(encoding="utf-8"))

    def read_config(name, default):
        for path in (Path(name), RESOURCE_DIR / name):
            if path.is_file():
                return json.loads(path.read_text(encoding="utf-8"))
        return default

    return {
        "dd": read_data("daily-digest.json", []),
        "ddzh": read_data("daily-digest-zh.json", []),
        "clusters": read_data("clusters-hybrid-diff.json", []),
        "scripts": read_data("script-draft.json", []),
        "expand": read_data("expand-script.json", {}),
        "source_zh": read_config("source-zh.json", {}),
        "cat_map": read_config("cat.json", {}),
        "country_map": read_config("country.json", {}),
        "summary_map": read_data("summary-zh.json", {}),
        "survey": read_config("survey-result.json", []),
    }


def build_indexes(ddzh, clusters):
    zh_map = {entry.get("url", ""): entry.get("title_zh", "") for entry in ddzh}
    cluster_urls = set()
    for cluster in clusters:
        if len(cluster.get("sources", [])) > 1:
            for title in cluster.get("titles", []):
                if title.get("url"):
                    cluster_urls.add(title["url"])
    return zh_map, cluster_urls


FORBIDDEN_STATUSES = (401, 403, 405)


def _is_blocked_source(entry):
    status = entry.get("status")
    verdict = entry.get("verdict") or ""
    return (
        entry.get("blocked") is True
        or status in FORBIDDEN_STATUSES
        or "403" in verdict
        or "拦截" in verdict
    )


def blocked_source_health(survey, active_sources):
    """列出站点被拦截或返回 4xx 的来源，并标注今日是否仍有产出。"""
    active = set(active_sources or ())
    items = []
    for entry in survey or []:
        if not isinstance(entry, dict) or not _is_blocked_source(entry):
            continue
        name = str(entry.get("name") or "未命名来源")
        has_feed = bool(entry.get("feed"))
        active_today = name in active
        reason = (entry.get("error") or "").strip()
        verdict = (entry.get("verdict") or "").strip()
        if not reason:
            if has_feed and active_today:
                reason = "站点直连受限，RSS 代理仍有产出"
            elif has_feed:
                reason = "站点直连受限，RSS 代理今日无产出"
            elif verdict == "需人工":
                reason = "页面需要人工判断，未进入自动采集"
            else:
                reason = "站点返回 4xx 且没有可用 RSS"
        status = entry.get("status")
        if status in FORBIDDEN_STATUSES:
            status_label = f"HTTP {status}"
        elif entry.get("blocked") is True:
            status_label = "直连受限"
        else:
            status_label = "—"
        items.append(
            {
                "name": name,
                "status": status,
                "status_label": status_label,
                "verdict": verdict or "未标注",
                "reason": reason,
                "has_feed": has_feed,
                "active_today": active_today,
                "level": "degraded" if active_today else "blocked",
                "channel": "RSS 代理" if has_feed else "无可用订阅",
            }
        )
    return sorted(items, key=lambda item: (item["level"] != "blocked", item["name"]))


def source_health_panel(survey, active_sources):
    """独立来源健康度面板；没有拦截来源时不渲染。"""
    items = blocked_source_health(survey, active_sources)
    if not items:
        return ""
    degraded = sum(1 for item in items if item["level"] == "degraded")
    blocked = len(items) - degraded
    cards = []
    for item in items:
        today = "今日有产出" if item["active_today"] else "今日无产出"
        cards.append(
            f'<div class="health-item {item["level"]}">'
            f'<div class="hi-top"><span class="hi-dot"></span>'
            f'<span class="hi-name">{html.escape(item["name"])}</span>'
            f'<span class="hi-code">{html.escape(item["status_label"])}</span></div>'
            f'<div class="hi-meta">{html.escape(item["verdict"])} · '
            f'{html.escape(item["channel"])} · {today}</div>'
            f'<div class="hi-reason">{html.escape(item["reason"])}</div>'
            f"</div>"
        )
    return f'''<section class="sec" id="sourceHealth">
  <div class="sec-head">
    <div class="no">03</div>
    <h2>来源健康度</h2>
    <div class="desc">站点直连被拦截或返回 4xx 的来源单独列出，不混入今日活跃来源统计；经 RSS 代理仍有产出的标记为降级。</div>
  </div>
  <details class="health-panel">
    <summary>
      <span class="hp-title">被拦截来源</span>
      <span class="hp-chip">配置 {len(survey or [])}</span>
      <span class="hp-chip">今日活跃 {len(set(active_sources or ()))}</span>
      <span class="hp-chip warn">降级可用 {degraded}</span>
      <span class="hp-chip bad">不可用 {blocked}</span>
      <span class="hp-hint">展开明细</span>
    </summary>
    <div class="health-grid">
{chr(10).join(cards)}
    </div>
  </details>
</section>'''


def build_list(dd, cat_map, zh_map, summary_map, cluster_urls, source_zh, country_map):
    # 按分类分组，**排除多源簇条目**
    cat_items = collections.OrderedDict()
    for d in dd:
        url = d.get("url", "")
        if url in cluster_urls:
            continue  # 多源簇条目单独展示
        cat = cat_map.get(url, "其他")
        cat_items.setdefault(cat, []).append(d)
    
    CAT_ORDER = ["科技", "政治", "商业经济", "国际地缘", "文娱健康", "汽车", "其他"]
    
    out = []
    idx = 0
    flat_items = []
    
    for cat in CAT_ORDER:
        items = cat_items.get(cat, [])
        if not items:
            continue
        cat_color = CAT_COLOR.get(cat, "#6B83A0")
        out.append(f'<div class="cat-block" data-cat="{cat}">')
        out.append(f'<div class="cat-head" style="border-top:3px solid {cat_color};color:{cat_color};">')
        out.append(f'<h3>{cat} <span class="cat-count">{len(items)}</span></h3>')
        out.append(f'</div>')
        out.append('<ul class="flatlist">')
        
        for item in items:
            idx += 1
            url = item.get("url", "#")
            source = item.get("source", "?")
            region = item.get("region", "?")
            zh = zh_map.get(url, "")
            title_show = zh if zh and len(zh) > 2 else item.get("title", "")
            title = html.escape((title_show or "")[:90])
            title_en = html.escape((item.get("title") or "")[:60]) if zh and len(zh) > 2 else ""
            sm = summary_map.get(url, "")
            sm_short = html.escape((sm or "")[:50])
            t = (item.get("time") or "")[:10]
            st = item.get("body_status", "")
            icon = "✓" if st == "ok" else "✗"
            sc = "ok" if st == "ok" else "fail"
            country = country_map.get(source, "")
            out.append(
                f'<li class="fl" data-region="{html.escape(region)}" '
                f'data-source="{html.escape(source)}" data-title="{html.escape(title_show.lower())} {html.escape(sm.lower())} {cat}" '
                f'data-cat="{cat}">'
                f'<span class="fl-src" title="{html.escape(source)}">{html.escape(source_zh.get(source, source))}</span>'
                f'<span class="fl-country">{country}</span>'
                f'<div class="fl-main">'
                f'<a href="{html.escape(url)}" target="_blank" rel="noopener">{title}</a>'
                f'{f"<span class=en title=原文: {title_en}>EN</span>" if title_en else ""}'
                f'{f"<div class=\"fl-sm\">{sm_short}</div>" if sm_short else ""}'
                f'</div>'
                f'<span class="fl-meta">{t}</span>'
                f'<span class="st {sc}">{icon}</span>'
                f'</li>'
            )
            flat_items.append({
                "html": out[-1], "cat": cat, "title": title_show.lower() + " " + sm.lower() + " " + cat,
                "source": source.lower(), "region": region.lower()
            })
        
        out.append('</ul>')
        out.append('</div>')
    
    out.append('<ul class="flatlist" id="flatList" style="display:none">')
    for i, fi in enumerate(flat_items):
        out.append(fi["html"].replace('class="fl', f'class="fl" data-idx="{i+1}"'))
    out.append('</ul>')
    
    return "\n".join(out)


def build_cluster_section(clusters, zh_map, cat_map, source_zh, summary_map):
    """独立区块：每个多源事件 = 一张卡片，卡片下列出各家报道。"""
    multi_clusters = [c for c in clusters if len(c.get("sources", [])) > 1]
    if not multi_clusters:
        return ""
    
    out = ['<section class="sec" id="multiSrc">']
    out.append('<div class="sec-head"><div class="no">00</div><h2>🔥 今日多源事件</h2>')
    out.append('<div class="desc">同一事件的不同来源报道聚合。点击标题直达原文。</div></div>')
    out.append('<div class="cluster-grid">')
    
    for ci, c in enumerate(multi_clusters):
        main_title_zh = zh_map.get(c["titles"][0]["url"], "") or c["titles"][0].get("title", "")
        # 取首个标题的分类作卡片标签
        first_url = c["titles"][0]["url"]
        cat = cat_map.get(first_url, "其他")
        cat_color = CAT_COLOR.get(cat, "#6B83A0")
        
        out.append(f'<div class="cluster-card" style="border-left:3px solid {cat_color};">')
        out.append(f'<div class="cc-head">')
        out.append(f'<span class="cc-num">#{ci+1}</span>')
        out.append(f'<h3>{html.escape(main_title_zh[:70])}</h3>')
        out.append(f'<span class="cc-cat" style="color:{cat_color};border-color:{cat_color};">{cat}</span>')
        out.append(f'</div>')
        
        # 各家媒体报道
        out.append('<ul class="cc-list">')
        for t in c.get("titles", []):
            url = t.get("url", "#")
            src = t.get("source", "?")
            src_zh = source_zh.get(src, src)
            zh = zh_map.get(url, "") or t.get("title", "")
            en = t.get("title", "")
            summary = summary_map.get(url, "")
            out.append(f'<li class="cc-item">')
            out.append(f'<div class="cc-src">{html.escape(src_zh)}</div>')
            out.append(f'<a href="{html.escape(url)}" target="_blank" rel="noopener" class="cc-title">{html.escape(zh[:75])}</a>')
            if en != zh and en:
                out.append(f'<div class="cc-en">{html.escape(en[:60])}</div>')
            if summary:
                out.append(f'<div class="cc-sm">{html.escape(summary[:70])}</div>')
            out.append(f'</li>')
        out.append('</ul>')
        out.append(f'</div>')
    
    out.append('</div>')
    out.append('</section>')
    return "\n".join(out)

def paragraphs(text):
    return [p.strip() for p in text.split("\n\n") if p.strip()]

def build_hotspot_card(idx, cluster, script):
    """单张可点击的热点卡片（summary），点击展开正文。"""
    if not script: return ""
    zh_title = script.get("title") or script.get("topic", "")
    sources_html = " · ".join(script.get("sources", []))
    # 首段前 80 字做概述
    first_para = paragraphs(script.get("script", ""))[0] if paragraphs(script.get("script", "")) else ""
    summary = first_para[:90] + ("…" if len(first_para) > 90 else "")
    img_src = hotspot_image(script, idx)
    rank_mark = ["01","02","03","04","05"][idx]
    img_html = (
        f'<img class="hs-thumb" src="{html.escape(img_src)}" alt="{html.escape(zh_title)}">'
        if img_src
        else ""
    )
    return f'''
<div class="hs-card" data-hs="{idx}">
  <div class="hs-head">
    <div class="hs-rank">{rank_mark}</div>
    <div class="hs-titleblock">
      <h3>{html.escape(zh_title[:80])}</h3>
      <p class="hs-summary">{html.escape(summary)}</p>
      <div class="hs-meta">{html.escape(sources_html)} · {script.get('word_count','?')} 字</div>
    </div>
    {img_html}
    <div class="hs-toggle" data-hs-toggle="{idx}">展开完整评论 →</div>
  </div>
</div>
<div class="hs-body" id="hsBody{idx}">
''' + "\n".join(f'    <p class="{"dcap" if j==0 else ""}">{html.escape(p)}</p>' for j,p in enumerate(paragraphs(script.get("script","")))) + '''
</div>
'''

def hero_image_html(scripts, exists=None):
    """Hero 使用首篇已审评论的真图；图片缺失时渲染占位图，不引用不存在的资源。"""
    lead = next(
        (
            item
            for item in (scripts or [])
            if isinstance(item, dict)
            and isinstance(item.get("image"), dict)
            and item["image"].get("local_path")
        ),
        None,
    )
    if lead is not None:
        image = lead["image"]
        src = image["local_path"]
        if not callable(exists) or exists(src):
            sources = [
                str(source)
                for source in (lead.get("sources") or [])
                if str(source).strip()
            ]
            label = image.get("label")
            if label:
                caption = str(label)
            else:
                caption = " · ".join(sources[:4]) or "今日头版"
                if image.get("visual_verified") is True:
                    caption += " · 人工已审真图"
            safe_caption = html.escape(caption)
            return f'''<div class="hero-img">
    <img src="{html.escape(src)}" alt="{safe_caption}">
    <div class="cap">{safe_caption}</div>
  </div>'''
    return '''<div class="hero-img hero-img-empty" role="img" aria-label="今日头版图暂缺">
    <svg viewBox="0 0 400 300" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
      <rect width="400" height="300" fill="#F1F5F9"/>
      <circle cx="200" cy="150" r="90" fill="none" stroke="#CBD5E1" stroke-width="1.5"/>
      <circle cx="200" cy="150" r="58" fill="none" stroke="#CBD5E1" stroke-width="1.5"/>
      <circle cx="200" cy="150" r="26" fill="none" stroke="#CBD5E1" stroke-width="1.5"/>
      <line x1="110" y1="150" x2="290" y2="150" stroke="#E2E8F0"/>
      <line x1="200" y1="60" x2="200" y2="240" stroke="#E2E8F0"/>
      <circle cx="238" cy="120" r="5" fill="#E8722A"/>
    </svg>
    <div class="cap">今日头版图暂缺</div>
  </div>'''


def render_html(
    date,
    dd,
    clusters,
    scripts,
    source_zh,
    cat_map,
    country_map,
    zh_map,
    cluster_urls,
    summary_map,
    survey=None,
    hero_exists=None,
):
    DATE = date
    # 动态统计（与实际数据对齐）
    N_ARTICLES = len(dd)
    N_SOURCES = len(set(d["source"] for d in dd))
    N_MULTI = len([c for c in clusters if len(c.get("sources", [])) > 1])
    ACTIVE_SOURCES = {d.get("source") for d in dd if isinstance(d, dict)}

    # 热点直接用 script-draft.json 数据（不通过簇匹配）
    hotspot_scripts = [(None, s) for s in scripts[:5]]
    multi_clusters = [c for c in clusters if len(c.get("sources", [])) > 1]

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>NewsRadar · {DATE}</title>
<style>
  /* ===== Seafood Restaurant · Inter + 深蓝藏青 ===== */
  :root {{
    --bg: #FFFFFF; --bg2: #F8FAFC; --bg3: #F1F5F9;
    --ink: #0F2C4D;      /* 深蓝藏青 — 标题色 */
    --ink2: #2D4A6F;     /* 正文深蓝 */
    --muted: #6B83A0;    /* 灰蓝 */
    --dim: #A9B6C4;
    --rule: #E2E8F0;
    --rule-strong: #CBD5E1;
    --accent: #E8722A;   /* 暖橙 — 强调色 */
    --accent-soft: #FFF2E5;
    --green: #2E7D5B;
    --warn: #C0392B;
    --max: 1200px; --r: 6px;
  }}
  *,*::before,*::after{{box-sizing:border-box;margin:0;padding:0}}
  html{{font-size:16px;scroll-behavior:smooth}}
  body{{
    font-family:'Inter','SF Pro Text',-apple-system,"PingFang SC","Noto Sans SC","Helvetica Neue",sans-serif;
    color:var(--ink2);
    background-color:var(--bg);
    background-image:
      /* 细点状网格 — 每 24px 一个点，极淡 */
      radial-gradient(circle, rgba(15,44,77,.06) 1px, transparent 1px),
      /* 极淡左上→右下渐变 — 米灰 */
      linear-gradient(135deg, rgba(15,44,77,.025) 0%, transparent 50%, rgba(232,114,42,.02) 100%);
    background-size:24px 24px, 100% 100%;
    background-attachment:fixed, fixed;
    line-height:1.85;padding:0 1.25rem 5rem;min-height:100vh;
    -webkit-font-smoothing:antialiased;
  }}
  /* 单独的噪点层：伪元素 + SVG noise pattern */
  body::before{{
    content:"";position:fixed;inset:0;pointer-events:none;z-index:0;
    opacity:.25;mix-blend-mode:multiply;
    background-image:url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='160' height='160'><filter id='n'><feTurbulence type='fractalNoise' baseFrequency='.9' numOctaves='2' stitchTiles='stitch'/><feColorMatrix values='0 0 0 0 .06 0 0 0 0 .06 0 0 0 0 .10 0 0 0 .35 0'/></filter><rect width='100%' height='100%' filter='url(%23n)'/></svg>");
  }}
  /* 内容层：抬到 z-index 1 */
  nav.top,.hero,.sec,footer{{position:relative;z-index:1}}
  /* Serif display for Chinese headings (Songti = 宋体 = Seafood vibe) */
  .serif{{font-family:"Source Han Serif SC","Songti SC","Noto Serif SC","Times New Roman",serif;font-weight:600;letter-spacing:-.01em}}

  /* === Top Nav === */
  nav.top{{
    max-width:var(--max);margin:1.25rem auto 0;display:flex;align-items:center;justify-content:space-between;
    padding:1rem 0;border-bottom:1px solid var(--rule);
  }}
  nav.top .brand{{display:flex;align-items:center;gap:.55rem;font-weight:700;font-size:1rem;color:var(--ink)}}
  nav.top .brand .d{{width:28px;height:28px;border-radius:var(--r);background:var(--ink);display:flex;align-items:center;justify-content:center;color:#fff;font-size:.7rem;font-weight:700}}
  nav.top .nav{{display:flex;gap:1.5rem;font-size:.82rem;color:var(--muted)}}
  nav.top .nav a{{color:var(--muted);text-decoration:none;font-weight:500;transition:color .15s}}
  nav.top .nav a:hover{{color:var(--ink)}}
  nav.top .live{{font-size:.68rem;background:var(--accent);color:#fff;padding:.3rem .7rem;border-radius:999px;font-weight:600;letter-spacing:.06em}}

  /* === Hero === */
  .hero{{
    max-width:var(--max);margin:2rem auto 0;
    display:grid;grid-template-columns:1fr 1.1fr;gap:3rem;align-items:center;
    padding:2.5rem 0;border-bottom:1px solid var(--rule);
  }}
  .hero-text{{}}
  .hero-eyebrow{{font-size:.7rem;font-weight:600;letter-spacing:.2em;text-transform:uppercase;color:var(--accent);margin-bottom:1rem}}
  .hero-text h1{{font-size:clamp(1.8rem,4.5vw,3.2rem);line-height:1.15;color:var(--ink);margin-bottom:.8rem;font-weight:700}}
  .hero-lead{{font-size:1.05rem;color:var(--ink2);line-height:1.75;max-width:560px;margin-bottom:1.5rem}}
  .hero-cta{{display:flex;gap:.75rem;align-items:center;font-size:.85rem}}
  .btn{{
    display:inline-flex;align-items:center;gap:.4rem;padding:.6rem 1.2rem;
    background:var(--ink);color:#fff;text-decoration:none;border-radius:var(--r);
    font-weight:600;font-size:.82rem;transition:all .15s;
  }}
  .btn:hover{{background:var(--accent)}}
  .btn-ghost{{
    display:inline-flex;align-items:center;gap:.4rem;padding:.6rem 1.2rem;
    border:1px solid var(--rule-strong);color:var(--ink);text-decoration:none;border-radius:var(--r);
    font-weight:500;font-size:.82rem;transition:all .15s;
  }}
  .btn-ghost:hover{{border-color:var(--ink)}}
  .hero-img{{position:relative}}
  .hero-img img{{width:100%;aspect-ratio:4/3;object-fit:cover;border-radius:var(--r);box-shadow:0 20px 60px rgba(15,44,77,.12)}}
  .hero-img-empty{{aspect-ratio:4/3;border-radius:var(--r);overflow:hidden;background:var(--bg3);box-shadow:0 20px 60px rgba(15,44,77,.08)}}
  .hero-img-empty svg{{width:100%;height:100%;display:block}}
  .hero-img .cap{{
    position:absolute;bottom:12px;left:16px;background:rgba(15,44,77,.92);color:#fff;
    padding:.55rem 1rem;border-radius:4px;font-size:.75rem;font-weight:500;letter-spacing:.01em;
  }}
  .stats{{display:flex;gap:2rem;margin-top:2rem}}
  .stats .n{{font-size:1.6rem;font-weight:700;color:var(--ink);font-variant-numeric:tabular-nums}}
  .stats .l{{font-size:.65rem;color:var(--muted);letter-spacing:.12em;text-transform:uppercase;margin-top:.1rem}}

  /* === Section === */
  .sec{{max-width:var(--max);margin:3rem auto 0}}
  .sec-head{{display:flex;align-items:baseline;gap:.75rem;margin-bottom:1.5rem}}
  .sec-head .no{{font-size:.75rem;font-weight:700;color:var(--accent);font-variant-numeric:tabular-nums;letter-spacing:.1em}}
  .sec-head h2{{font-size:1.3rem;font-weight:700;color:var(--ink);letter-spacing:-.01em}}
  .sec-head .desc{{font-size:.85rem;color:var(--muted);margin-left:auto;max-width:360px;text-align:right}}

  /* === Hotspot cards (clickable, one at a time) === */
  .hs-grid{{display:flex;flex-direction:column;gap:0;border-top:1px solid var(--rule);margin-bottom:0}}
  .hs-card{{border-bottom:1px solid var(--rule)}}
  .hs-head{{
    display:grid;grid-template-columns:60px 1fr 200px 110px;gap:1.5rem;align-items:center;
    padding:1.25rem 1rem;cursor:pointer;transition:background .15s;
  }}
  .hs-head:hover{{background:var(--bg2)}}
  .hs-head.active{{background:var(--bg2)}}
  .hs-rank{{font-size:2rem;font-weight:700;color:var(--rule-strong);font-variant-numeric:tabular-nums;letter-spacing:-.03em}}
  .hs-head.active .hs-rank{{color:var(--accent)}}
  .hs-titleblock h3{{font-size:1.05rem;font-weight:700;color:var(--ink);letter-spacing:-.01em;margin-bottom:.25rem;line-height:1.3}}
  .hs-summary{{font-size:.85rem;color:var(--muted);line-height:1.55;margin-bottom:.4rem}}
  .hs-meta{{font-size:.72rem;color:var(--dim);letter-spacing:.01em}}
  .hs-thumb{{width:200px;aspect-ratio:16/10;object-fit:cover;border-radius:4px;border:1px solid var(--rule)}}
  .hs-toggle{{font-size:.78rem;color:var(--accent);font-weight:600;letter-spacing:.01em;text-align:right}}
  .hs-body{{
    display:none;padding:1.5rem 2rem 2rem;background:var(--bg2);border-bottom:1px solid var(--rule);
  }}
  .hs-body.open{{display:block;animation:fade .2s ease-out}}
  @keyframes fade{{from{{opacity:0;transform:translateY(-6px)}}to{{opacity:1;transform:translateY(0)}}}}
  .hs-body p{{margin-bottom:.85rem;font-size:.95rem;color:var(--ink2);line-height:1.95;text-align:justify}}
  .hs-body p.dcap::first-letter{{
    font-size:2.6rem;font-weight:700;float:left;line-height:.85;padding-right:.35rem;padding-top:.15rem;
    color:var(--accent);font-family:"Source Han Serif SC","Songti SC",serif;
  }}

  /* === Full list === */
  .lc{{display:flex;gap:.75rem;margin-bottom:1rem;align-items:center;flex-wrap:wrap}}
  .lc .search{{
    flex:1;min-width:220px;padding:.6rem 1rem;border:1px solid var(--rule-strong);border-radius:var(--r);
    font-size:.85rem;background:#fff;color:var(--ink);outline:none;font-family:inherit;
  }}
  .lc .search:focus{{border-color:var(--ink);box-shadow:0 0 0 3px rgba(15,44,77,.08)}}
  .lc .chip{{font-size:.72rem;color:var(--muted)}}
  .list-wrap{{border:1px solid var(--rule);border-radius:var(--r);overflow:hidden}}
  .cat-head{{
    padding:1rem 1rem .5rem;border-top:3px solid var(--rule);margin-top:1.25rem;
  }}
  .cat-head h3{{
    font-size:.85rem;font-weight:800;letter-spacing:.15em;text-transform:uppercase;
    padding-top:.25rem;color:var(--ink);margin:0;
  }}
  .cat-head .cat-count{{
    font-size:.7rem;font-weight:600;color:var(--dim);letter-spacing:.1em;margin-left:.5rem;
  }}
  .flatlist{{list-style:none;padding:0;margin:0;}}
  .flatlist .fl{{
    display:grid;grid-template-columns:130px 90px 1fr auto auto;gap:.55rem .7rem;align-items:start;
    padding:.65rem 1rem;border-bottom:1px solid var(--rule);font-size:.84rem;line-height:1.4;
    transition:background .1s;
  }}
  .flatlist .fl:last-child{{border-bottom:none}}
  .flatlist .fl:hover{{background:var(--bg2)}}
  .flatlist .fl.mc{{background:#F2FBF6}}
  .flatlist .fl-n{{font-size:.65rem;color:var(--dim);font-variant-numeric:tabular-nums;font-weight:600;letter-spacing:.04em;padding-top:.25rem}}
  .flatlist .fl-region{{font-size:.65rem;color:var(--muted);letter-spacing:.04em;font-weight:500;padding-top:.25rem}}
  .flatlist .fl-src{{font-size:.75rem;color:var(--ink2);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:600;padding-top:.25rem}}
  .flatlist .fl-country{{font-size:.68rem;color:var(--ink);letter-spacing:.02em;padding-top:.25rem;white-space:nowrap}}
  .flatlist .fl-main{{min-width:0}}
  .flatlist .fl-main a{{color:var(--ink);text-decoration:none;font-weight:600;display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
  .flatlist .fl-main a:hover{{color:var(--accent)}}
  .flatlist .fl.mc .fl-main a{{color:var(--green)}}
  .flatlist .fl-sm{{font-size:.75rem;color:var(--muted);line-height:1.5;margin-top:.15rem;overflow:hidden;text-overflow:ellipsis;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical}}
  .flatlist .en{{font-size:.55rem;color:var(--muted);letter-spacing:.1em;border:1px solid var(--rule-strong);padding:1px 5px;border-radius:3px;background:#fff;float:right;margin-left:.4rem}}
  .flatlist .fl-cat{{font-size:.6rem;font-weight:700;letter-spacing:.04em;padding:1px 7px;border-radius:999px;margin-left:.5rem;display:inline-block;float:right;line-height:1.3;white-space:nowrap}}
  .flatlist .fl-meta{{font-size:.7rem;color:var(--dim);font-variant-numeric:tabular-nums;white-space:nowrap;padding-top:.25rem}}
  .flatlist .st{{font-size:.62rem;justify-self:end;padding-top:.25rem}}
  .flatlist .ok{{color:var(--green)}}
  .flatlist .fail{{color:var(--warn)}}

  /* === 多源事件区块 === */
  .cluster-grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:1rem;margin-top:.5rem}}
  .cluster-card{{
    background:#fff;border:1px solid var(--rule);border-left:3px solid var(--accent);border-radius:var(--r);
    padding:1rem 1.25rem;transition:box-shadow .15s,transform .15s;
  }}
  .cluster-card:hover{{box-shadow:0 4px 16px rgba(15,44,77,.08);transform:translateY(-1px)}}
  .cc-head{{display:flex;align-items:baseline;gap:.5rem;margin-bottom:.75rem;flex-wrap:wrap}}
  .cc-num{{font-size:1rem;font-weight:800;color:var(--rule-strong);font-variant-numeric:tabular-nums;letter-spacing:-.02em}}
  .cc-head h3{{font-size:.95rem;font-weight:700;color:var(--ink);line-height:1.35;flex:1;margin:0}}
  .cc-cat{{font-size:.55rem;font-weight:700;letter-spacing:.12em;padding:.15rem .5rem;border-radius:999px;border:1px solid transparent;white-space:nowrap;text-transform:uppercase}}
  .cc-list{{list-style:none;padding:0;margin:0;border-top:1px dashed var(--rule);padding-top:.75rem}}
  .cc-item{{padding:.5rem 0;border-bottom:1px dashed var(--rule);font-size:.8rem}}
  .cc-item:last-child{{border-bottom:none}}
  .cc-src{{font-size:.62rem;font-weight:700;color:var(--ink);letter-spacing:.03em;margin-bottom:.15rem}}
  .cc-title{{color:var(--ink);text-decoration:none;font-weight:600;line-height:1.4;display:block;overflow:hidden;text-overflow:ellipsis}}
  .cc-title:hover{{color:var(--accent)}}
  .cc-en{{font-size:.62rem;color:var(--dim);margin-top:.15rem;font-style:italic;overflow:hidden;text-overflow:ellipsis}}
  .cc-sm{{font-size:.68rem;color:var(--muted);margin-top:.15rem;line-height:1.4}}

  /* Pager */
  .pager{{
    display:flex;align-items:center;justify-content:space-between;gap:1rem;
    padding:.85rem 1rem;border-top:1px solid var(--rule);background:var(--bg2);
    font-size:.8rem;color:var(--muted);
  }}
  .pager .info strong{{color:var(--ink);font-weight:700}}
  .pager .btns{{display:flex;gap:.25rem;align-items:center}}
  .pager button{{
    font-family:inherit;font-size:.75rem;padding:.4rem .75rem;
    border:1px solid var(--rule-strong);background:#fff;color:var(--ink2);
    cursor:pointer;transition:all .12s;font-weight:500;min-width:34px;border-radius:4px;
  }}
  .pager button:hover:not(:disabled){{border-color:var(--ink);color:var(--ink)}}
  .pager button.active{{background:var(--ink);color:#fff;border-color:var(--ink)}}
  .pager button:disabled{{opacity:.35;cursor:not-allowed}}
  .pager .dots{{color:var(--dim);padding:0 .15rem}}
  .pager .jmp{{display:flex;align-items:center;gap:.4rem;font-size:.78rem}}
  .pager .jmp input{{width:48px;padding:.3rem .4rem;border:1px solid var(--rule-strong);border-radius:4px;background:#fff;color:var(--ink);text-align:center;font-family:inherit;font-size:.78rem}}

  /* Footer */
  footer{{max-width:var(--max);margin:3rem auto 0;padding-top:1.75rem;border-top:1px solid var(--rule)}}
  footer .t{{font-size:.65rem;letter-spacing:.18em;text-transform:uppercase;color:var(--dim);margin-bottom:.85rem;font-weight:600}}
  .srcgrid{{display:grid;grid-template-columns:repeat(4,1fr);gap:.5rem}}
  .srcitem{{font-size:.78rem;padding:.5rem .7rem;border:1px solid var(--rule);border-radius:4px;background:#fff}}
  .srcitem .l{{font-weight:600;color:var(--ink);font-size:.8rem;margin-bottom:.15rem}}
  .srcitem a{{color:var(--accent);text-decoration:none;font-size:.72rem;font-weight:500}}
  .srcitem a:hover{{text-decoration:underline}}

  /* 来源健康度 */
  .health-panel{{border:1px solid var(--rule);border-radius:var(--r);background:#fff;overflow:hidden}}
  .health-panel summary{{list-style:none;cursor:pointer;display:flex;flex-wrap:wrap;gap:.5rem;align-items:center;padding:.85rem 1rem;background:var(--bg2)}}
  .health-panel summary::-webkit-details-marker{{display:none}}
  .hp-title{{font-weight:600;color:var(--ink);font-size:.86rem;margin-right:.25rem}}
  .hp-chip{{font-size:.68rem;padding:.2rem .5rem;border:1px solid var(--rule-strong);border-radius:999px;color:var(--muted);background:#fff}}
  .hp-chip.warn{{color:#B54708;background:#FFFAEB;border-color:#FEC84B}}
  .hp-chip.bad{{color:#B42318;background:#FEF3F2;border-color:#FDA29B}}
  .hp-hint{{margin-left:auto;font-size:.68rem;color:var(--dim)}}
  .health-grid{{display:grid;grid-template-columns:repeat(3,1fr);gap:.5rem;padding:.9rem 1rem}}
  .health-item{{border-left:3px solid var(--warn);background:var(--bg2);padding:.55rem .7rem;border-radius:4px}}
  .health-item.degraded{{border-left-color:#E8A33D}}
  .hi-top{{display:flex;align-items:center;gap:.4rem;font-size:.8rem;font-weight:600;color:var(--ink)}}
  .hi-dot{{width:7px;height:7px;border-radius:50%;background:var(--warn);flex:none}}
  .health-item.degraded .hi-dot{{background:#E8A33D}}
  .hi-code{{margin-left:auto;font-size:.64rem;color:var(--muted);font-weight:500}}
  .hi-meta{{font-size:.67rem;color:var(--muted);margin-top:.12rem}}
  .hi-reason{{font-size:.7rem;color:var(--ink2);margin-top:.15rem;line-height:1.5}}

  @media(max-width:900px){{
    .hero{{grid-template-columns:1fr;gap:1.5rem}}
    .health-grid{{grid-template-columns:1fr}}
    .hs-head{{grid-template-columns:40px 1fr 100px;gap:.75rem}}
    .hs-thumb{{grid-column:3;width:100%;aspect-ratio:16/10}}
    .hs-toggle{{grid-column:1/-1;text-align:left;margin-top:.3rem}}
    .srcgrid{{grid-template-columns:1fr 1fr}}
    .flatlist .fl{{grid-template-columns:32px 1fr auto;gap:.4rem;padding:.55rem .75rem}}
    .flatlist .fl-region,.flatlist .fl-src,.flatlist .fl-n{{display:none}}
    .pager{{flex-wrap:wrap}}
  }}
  @media print{{
    body{{background:white;padding:0}}
  }}
</style>
</head>
<body>

<nav class="top">
  <div class="brand"><div class="d">NR</div>NewsRadar</div>
  <div class="nav">
    <a href="#hot0">热点</a>
    <a href="#listSearch">列表</a>
    <a href="#" onclick="return false">关于</a>
  </div>
  <div class="live">LIVE · 07:30</div>
</nav>

<!-- Hero -->
<div class="hero">
  <div class="hero-text">
    <div class="hero-eyebrow">Daily Digest · {DATE}</div>
    <h1 class="serif">今日热闻,<br>不同媒体的不同解读</h1>
    <p class="hero-lead">我们同时抓取全球 {N_SOURCES} 个来源，将同一事件的多源报道聚类，提取各家媒体在事实、细节、叙事框架和中外视角上的差异。今天你看到的，是 {N_ARTICLES} 条最新报道聚合后的 {N_MULTI} 个核心事件。</p>
    <div class="hero-cta">
      <a class="btn" href="#hot0">开始阅读 →</a>
      <a class="btn-ghost" href="#listSearch">浏览完整列表</a>
    </div>
    <div class="stats">
      <div><div class="n">{N_SOURCES}</div><div class="l">Sources</div></div>
      <div><div class="n">{N_ARTICLES}</div><div class="l">Articles</div></div>
      <div><div class="n">{N_MULTI}</div><div class="l">Multi-source</div></div>
    </div>
  </div>
  {hero_image_html(scripts, hero_exists)}
</div>

<!-- 深度评论（折叠式，一次展开一个） -->
<section class="sec">
  <div class="sec-head">
    <div class="no">01</div>
    <h2>今日深度评论</h2>
    <div class="desc">点击任一卡片展开完整评论，每次只显示一个</div>
  </div>
  <div class="hs-grid">
{chr(10).join(build_hotspot_card(i, c, s) for i,(c,s) in enumerate(hotspot_scripts))}
  </div>
</section>

<!-- 多源事件独立区块 -->
{build_cluster_section(clusters, zh_map, cat_map, source_zh, summary_map)}

<!-- 完整列表 -->
<section class="sec">
  <div class="sec-head">
    <div class="no">02</div>
    <h2>完整采集列表</h2>
    <div class="desc">共 {len(dd)} 条，每页 60 条 · ★ 多源簇条目绿色高亮</div>
  </div>
  <div class="lc">
    <input type="text" class="search" id="listSearch" placeholder="搜索标题 / 来源 / 地区...">
    <span class="chip">共 {N_ARTICLES} 条 · {N_SOURCES} 个来源</span>
  </div>
  <div class="list-wrap">
{build_list(dd, cat_map, zh_map, summary_map, cluster_urls, source_zh, country_map)}
    <div class="pager" id="pager">
      <div class="info">显示 <strong id="pgShow">1-60</strong> · 共 <strong id="pgTotal">{N_ARTICLES}</strong> 条</div>
      <div class="btns" id="pgBtns"></div>
      <div class="jmp">跳 <input type="number" id="pgJmp" min="1" value="1"> / <span id="pgMax">3</span> 页</div>
    </div>
  </div>
</section>

{source_health_panel(survey or [], ACTIVE_SOURCES)}

<footer>
  <div class="t">多源簇原始来源</div>
  <div class="srcgrid">
{chr(10).join(f'  <div class="srcitem"><div class="l">{html.escape(s)}</div><a href="{html.escape(next((t["url"] for t in c["titles"] if t["source"]==s), "#"))}" target="_blank" rel="noopener">原文 →</a></div>' for c in multi_clusters for s in c.get("sources", []))}
  </div>
</footer>

<script>
/* === Hotspot accordion === */
document.querySelectorAll('.hs-card').forEach(card=>{{
  card.addEventListener('click',()=>{{
    const idx=card.dataset.hs;
    const body=document.getElementById('hsBody'+idx);
    const isOpen=body.classList.contains('open');
    // close all
    document.querySelectorAll('.hs-body').forEach(b=>b.classList.remove('open'));
    document.querySelectorAll('.hs-card .hs-head').forEach(h=>h.classList.remove('active'));
    if(!isOpen){{
      body.classList.add('open');
      card.querySelector('.hs-head').classList.add('active');
    }}
  }});
}});
// auto-open first
document.querySelector('.hs-card')?.click();

/* === Pagination by category blocks === */
(function(){{
  const blocks=[...document.querySelectorAll('.cat-block')];
  const MAX_ITEMS_PER_PAGE=200;  // 每页合并多个分类块
  let blockItems=blocks.map(b=>b.querySelectorAll('li.fl'));
  // 计算每页包含哪些 block（不跨 block）
  function computePages(){{
    // 搜索：先过滤 hidden flatList，得到匹配的 cat 集合
    const q=document.getElementById('listSearch').value.toLowerCase().trim();
    let activeBlocks = blocks;
    if(q){{
      // 找到所有命中的 li，然后把这些 li 的 cat-block 显示出来，其他隐藏
      allFlat = document.querySelectorAll('ul#flatList li');
      const matchCats = new Set();
      allFlat.forEach(li=>{{
        const t=(li.dataset.title||'')+' '+(li.dataset.source||'').toLowerCase();
        if(t.includes(q)) matchCats.add(li.dataset.cat);
      }});
      activeBlocks = blocks.filter(b=>matchCats.has(b.dataset.cat));
    }}
    return activeBlocks;
  }}
  let filteredBlocks=computePages();
  let page=1;

  // 按 MAX_ITEMS_PER_PAGE 把 blocks 分成"页"
  function planPages(blks){{
    const pages=[];
    let cur=[],cnt=0;
    for(const b of blks){{
      const n=b.querySelectorAll('li.fl').length;
      if(cnt+n>MAX_ITEMS_PER_PAGE && cur.length>0){{pages.push(cur);cur=[];cnt=0;}}
      cur.push(b);cnt+=n;
    }}
    if(cur.length)pages.push(cur);
    return pages;
  }}

  function render(){{
    filteredBlocks=computePages();
    const pages=planPages(filteredBlocks);
    const total=filteredBlocks.reduce((s,b)=>s+b.querySelectorAll('li.fl').length,0);
    const pageCount=Math.max(1,pages.length);
    if(page>pageCount)page=pageCount;
    // 隐藏所有 blocks
    blocks.forEach(b=>b.style.display='none');
    // 显示当前页 blocks
    (pages[page-1]||[]).forEach(b=>b.style.display='');
    // 统计显示的条目
    let shown=0;
    (pages[page-1]||[]).forEach(b=>shown+=b.querySelectorAll('li.fl').length);
    document.getElementById('pgTotal').textContent=total;
    document.getElementById('pgShow').textContent=shown===0?'0':shown+' 条 (第 '+page+'/'+pageCount+' 页)';
    document.getElementById('pgMax').textContent=pageCount;
    document.getElementById('pgJmp').max=pageCount;
    document.getElementById('pgJmp').value=page;
    // 页码按钮
    const btns=document.getElementById('pgBtns');
    const mk=(label,p,cls='')=>{{const b=document.createElement('button');b.textContent=label;b.onclick=()=>{{page=p;render();}};if(cls)b.className=cls;return b;}};
    btns.innerHTML='';
    const prev=mk('‹',page-1);if(page===1)prev.disabled=true;btns.appendChild(prev);
    if(pageCount<=9){{
      for(let i=1;i<=pageCount;i++){{const b=mk(i,i);if(i===page)b.className='active';btns.appendChild(b);}}
    }} else {{
      btns.appendChild(mk(1,1,page===1?'active':''));
      if(page>4){{const d=document.createElement('span');d.className='dots';d.textContent='…';btns.appendChild(d);}}
      for(let i=Math.max(2,page-1);i<=Math.min(pageCount-1,page+1);i++){{const b=mk(i,i);if(i===page)b.className='active';btns.appendChild(b);}}
      if(page<pageCount-3){{const d=document.createElement('span');d.className='dots';d.textContent='…';btns.appendChild(d);}}
      btns.appendChild(mk(pageCount,pageCount,page===pageCount?'active':''));
    }}
    const next=mk('›',page+1);if(page===pageCount)next.disabled=true;btns.appendChild(next);
  }}
  document.getElementById('listSearch').addEventListener('input',()=>{{page=1;render();}});
  document.getElementById('pgJmp').addEventListener('change',e=>{{
    const v=parseInt(e.target.value);
    const pc=Math.max(1,planPages(filteredBlocks).length);
    if(v>=1&&v<=pc){{page=v;render();}}else render();
  }});
  render();
}})();
</script>

</body>
</html>
"""

def audit_titles(dd, zh_map):
    """构建后跑一次：检查所有 title_zh 是否有问题（乱码/过长/中英混合/源语种未翻译）。"""
    import re
    probs = []
    zh_sources = {"新华网","人民网","央视网","界面新闻","观察者网","财新网","联合报","经济日报","中央通讯社 CNA","联合早报（新加坡）"}
    jp_sources = {"時事通信 Jiji","共同通信 Kyodo News","毎日新聞 Mainichi","日本経済新聞 Nikkei",
                  "中日新聞 Chunichi","産経新聞 Sankei","朝日新聞 Asahi","読売新聞 Yomiuri","NHK 日本放送协会",
                  "日経クロステック Nikkei XTech","ITmedia","Impress Watch","Car Watch"}
    for d in dd:
        url = d["url"]
        src = d["source"]
        en = d.get("title","") or ""
        zh = zh_map.get(url, "") or ""
        if not zh or len(zh) < 3:
            probs.append(("空标题", src, zh))
        elif len(zh) > 80:
            probs.append(("过长>80字", src, zh[:80]))
        elif re.search(r'[\ufffd]', zh):
            probs.append(("乱码", src, zh))
        else:
            cn = len(re.findall(r'[\u4e00-\u9fff]', zh))
            en_word = len(re.findall(r'[a-zA-Z]{4,}', zh))
            if cn > 5 and en_word > 6:
                probs.append(("中英混合", src, zh[:80]))
            if src in zh_sources and cn == 0:
                probs.append(("中文源无中文", src, zh[:60]))
            if src in jp_sources and cn == 0:
                probs.append(("日文源未翻中文", src, zh[:60]))
    if probs:
        print(f"\n⚠️  标题检查发现 {len(probs)} 条问题:")
        for ptype, src, zh in probs:
            print(f"  [{ptype:12s}] {src[:18]:18s} → {zh}")
    else:
        print(f"  ✅ 标题检查: {len(dd)} 条全部通过")

def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--date",
        default=os.environ.get("NEWS_DATE") or datetime.now().strftime("%Y-%m-%d"),
    )
    ap.add_argument("--out-dir", default=None, help="输出目录，默认 news-daily-<date>")
    a = ap.parse_args(argv)
    date = a.date
    inputs = load_inputs()
    zh_map, cluster_urls = build_indexes(inputs["ddzh"], inputs["clusters"])
    audit_titles(inputs["dd"], zh_map)
    out_dir = Path(a.out_dir) if a.out_dir else Path(f"news-daily-{date}")

    def hero_exists(src):
        path = Path(src)
        return path.exists() if path.is_absolute() else (out_dir / path).exists()

    page = render_html(
        date,
        inputs["dd"],
        inputs["clusters"],
        inputs["scripts"],
        inputs["source_zh"],
        inputs["cat_map"],
        inputs["country_map"],
        zh_map,
        cluster_urls,
        inputs["summary_map"],
        survey=inputs["survey"],
        hero_exists=hero_exists,
    )
    out_path = out_dir / f"news-daily-{date}.html"
    os.makedirs(out_dir, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(page)
    print(f"✅ {out_path} ({len(page)} bytes)")
    return 0


if __name__ == "__main__":
    main()
