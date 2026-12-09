#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""NewsRadar 小程序 + 后台 自动化自检。

运行
----
    python3 studio/selftest.py              # 数据 + 结构 + 接口（服务在跑就跑接口）
    python3 studio/selftest.py --no-api     # 只跑数据与结构
    python3 studio/selftest.py --api http://127.0.0.1:8787

用例编号与 docs/测试用例.md 一一对应：
    D*  数据层（期次过滤、条数自洽、索引覆盖、幂等）
    S*  工程结构（页面四件套、JSON、JS 语法、禁用写法）
    B*  后台接口（状态码、期次口径、保存回滚）
    F*  前端逻辑（由 studio/tests/logic_test.js 覆盖）
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

STUDIO = Path(__file__).resolve().parent
APP = STUDIO.parent
DATA = APP / "data"
CONTENT = STUDIO / "content.json"

sys.path.insert(0, str(STUDIO))
import edition  # noqa: E402

JS_EXPORT = re.compile(r"module\.exports\s*=\s*(\{.*\});\s*$", re.S)

PASS: list[str] = []
FAIL: list[tuple[str, str]] = []


def check(cid: str, name: str, fn) -> None:
    try:
        detail = fn()
        PASS.append(cid)
        print(f"  ok   {cid} {name}" + (f"  · {detail}" if detail else ""))
    except AssertionError as exc:
        FAIL.append((cid, f"{name} → {exc}"))
        print(f"  FAIL {cid} {name}\n         {exc}")
    except Exception as exc:  # noqa: BLE001 - 自检要报告任何异常
        FAIL.append((cid, f"{name} → {type(exc).__name__}: {exc}"))
        print(f"  ERR  {cid} {name}\n         {type(exc).__name__}: {exc}")


