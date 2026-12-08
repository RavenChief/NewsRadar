#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 studio/event_diff.json 渲染成一份可读的多源对照报告。

只读 diff 数据，不改 content.json，也不碰小程序数据层。
用法：python3 studio/render_diff_report.py
产出：studio/diff-report.html
"""
from __future__ import annotations

import json
from pathlib import Path

STUDIO = Path(__file__).resolve().parent
SRC = STUDIO / "event_diff.json"
OUT = STUDIO / "diff-report.html"

LEVEL_ZH = {"高": "high", "中": "mid", "低": "low"}

CSS = """
:root{--bg:#EFEDE6;--card:#F8F6F1;--ink:#262B31;--ink2:#5A6169;--ink3:#949AA1;
--line:rgba(38,43,49,.14);--accent:#1F4E5F;--rust:#9C4A2F;--paper:#E4E2D9;--paperline:#C9C6BA;
--warm:#7B6A52;--serif:"Songti SC","STSong","Noto Serif SC",Georgia,serif;
--sans:-apple-system,"PingFang SC","Helvetica Neue",sans-serif}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font-family:var(--sans);
background-image:repeating-linear-gradient(0deg,rgba(90,96,104,.035) 0,rgba(90,96,104,.035) 1px,transparent 1px,transparent 5px)}
.wrap{max-width:1080px;margin:0 auto;padding:44px 30px 90px}
.mast{border-top:3px solid var(--ink);border-bottom:1px solid var(--ink);padding:18px 0 16px;margin-bottom:6px}
.mast h1{font-family:var(--serif);font-size:40px;margin:0 0 10px;letter-spacing:-.6px}
.mast .kicker{font-size:12px;letter-spacing:4px;color:var(--rust);font-weight:700;margin-bottom:12px}
.mast .sub{font-size:13px;color:var(--ink2);line-height:1.8}
.stats{display:flex;gap:0;border-bottom:1px solid var(--line);margin:20px 0 34px}
.stat{flex:1;padding:16px 18px;border-right:1px solid var(--line)}
.stat:last-child{border-right:none}
.stat b{display:block;font-family:var(--serif);font-size:30px;line-height:1.2}
.stat span{font-size:12px;color:var(--ink3);letter-spacing:.5px}
h2.sec{font-family:var(--serif);font-size:22px;margin:46px 0 4px}
h2.sec em{font-family:var(--sans);font-style:normal;font-size:12px;color:var(--ink3);margin-left:10px;letter-spacing:1px}
.note{font-size:13px;color:var(--ink2);line-height:1.8;margin:6px 0 18px}
.issue{background:var(--card);border:1px solid var(--line);border-left:3px solid var(--accent);
padding:16px 20px;margin-bottom:12px;border-radius:2px}
.issue.high{border-left-color:var(--rust)}
.issue h3{margin:0 0 8px;font-size:15px;display:flex;align-items:center;gap:10px}
.issue h3 .lv{font-size:11px;font-weight:600;letter-spacing:1px;padding:2px 8px;border-radius:2px;
background:rgba(31,78,95,.1);color:var(--accent)}
.issue.high h3 .lv{background:rgba(156,74,47,.1);color:var(--rust)}
.issue p{margin:0 0 8px;font-size:14px;line-height:1.85;color:var(--ink2)}
.issue p.fix{color:var(--ink);font-size:13px;border-top:1px dashed var(--line);padding-top:9px}
.issue p.fix b{color:var(--accent);font-weight:600}
.ev{background:var(--card);border:1px solid var(--line);border-radius:2px;padding:0;margin-bottom:16px}
.ev .hd{display:flex;gap:16px;padding:18px 20px 14px;border-bottom:1px solid var(--line);align-items:flex-start}
.ev .no{font-family:var(--serif);font-size:26px;font-weight:700;color:var(--paperline);line-height:1;padding-top:4px}
.ev .ht{flex:1;min-width:0}
.ev .ht h3{margin:0 0 8px;font-family:var(--serif);font-size:19px;line-height:1.4}
.chips{display:flex;flex-wrap:wrap;gap:6px}
.chip{font-size:11px;color:var(--ink2);border:1px solid var(--line);border-radius:2px;padding:2px 8px;background:#fff}
.chip.flag{color:var(--rust);border-color:rgba(156,74,47,.35);background:rgba(156,74,47,.06)}
.ev img{width:132px;height:88px;object-fit:cover;border:1px solid var(--paperline);border-radius:2px;flex:0 0 auto}
.ev .noimg{width:132px;height:88px;border:1px dashed var(--paperline);border-radius:2px;flex:0 0 auto;
display:flex;align-items:center;justify-content:center;font-size:11px;color:var(--ink3);background:var(--paper)}
.ev .bd{padding:14px 20px 18px}
.lbl{font-size:11px;letter-spacing:2px;color:var(--ink3);font-weight:700;margin:12px 0 6px}
.ev .bd p{margin:0;font-size:14px;line-height:1.85;color:var(--ink2)}
.ev ul{margin:2px 0 0;padding-left:18px}
.ev li{font-size:14px;line-height:1.85;color:var(--ink2);margin-bottom:4px}
.ev .verdict{margin-top:14px;padding:12px 14px;background:rgba(31,78,95,.06);border-left:2px solid var(--accent);
font-size:14px;line-height:1.8;color:var(--ink)}
.foot{margin-top:44px;padding-top:16px;border-top:1px solid var(--line);font-size:12px;color:var(--ink3);line-height:1.9}
"""


def esc(s: str) -> str:
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def main() -> int:
    d = json.loads(SRC.read_text(encoding="utf-8"))
    b = d["basis"]
    parts = [
        f"<!DOCTYPE html><html lang='zh-CN'><head><meta charset='utf-8'>"
        f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>NewsRadar · 热20 多源对照</title><style>{CSS}</style></head><body><div class='wrap'>",
        "<div class='mast'><div class='kicker'>NEWSRADAR · CROSS-SOURCE CHECK</div>"
        "<h1>今日最热 20 条：多源报道对照</h1>"
        f"<div class='sub'>{esc(b['method'])}<br>"
        f"每个事件都已打开各源站原文，对照导语、数字、引语与归因，不是拿标题互相比。</div></div>",
        "<div class='stats'>"
        f"<div class='stat'><b>{b['events']}</b><span>事件</span></div>"
        f"<div class='stat'><b>{b['articlesRead']}</b><span>已读原文</span></div>"
        f"<div class='stat'><b>{b['fetchFailed']}</b><span>抓取失败（付费墙/CAPTCHA）</span></div>"
        f"<div class='stat'><b>{b['imagesOk']}/{b['events']}</b><span>已配真图</span></div>"
        "</div>",
        "<h2 class='sec'>一、系统性问题<em>SYSTEMIC</em></h2>"
        "<div class='note'>这些问题跨事件重复出现，改流水线比改单条更划算。</div>",
    ]
    for it in d["systemic"]:
        cls = LEVEL_ZH.get(it.get("level", ""), "mid")
        parts.append(
            f"<div class='issue {cls}'><h3>{esc(it['tag'])}<span class='lv'>"
            f"{esc(it['level'])}风险</span></h3>"
            f"<p>{esc(it['detail'])}</p><p class='fix'><b>改法</b>：{esc(it['fix'])}</p></div>")

    parts.append("<h2 class='sec'>二、逐条对照<em>PER EVENT</em></h2>"
                 "<div class='note'>共识 = 各源一致的事实骨架；分歧 = 对不上的地方，按「数字 / 归因 / 框架 / 缺口」归。</div>")

    for i, e in enumerate(d["events"], 1):
        img = STUDIO.parent / "assets" / "hot20" / f"{e['id']}.jpg"
        thumb = (f"<img src='../assets/hot20/{e['id']}.jpg' alt=''>" if img.exists()
                 else "<div class='noimg'>无图（源站未提供可用图）</div>")
        chips = "".join(f"<span class='chip'>{esc(s)}</span>" for s in e.get("sources", []))
        flags = "".join(f"<span class='chip flag'>{esc(f)}</span>" for f in e.get("flags", []))
        items = "".join(f"<li>{esc(x)}</li>" for x in e.get("diffs", []))
        parts.append(
            f"<div class='ev'><div class='hd'><div class='no'>{i:02d}</div>"
            f"<div class='ht'><h3>{esc(e['title'])}</h3>"
            f"<div class='chips'>{chips}{flags}</div></div>{thumb}</div>"
            f"<div class='bd'><div class='lbl'>共识</div><p>{esc(e['consensus'])}</p>"
            f"<div class='lbl'>分歧</div><ul>{items}</ul>"
            f"<div class='verdict'><b>判断</b>：{esc(e['verdict'])}</div></div></div>")

    parts.append(f"<div class='foot'>生成于 {esc(d['generatedAt'])} · 数据源 studio/event_diff.json<br>"
                 "原文留存于 studio/originals/（按事件 id 归档），配图在 assets/hot20/（取自源站 og:image，非生成图）</div>")
    parts.append("</div></body></html>")

    OUT.write_text("\n".join(parts), encoding="utf-8")
    print(f"写出 {OUT} （{OUT.stat().st_size // 1024}KB，{len(d['events'])} 条事件）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
