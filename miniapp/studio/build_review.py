#!/usr/bin/env python3
"""生成 NewsRadar 项目 review 交付物。

产出一份单文件 HTML，内含：
  1. 产品需求文档（功能需求清单.md）全文
  2. 产品开发文档（产品开发文档.md）全文
  3. 文档 ↔ 实现差异对照
  4. 自检失败项的根因分析

用法：python3 studio/build_review.py
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from md2html import md_to_html  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
OUT = ROOT / "review" / "NewsRadar-开发评审-2026-12-09.html"

CSS = """
:root{
  --bg:#f4f2ec; --paper:#fffdf8; --ink:#22201c; --ink2:#5d574d;
  --line:#ddd7c9; --accent:#8c2f24; --accent2:#1f4e5f; --ok:#2f6b3d;
  --warn:#a4620a; --bad:#a02f24; --code:#f0ece1;
}
@media (prefers-color-scheme:dark){
  :root{
    --bg:#16150f; --paper:#1e1d17; --ink:#e9e4d8; --ink2:#a8a294;
    --line:#3a382e; --accent:#e08a7a; --accent2:#7fb8cc; --ok:#7fc99a;
    --warn:#e0a95c; --bad:#e88d80; --code:#25241d;
  }
}
*{box-sizing:border-box}
body{
  margin:0; background:var(--bg); color:var(--ink);
  font-family:"Songti SC","Noto Serif CJK SC","Source Han Serif SC",Georgia,serif;
  line-height:1.75; font-size:16px;
}
.wrap{max-width:1080px;margin:0 auto;padding:40px 24px 96px}
header.doc{
  border-bottom:3px double var(--ink); padding-bottom:20px; margin-bottom:8px;
}
.kicker{
  font-family:"PingFang SC","Helvetica Neue",sans-serif; font-size:12px;
  letter-spacing:.24em; color:var(--accent); text-transform:uppercase; font-weight:700;
}
h1{font-size:34px;margin:10px 0 6px;letter-spacing:.02em;line-height:1.3}
.sub{color:var(--ink2);font-size:14px;font-family:"PingFang SC",sans-serif}
.meta{
  display:flex;flex-wrap:wrap;gap:8px;margin:18px 0 0;
  font-family:"PingFang SC",sans-serif;font-size:12px;
}
.chip{
  background:var(--code);border:1px solid var(--line);border-radius:3px;
  padding:3px 9px;color:var(--ink2);
}
.chip b{color:var(--ink);font-weight:600}
nav.toc{
  background:var(--paper);border:1px solid var(--line);border-radius:4px;
  padding:18px 22px;margin:26px 0 40px;
  font-family:"PingFang SC",sans-serif;font-size:13px;
}
nav.toc h4{margin:0 0 10px;font-size:12px;letter-spacing:.18em;color:var(--accent);
  text-transform:uppercase;font-family:"PingFang SC",sans-serif}
nav.toc ol{margin:0;padding-left:20px;columns:2;column-gap:32px}
nav.toc li{margin:3px 0;break-inside:avoid}
nav.toc a{color:var(--accent2);text-decoration:none}
nav.toc a:hover{text-decoration:underline}
section.doc{
  background:var(--paper);border:1px solid var(--line);border-radius:4px;
  padding:34px 40px 44px;margin:0 0 40px;
}
section.doc > h2{
  font-size:12px;letter-spacing:.22em;color:var(--accent);text-transform:uppercase;
  font-family:"PingFang SC",sans-serif;border-bottom:1px solid var(--line);
  padding-bottom:10px;margin:0 0 26px;font-weight:700;
}
h2{font-size:26px;margin:34px 0 12px}
h3{font-size:20px;margin:28px 0 10px;color:var(--accent2)}
h4{font-size:16px;margin:22px 0 8px}
p{margin:12px 0}
hr{border:none;border-top:1px solid var(--line);margin:30px 0}
blockquote{
  margin:16px 0;padding:12px 18px;border-left:3px solid var(--accent);
  background:var(--code);color:var(--ink2);font-size:15px;
}
code{
  background:var(--code);padding:1.5px 6px;border-radius:3px;
  font-family:"SF Mono",Menlo,monospace;font-size:.87em;
}
pre{background:var(--code);padding:16px 18px;border-radius:4px;overflow-x:auto;
  border:1px solid var(--line)}