def load_js(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    m = JS_EXPORT.search(text)
    if not m:
        raise AssertionError(f"{path.name} 不是合法的 module.exports 结构")
    return json.loads(m.group(1))


# ============================ 数据层 ============================

def run_data_checks() -> None:
    print("\n[数据层]")
    content = json.loads(CONTENT.read_text(encoding="utf-8"))
    date = edition.edition_date(content)
    news = load_js(DATA / "news.js")
    allx = load_js(DATA / "all.js")
    hot = load_js(DATA / "hot.js")
    ch = load_js(DATA / "channels.js")
    wf = load_js(DATA / "workflow.js")

    def d01() -> str:
        bad = []
        for name, obj in (("news", news), ("all", allx), ("hot", hot)):
            for it in obj.get("items") or []:
                if not edition.in_edition(it, date):
                    bad.append(f"{name}:{it.get('id')}={it.get('time')}"
                               f"(当地日 {edition.item_date(it)})")
        assert not bad, f"{len(bad)} 条越期：{bad[:3]}"
        return f"全部 {len(news['items']) + len(allx['items']) + len(hot['items'])} 条均为 {date}"

    def d02() -> str:
        assert news["date"] == date, f"news.date={news['date']}"
        assert allx["date"] == date, f"all.date={allx['date']}"
        assert hot["date"] == date, f"hot.date={hot['date']}"
        assert ch.get("date") == date, f"channels.date={ch.get('date')}"
        assert wf["overview"].get("date") == date, f"overview.date={wf['overview'].get('date')}"
        return "五个数据文件期次一致"

    def d03() -> str:
        ed = edition.edition_news(content)
        inc = [n for n in ed if n.get("included")]
        assert len(allx["items"]) == len(ed), f"all={len(allx['items'])} ≠ 当期 {len(ed)}"
        assert len(news["items"]) == len(inc), f"news={len(news['items'])} ≠ 收录 {len(inc)}"
        return f"all={len(ed)} news={len(inc)}"

    def d04() -> str:
        assert 0 < len(hot["items"]) <= 20, f"hot={len(hot['items'])}"
        return f"热20 {len(hot['items'])} 条"

    def d05() -> str:
        all_ids = {n["id"] for n in allx["items"]}
        for name, obj in (("news", news), ("hot", hot)):
            missing = [n["id"] for n in obj["items"] if n["id"] not in all_ids]
            assert not missing, f"{name} 有 {len(missing)} 条不在 all.js：{missing[:3]}"
        return "首页与热20 全部可被详情页索引"

    def d06() -> str:
        all_ids = {n["id"] for n in allx["items"]}
        heads = (list(ch["tech"]["heads"]) + list(ch["geo"]["heads"])
                 + list(ch["geo"]["asia"]["heads"]))
        missing = [h["id"] for h in heads if h["id"] not in all_ids]
        assert not missing, f"频道有 {len(missing)} 条不在 all.js：{missing[:3]}"
        return f"频道 {len({h['id'] for h in heads})} 条均可跳转"

    def d07() -> str:
        ov = wf["overview"]
        assert ov["totalItems"] == len(allx["items"]), \
            f"overview.totalItems={ov['totalItems']} ≠ all={len(allx['items'])}"
        real_src = len({s for n in allx["items"] for s in (n.get("sources") or [])})
        assert ov["totalSources"] == real_src, \
            f"overview.totalSources={ov['totalSources']} ≠ 实际 {real_src}"
        cats = sum(c["count"] for c in ov["categories"])
        assert cats == ov["totalItems"], f"分类合计 {cats} ≠ {ov['totalItems']}"
        return f"{ov['totalItems']} 条 / {ov['totalSources']} 源 / {ov['totalClusters']} 簇"

    def d08() -> str:
        for it in news["items"]:
            assert it.get("title"), f"{it['id']} 缺标题"
            assert it.get("summary"), f"{it['id']} 缺摘要"
            assert it.get("sources"), f"{it['id']} 缺来源"
        return f"{len(news['items'])} 条字段完整"

    def d09() -> str:
        ids = [n["id"] for n in allx["items"]]
        assert len(ids) == len(set(ids)), "all.js 存在重复 id"
        assert allx["count"] == len(allx["items"]), "all.count 与 items 不一致"
        return "id 唯一、count 一致"

    def d10() -> str:
        # 幂等：再跑一次 apply，五个文件字节应完全一致
        before = {p.name: p.read_bytes() for p in DATA.glob("*.js")}
        r = subprocess.run([sys.executable, str(STUDIO / "apply_content.py")],
                           capture_output=True, text=True, timeout=180)
        assert r.returncode == 0, (r.stderr or r.stdout)[-300:]
        after = {p.name: p.read_bytes() for p in DATA.glob("*.js")}
        changed = [k for k in before if before[k] != after.get(k)]
        assert not changed, f"非幂等，以下文件被改写：{changed}"
        return "apply 两次结果逐字节一致"

    def d11() -> str:
        # 各报纸头条必须覆盖当期全部来源，否则概览说 10 家、报纸页只有 9 家
        papers = ch.get("papers") or {}
        assert papers, "channels.js 缺少 papers 段"
        real = {s for n in allx["items"] for s in (n.get("sources") or [])}
        assert papers["sourceCount"] == len(real), \
            f"papers.sourceCount={papers['sourceCount']} ≠ 当期来源 {len(real)}"
        assert len(papers["heads"]) == len(real), \
            f"报纸头条 {len(papers['heads'])} 家 ≠ 来源 {len(real)} 家"
        return f"{len(real)} 家来源均有头条"

    check("D01", "所有数据条目都属于当前期次", d01)
    check("D02", "五个数据文件期次一致", d02)
    check("D03", "条数与当期/收录自洽", d03)
    check("D04", "今日最热条数合法（1~20）", d04)
    check("D05", "首页与热20 条目可被详情页索引", d05)
    check("D06", "频道条目可被详情页索引", d06)
    check("D07", "概览统计与当期数据一致", d07)
    check("D08", "当期条目字段完整", d08)
    check("D09", "id 唯一、count 自洽", d09)
    check("D10", "apply 幂等", d10)
    check("D11", "各报纸头条覆盖全部来源", d11)


# ============================ 工程结构 ============================

def run_structure_checks() -> None:
    print("\n[工程结构]")
    app_json = json.loads((APP / "app.json").read_text(encoding="utf-8"))

    def s01() -> str:
        missing = []
        for p in app_json["pages"]:
            for ext in ("js", "wxml", "wxss", "json"):
                f = APP / f"{p}.{ext}"
                if not f.exists():
                    missing.append(f"{p}.{ext}")
        assert not missing, f"缺少文件：{missing[:5]}"
        return f"{len(app_json['pages'])} 个页面四件套齐全"

    def s02() -> str:
        pages = set(app_json["pages"])
        for t in app_json["tabBar"]["list"]:
            assert t["pagePath"] in pages, f"TabBar 路径不在 pages：{t['pagePath']}"
        assert len(app_json["tabBar"]["list"]) == 5, "TabBar 应为 5 项"
        return "5 个 Tab 路径有效"

    def s03() -> str:
        bad = []
        for f in list(APP.glob("*.json")) + list(APP.glob("pages/**/*.json")):
            try:
                json.loads(f.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                bad.append(f"{f.name}: {exc}")
        assert not bad, f"非法 JSON：{bad[:3]}"
        return "全部 JSON 可解析"

    def s04() -> str:
        files = sorted(APP.glob("pages/**/*.js")) + sorted(APP.glob("utils/*.js")) \
            + sorted(DATA.glob("*.js")) + [APP / "app.js"]
        bad = []
        for f in files:
            r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
            if r.returncode != 0:
                bad.append(f"{f.name}: {(r.stderr or '').strip().splitlines()[-1:]}")
        assert not bad, f"语法错误：{bad[:3]}"
        return f"{len(files)} 个 JS 通过 node --check"

    def s05() -> str:
        # 页面里不得残留硬编码的旧日期（期次必须从数据来）
        pat = re.compile(r"2026-12-0[1-6]|2026120[1-6]")
        hits = []
        for f in APP.glob("pages/**/*"):
            if f.suffix not in (".js", ".wxml", ".wxss", ".json"):
                continue
            for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                if pat.search(line):
                    hits.append(f"{f.relative_to(APP)}:{i}")
        assert not hits, f"硬编码旧日期：{hits[:5]}"
        return "无硬编码旧日期"

    def s06() -> str:
        banned = ("<div", "<span", "<script", "<iframe")
        hits = []
        for f in APP.glob("pages/**/*.wxml"):
            text = f.read_text(encoding="utf-8")
            for b in banned:
                if b in text:
                    hits.append(f"{f.name}:{b}")
        assert not hits, f"WXML 含 HTML 标签：{hits[:5]}"
        return "WXML 无禁用标签"

    def s07() -> str:
        # 页面不得发网络请求（纯本地数据产品）
        hits = []
        for f in list(APP.glob("pages/**/*.js")) + list(APP.glob("utils/*.js")):
            text = f.read_text(encoding="utf-8")
            for api in ("wx.request", "wx.uploadFile", "wx.downloadFile", "wx.connectSocket"):
                if api in text:
                    hits.append(f"{f.name}:{api}")
        assert not hits, f"存在网络请求：{hits[:5]}"
        return "无网络请求（纯本地）"

    check("S01", "页面四件套齐全", s01)
    check("S02", "TabBar 路径有效", s02)
    check("S03", "全部 JSON 合法", s03)
    check("S04", "全部 JS 语法正确", s04)
    check("S05", "无硬编码旧日期", s05)
    check("S06", "WXML 无禁用标签", s06)
    check("S07", "无网络请求", s07)


# ============================ 后台接口 ============================

def _get(url: str) -> tuple[int, bytes]:
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def _post(url: str, payload: dict[str, Any]) -> tuple[int, bytes]:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def run_api_checks(base: str) -> None:
    print(f"\n[后台接口] {base}")
    content = json.loads(CONTENT.read_text(encoding="utf-8"))
    date = edition.edition_date(content)
    allx = load_js(DATA / "all.js")

    def b01() -> str:
        code, body = _get(f"{base}/api/health")
        assert code == 200, f"HTTP {code}"
        assert json.loads(body)["ok"] is True
        return "服务存活"

    def b02() -> str:
        code, body = _get(f"{base}/api/edition")
        assert code == 200, f"HTTP {code}"
        d = json.loads(body)
        assert d["date"] == date, f"date={d['date']}"
        assert d["total"] == len(allx["items"]), f"total={d['total']} ≠ {len(allx['items'])}"
        assert d["included"] == d["total"], "当期条目应全部收录"
        return f"{d['total']} 条 / {d['sources']} 源"

    def b03() -> str:
        code, body = _get(f"{base}/api/content")
        assert code == 200, f"HTTP {code}"
        d = json.loads(body)
        # 后台保留全量档案（可切「全部日期」查看），但期次字段必须存在
        assert d["meta"]["editionDate"] == date, "meta.editionDate 缺失或错误"
        assert len(d["news"]) > len(allx["items"]), "全量档案不应被裁剪"
        return f"全量 {len(d['news'])} 条（含历史），期次 {date}"

    def b04() -> str:
        code, body = _get(f"{base}/api/preview")
        assert code == 200, f"HTTP {code}"
        html = body.decode("utf-8")
        assert "2026" in html and date.replace("-", "") in html, "预览页未体现期次"
        assert "2026-12-06" not in html.split("<body")[0], "预览页眉残留旧日期"
        return f"{len(html)} 字节"

    def b05() -> str:
        code, body = _get(f"{base}/api/classify")
        assert code == 200, f"HTTP {code}"
        d = json.loads(body)
        n = len(d.get("items") or d.get("results") or [])
        assert n <= len(allx["items"]), f"分类结果 {n} 条超过当期 {len(allx['items'])}"
        return f"分类分析 {n} 条（当期口径）"

    def b06() -> str:
        code, body = _get(f"{base}/api/workflow/data")
        assert code == 200, f"HTTP {code}"
        d = json.loads(body)
        assert len(d.get("candidates") or []) == 20, "候选应为 20 条"
        return f"选题 {d.get('date')} / {len(d['candidates'])} 候选"

    def b07() -> str:
        bad = []
        for p in ("/", "/index.html", "/hot.html", "/smart.html", "/cats.html",
                  "/sources.html", "/workflow.html", "/preview"):
            code, _ = _get(f"{base}{p}")
            if code != 200:
                bad.append(f"{p}={code}")
        assert not bad, f"页面异常：{bad}"
        return "8 个页面全部 200"

    def b08() -> str:
        # 保存闭环：改一条「当期且已收录」的标题 → 保存 → 数据层更新 → 再改回
        # 目标必须按 edition.in_edition() 选，不能用 time[:10] == date：
        # 欧美条目存 UTC，字符串日期口径会把不在当期的条目选进来，断言必失败。
        # try/finally 保证断言失败时也回滚，不往 content.json 留〔自检标记〕。
        before = CONTENT.read_bytes()
        d = json.loads(before.decode("utf-8"))
        candidates = [n for n in edition.edition_news(d) if n.get("included")]
        assert candidates, "当期没有已收录条目，无法做保存闭环"
        target = candidates[0]
        origin = target["title"]
        target["title"] = origin + "〔自检标记〕"
        try:
            code, body = _post(f"{base}/api/content", d)
            assert code == 200, f"保存失败 HTTP {code}: {body[:200]}"
            news_js = load_js(DATA / "news.js")
            assert any(n["title"].endswith("〔自检标记〕") for n in news_js["items"]), \
                "保存后小程序数据未更新"
        finally:
            d2 = json.loads(CONTENT.read_text(encoding="utf-8"))
            for n in d2["news"]:
                if n["id"] == target["id"]:
                    n["title"] = origin
            code, body = _post(f"{base}/api/content", d2)
            assert code == 200, f"回滚失败 HTTP {code}: {body[:200]}"
            news_js = load_js(DATA / "news.js")
            assert not any(n["title"].endswith("〔自检标记〕") for n in news_js["items"]), \
                "回滚未生效"
        return "保存 → 数据更新 → 回滚 闭环通过"

    def b09() -> str:
        # 非法内容必须 422 且回滚，不能污染真源
        #
        # 注意：不能用 `time[:10] != date` 造「当期为空」——期次口径是「地区当地日」，
        # 欧美条目存的是 UTC 前一天（如 12-06T23:36Z = 当地 12-06 / 北京 12-07），
        # 按字符串日期过滤会留下大量当期条目，校验就不会触发。
        # 这里直接用 edition.in_edition 判断，才是真正的「当期一条不剩」。
        # 另外必须 try/finally 兜底：万一接口误判为 200 并落盘，也要把真源还原。
        import edition as _ed
        before = CONTENT.read_bytes()
        try:
            d = json.loads(before.decode("utf-8"))
            d["news"] = [n for n in d["news"]
                         if not _ed.in_edition(n, _ed.edition_date(d))]
            assert not _ed.edition_news(d), "构造失败：仍有当期条目"
            code, body = _post(f"{base}/api/content", d)
            assert code == 422, f"非法内容应 422，实际 {code}"
        finally:
            if CONTENT.read_bytes() != before:
                CONTENT.write_bytes(before)
        assert CONTENT.read_bytes() == before, "校验失败后真源被污染"
        return "非法内容 422 + 回滚"

    check("B01", "健康检查", b01)
    check("B02", "期次接口口径正确", b02)
    check("B03", "内容接口保留全量档案", b03)
    check("B04", "预览渲染体现期次", b04)
    check("B05", "智能分类按当期口径", b05)
    check("B06", "选题数据可读", b06)
    check("B07", "全部页面路由可访问", b07)
    check("B08", "保存 → 应用 → 回滚 闭环", b08)
    check("B09", "非法内容 422 并回滚", b09)


def run_logic_tests() -> None:
    print("\n[前端逻辑]")
    script = STUDIO / "tests" / "logic_test.js"
    r = subprocess.run(["node", str(script)], capture_output=True, text=True)
    out = (r.stdout or "") + (r.stderr or "")
    for line in out.splitlines():
        if line.strip().startswith(("ok", "FAIL")) or "通过" in line:
            print("  " + line.strip() if not line.startswith("  ok") else line)
    if r.returncode != 0:
        FAIL.append(("F00", "前端逻辑测试失败"))
    else:
        PASS.append("F00")


def run_page_smoke() -> None:
    """页面级冒烟：15 个页面全部挂载并跑 onLoad/onShow + 主要交互。"""
    print("\n[页面冒烟]")
    script = STUDIO / "tests" / "pages_smoke.js"
    r = subprocess.run(["node", str(script)], capture_output=True, text=True)
    out = (r.stdout or "") + (r.stderr or "")
    fails = [ln.strip() for ln in out.splitlines() if ln.strip().startswith("FAIL")]
    summary = [ln.strip() for ln in out.splitlines() if "页面冒烟] 通过" in ln]
    for ln in summary:
        print("  " + ln)
    if r.returncode != 0 or fails:
        for ln in fails[:5]:
            print("  " + ln)
        FAIL.append(("P01", f"页面冒烟失败：{fails[:3]}"))
    else:
        PASS.append("P01")
        print("  ok   P01 15 个页面挂载与主要交互均无异常")


def main() -> int:
    ap = argparse.ArgumentParser(description="NewsRadar 自检")
    ap.add_argument("--api", default="http://127.0.0.1:8787")
    ap.add_argument("--no-api", action="store_true")
    args = ap.parse_args()

    content = json.loads(CONTENT.read_text(encoding="utf-8"))
    print(f"NewsRadar 自检 · 期次 {edition.edition_date(content)}")

    run_data_checks()
    run_structure_checks()
    run_logic_tests()
    run_page_smoke()
    if not args.no_api:
        try:
            _get(f"{args.api}/api/health")
        except Exception:
            print(f"\n[后台接口] 跳过：{args.api} 不可达")
        else:
            run_api_checks(args.api)

    total = len(PASS) + len(FAIL)
    print(f"\n结果：通过 {len(PASS)} / {total}")
    if FAIL:
        print("失败：")
        for cid, msg in FAIL:
            print(f"  - {cid} {msg}")
        return 1
    print("全部通过 ✅")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