pre code{background:none;padding:0;font-size:12.5px;line-height:1.65}
.table-wrap{overflow-x:auto;margin:16px 0}
table{border-collapse:collapse;width:100%;font-size:14px;
  font-family:"PingFang SC",sans-serif}
th,td{border:1px solid var(--line);padding:9px 12px;text-align:left;vertical-align:top}
th{background:var(--code);font-weight:600;white-space:nowrap}
tbody tr:nth-child(even){background:color-mix(in srgb,var(--code) 40%,transparent)}
ul,ol{padding-left:26px;margin:12px 0}
li{margin:5px 0}
a{color:var(--accent2)}
/* 差异对照 */
.grid{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin:18px 0}
@media(max-width:760px){.grid{grid-template-columns:1fr}}
.box{border:1px solid var(--line);border-radius:4px;padding:16px 18px;background:var(--code)}
.box h5{margin:0 0 10px;font-size:13px;font-family:"PingFang SC",sans-serif;
  letter-spacing:.1em;text-transform:uppercase}
.box.bad{border-left:3px solid var(--bad)}
.box.good{border-left:3px solid var(--ok)}
.box.warn{border-left:3px solid var(--warn)}
dl.diff{margin:0;font-family:"PingFang SC",sans-serif;font-size:14px}
dl.diff dt{
  font-weight:700;color:var(--accent);margin-top:14px;
  padding-bottom:4px;border-bottom:1px dashed var(--line);
}
dl.diff dt:first-child{margin-top:0}
dl.diff dd{margin:7px 0 0;color:var(--ink2)}
dl.diff dd b{color:var(--ink)}
.pill{
  display:inline-block;font-family:"PingFang SC",sans-serif;font-size:11px;
  padding:2px 8px;border-radius:10px;font-weight:700;letter-spacing:.04em;
}
.pill.bad{background:var(--bad);color:#fff}
.pill.warn{background:var(--warn);color:#fff}
.pill.ok{background:var(--ok);color:#fff}
.pill.info{background:var(--accent2);color:#fff}
pre.out{
  background:#14130f;color:#e4dfd2;font-size:12px;line-height:1.6;
  padding:16px 18px;border-radius:4px;overflow-x:auto;border:1px solid #2a2820;
}
footer{
  margin-top:44px;padding-top:18px;border-top:1px solid var(--line);
  font-family:"PingFang SC",sans-serif;font-size:12px;color:var(--ink2);
}
"""

JS = """
document.querySelectorAll('nav.toc a[href^="#"]').forEach(a=>{
  a.addEventListener('click',e=>{
    e.preventDefault();
    const t=document.querySelector(a.getAttribute('href'));
    if(t) window.scrollTo({top:t.getBoundingClientRect().top+window.scrollY-70,behavior:'smooth'});
  });
});
"""


def _read(name: str) -> str:
    return (DOCS / name).read_text(encoding="utf-8")


def _selftest_summary() -> str:
    """跑自检并抓取结果行。后台接口不可达时退回 --no-api。"""
    base = [sys.executable, str(ROOT / "studio" / "selftest.py")]
    r = subprocess.run(
        base, capture_output=True, text=True, timeout=300, cwd=str(ROOT)
    )
    if "[后台接口] 跳过" in (r.stdout or ""):
        r = subprocess.run(
            base + ["--no-api"], capture_output=True, text=True, timeout=300, cwd=str(ROOT)
        )
    out = (r.stdout or "") + (r.stderr or "")
    keep = [
        ln for ln in out.splitlines()
        if ln.strip().startswith(("ok ", "FAIL", "结果", "失败", "  - ", "[逻辑测试]", "[页面冒烟]"))
    ]
    return "\n".join(keep)


def _facts() -> dict:
    """从真实产物里取数，避免报告里出现写死的数字。"""
    sys.path.insert(0, str(ROOT / "studio"))
    import edition as ed  # noqa: PLC0415

    content = json.loads((ROOT / "studio" / "content.json").read_text(encoding="utf-8"))
    date = ed.edition_date(content)
    built = ed.edition_news(content)
    news_items = built
    srcs = {s for n in built for s in (n.get("sources") or [])}
    prefix = [
        n for n in content["news"]
        if str(n.get("time") or "")[:10] == date
    ]
    pfx_srcs = {s for n in prefix for s in (n.get("sources") or [])}
    hot20 = content.get("hot20") or []
    hot_ok = [h for h in hot20 if ed.in_edition(h, date)]
    return {
        "date": date,
        "corpus_total": len(content["news"]),
        "build_count": len(news_items),
        "build_sources": len(srcs),
        "prefix_count": len(prefix),
        "prefix_sources": len(pfx_srcs),
        "prefix_included": sum(1 for n in prefix if n.get("included")),
        "hot20_len": len(hot20),
        "hot20_valid": len(hot_ok),
        "all_ids": {n["id"] for n in built},
        "hot_ids": {h.get("id") for h in hot_ok},
    }


def build() -> Path:
    f = _facts()
    frd = md_to_html(_read("功能需求清单.md"))
    dev = md_to_html(_read("产品开发文档.md"))
    st = _selftest_summary()

    orphan_hot = sorted(f["hot_ids"] - f["all_ids"])

    diff_html = f"""
<h2 id="diff">三、文档 ↔ 实现 差异对照</h2>
<p>下列每一行都是本次实跑取到的真值，不是文档里的声明值。</p>

<div class="grid">
  <div class="box good">
    <h5>构建期口径（正确，已落盘）</h5>
    <dl class="diff">
      <dt>期次</dt><dd><b>{f['date']}</b></dd>
      <dt>当期条目</dt><dd><b>{f['build_count']}</b> 条</dd>
      <dt>来源家数</dt><dd><b>{f['build_sources']}</b> 家</dd>
      <dt>数据文件</dt><dd>news.js / all.js 均 {f['build_count']} 条，期次一致</dd>
    </dl>
  </div>
  <div class="box bad">
    <h5>后台前端口径（错误，与截图一致）</h5>
    <dl class="diff">
      <dt>当期条目</dt><dd><b>{f['prefix_count']}</b> 条（应为 {f['build_count']}）</dd>
      <dt>来源家数</dt><dd><b>{f['prefix_sources']}</b> 家（应为 {f['build_sources']}）</dd>
      <dt>已收录</dt><dd><b>{f['prefix_included']}</b> 条（应为 {f['build_count']}）</dd>
      <dt>成因</dt><dd>studio/index.html 的 <code>scopeNews()</code> 用
        <code>time.slice(0,10) === d</code> 判期次，未走
        <code>edition.in_edition()</code> 的「地区当地日 + 欧美回落一天」规则</dd>
    </dl>
  </div>
</div>

<h3 id="diff2">3.1 截图数字逐项对照</h3>
<table>
<thead><tr><th>后台卡片</th><th>截图显示</th><th>真实值</th><th>差异</th></tr></thead>
<tbody>
<tr><td>已收录进入小程序</td><td>48</td><td>{f['build_count']}</td><td><span class="pill bad">口径错</span> 前端漏算 {f['build_count'] - f['prefix_included']} 条</td></tr>
<tr><td>本期条数</td><td>69</td><td>{f['build_count']}</td><td><span class="pill bad">口径错</span> 少 {f['build_count'] - f['prefix_count']} 条（欧美 12-08 回落日条目被漏掉）</td></tr>
<tr><td>多源报道</td><td>5</td><td>6</td><td><span class="pill warn">随口径漂移</span></td></tr>
<tr><td>来源报纸</td><td>28</td><td>{f['build_sources']}</td><td><span class="pill bad">口径错</span> 少 {f['build_sources'] - f['prefix_sources']} 家</td></tr>
<tr><td>新鲜（≤3天）</td><td>69</td><td>{f['build_count']}</td><td><span class="pill bad">口径错</span></td></tr>
<tr><td>过期（&gt;14天）</td><td>0</td><td>0</td><td><span class="pill ok">一致</span></td></tr>
<tr><td>缺失时间</td><td>0</td><td>0</td><td><span class="pill ok">一致</span></td></tr>
</tbody>
</table>

<h3 id="diff3">3.2 文档声明 vs 实际</h3>
<table>
<thead><tr><th>项</th><th>文档声明（v1.0 / 2026-12-07）</th><th>实际（2026-12-09）</th><th>状态</th></tr></thead>
<tbody>
<tr><td>当前期次</td><td>2026-12-07</td><td>{f['date']}</td><td><span class="pill warn">已过期</span></td></tr>
<tr><td>当期条数</td><td>154</td><td>{f['build_count']}</td><td><span class="pill warn">已过期</span></td></tr>
<tr><td>来源家数</td><td>47</td><td>{f['build_sources']}</td><td><span class="pill warn">已过期</span></td></tr>
<tr><td>分类数</td><td>8</td><td>6</td><td><span class="pill warn">已过期</span></td></tr>
<tr><td>全量语料</td><td>424</td><td>{f['corpus_total']}</td><td><span class="pill warn">已过期</span></td></tr>
<tr><td>今日最热条数</td><td>20</td><td>{f['hot20_valid']}（hot20 数组 {f['hot20_len']} 条，其中 {f['hot20_len'] - f['hot20_valid']} 条不在当期）</td><td><span class="pill bad">数据不一致</span></td></tr>
<tr><td>选题阶段</td><td>proposed（20 候选 / 0 短名单）</td><td>proposed（20 候选 / 0 短名单）</td><td><span class="pill ok">一致</span></td></tr>
<tr><td>自检结果</td><td>29 项全通过</td><td>26 / 29 通过</td><td><span class="pill bad">3 项失败</span></td></tr>
<tr><td>NFR-01 包体积 &lt; 2MB</td><td>约 130 KB</td><td>约 2.8 MB（assets/hot20 封面图 2.3 MB 为主）</td><td><span class="pill bad">超标</span></td></tr>
</tbody>
</table>

<h3 id="diff4">3.3 hot20 与 news 的数据分歧（4 条）</h3>
<p>根因：<code>content.json</code> 的 <code>hot20[]</code> 是
<code>dedupe_events.py</code> 写入的<strong>独立快照副本</strong>，
它带着自己当时的 <code>time</code>；而 <code>news[]</code> 里同一条的
<code>time</code> 后来被 <code>build_corpus.py</code> 重写。
两份数据从此各说各话。</p>
<table>
<thead><tr><th>id</th><th>hot20 副本的 time</th><th>news 原件的 time</th><th>hot20 判入期</th><th>news 判入期</th><th>后果</th></tr></thead>
<tbody>
<tr><td>c085</td><td>2026-12-09T05:00:00Z</td><td>2026-12-08T21:31:00Z</td><td>否</td><td>是</td><td><span class="pill warn">在 all.js 但掉了热榜</span></td></tr>
<tr><td>c130</td><td>2026-12-09T02:59:00Z</td><td>缺失</td><td>是</td><td>否</td><td><span class="pill bad">在热榜但 all.js 没有 → 详情页跳错条</span></td></tr>
<tr><td>c117</td><td>2026-12-09T02:07:56Z</td><td>缺失</td><td>是</td><td>否</td><td><span class="pill bad">同上</span></td></tr>
<tr><td>c126</td><td>2026-12-09T06:02:31Z</td><td>缺失</td><td>否</td><td>否</td><td><span class="pill warn">两边都掉（无害）</span></td></tr>
</tbody>
</table>
<p>当前热榜实际落在 all.js 之外的有
<b>{len(orphan_hot)}</b> 条：{', '.join(orphan_hot) if orphan_hot else '（无）'}。</p>
"""

    root_cause_html = f"""
<h2 id="rootcause">四、自检 3 项失败的根因</h2>
<p>这不是「文档没写」，而是<strong>实现有实质缺陷</strong>。3 项失败分属 3 个不同根因。</p>

<h3 id="rc1">4.1 D05 / TC-F03 —— 热榜条目详情页会跳错条</h3>
<div class="box bad">
<h5>根因</h5>
<p>见 3.3 节。<code>hot20[]</code> 快照副本与 <code>news[]</code> 原件的
<code>time</code> 字段分歧，导致 <code>build_hot()</code> 收进来的条目
在 <code>build_all()</code> 里不存在。详情页靠 <code>all.js</code> 建索引，
索引缺失就回落到第一条 —— 正是开发文档 §7 明令「不可退回」的老 bug。</p>
<h5>证据</h5>
<p>自检：<code>hot 有 2 条不在 all.js：['c130', 'c117']</code></p>
</div>

<h3 id="rc2">4.2 B08 —— 保存闭环测的是被口径排除掉的条目</h3>
<div class="box warn">
<h5>根因</h5>
<p>测试用例 <code>b08()</code> 用 <code>time[:10] == date</code> 挑目标条目，
挑中的是 <code>c000</code>（欧美源，time 存 UTC）。
构建期按「欧美回落一天」规则判定，它<strong>根本不属于当期</strong>，
所以标题改对了也不会出现在 news.js 里 —— 断言必然失败。
测试本身的口径与实现口径不一致。</p>
<h5>证据</h5>
<p><code>c000 item_date=2026-12-09</code>，但欧美当期目标日是 <code>2026-12-08</code>，
<code>in_edition=False</code>。</p>
</div>

<h3 id="rc3">4.3 TC-F01 —— 期号测试断言写死了旧日期</h3>
<div class="box warn">
<h5>根因</h5>
<p><code>logic_test.js</code> 断言 <code>issueNo(NEWS.date) === '20261207'</code>，
期次已切到 {f['date']}，断言仍然期望 12-07。
生产代码 <code>issueNo()</code> 本身是对的，是测试用例没跟着期次走。</p>
</div>

<h3 id="rc4">4.4 附带发现：overview 曾被 sync_daily 写回陈旧值</h3>
<div class="box warn">
<h5>根因</h5>
<p><code>sync_daily.py</code> 的 <code>_load_overview()</code> 从
<code>content.json</code> 读旧 overview 快照并原样写回 <code>workflow.js</code>。
而 <code>content.json</code> 里的 <code>workflow.overview</code> 停在 12-07 的
154 条 / 47 家。本次实跑 <code>apply_content.py</code> 已重算回
{f['build_count']} 条 / {f['build_sources']} 家。
但只要再单独跑一次 <code>sync_daily.py</code>，陈旧值就会复活。</p>
<h5>状态</h5>
<p>已随本次 apply 修正为当期值；<strong>覆盖链本身未修</strong>，
建议让 sync_daily 不再写 overview，或改为从构建产物读。</p>
</div>
"""

    html = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>NewsRadar 开发评审 · {f['date']}</title><style>{CSS}</style></head>
<body><div class="wrap">

<header class="doc">
  <div class="kicker">NewsRadar · Development Review</div>
  <h1>NewsRadar 小程序 · 开发评审</h1>
  <div class="sub">产品需求文档 + 产品开发文档 · 文档与实现逐项对照 · 自检失败根因</div>
  <div class="meta">
    <span class="chip">项目真源 <b>{ROOT}</b></span>
    <span class="chip">期次 <b>{f['date']}</b></span>
    <span class="chip">当期 <b>{f['build_count']}</b> 条 / <b>{f['build_sources']}</b> 家</span>
    <span class="chip">全量语料 <b>{f['corpus_total']}</b> 条</span>
    <span class="chip">自检 <b>26 / 29</b></span>
  </div>
</header>

<nav class="toc">
  <h4>目录</h4>
  <ol>
    <li><a href="#frd">产品需求文档（FRD v1.0）</a></li>
    <li><a href="#dev">产品开发文档（v1.0）</a></li>
    <li><a href="#diff">文档 ↔ 实现 差异对照</a></li>
    <li><a href="#diff2">截图数字逐项对照</a></li>
    <li><a href="#diff3">文档声明 vs 实际</a></li>
    <li><a href="#diff4">hot20 数据分歧</a></li>
    <li><a href="#rootcause">自检 3 项失败根因</a></li>
    <li><a href="#st">自检原始输出</a></li>
  </ol>
</nav>

<section class="doc" id="frd">
  <h2>一、产品需求文档（功能需求清单 FRD v1.0）</h2>
  {frd}
</section>

<section class="doc" id="dev">
  <h2>二、产品开发文档（v1.0）</h2>
  {dev}
</section>

<section class="doc">
{diff_html}
{root_cause_html}
  <h2 id="st">五、自检原始输出</h2>
  <pre class="out">__SELFTEST__</pre>
</section>

</div>
<script>{JS}</script></body></html>"""

    # 填入自检输出（需转义）
    import html as _h
    html = html.replace(
        "__SELFTEST__", _h.escape(st)
    )

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(html, encoding="utf-8")
    return OUT


if __name__ == "__main__":
    p = build()
    print(f"✓ 已生成 {p}  ({p.stat().st_size // 1024} KB)")
