#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""向量聚类：bge-m3 生成标题向量，按语义相似度合并同一事件，并标出数字冲突。"""
import argparse, json, sys, time

from newsradar_core import nums, ollama_embed


def cos(a, b):
    return sum(x * y for x, y in zip(a, b))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="daily-digest-zh.json")
    ap.add_argument("--model", default="bge-m3")
    ap.add_argument("--thr", type=float, default=0.82)
    ap.add_argument("--margin", type=float, default=0.05)
    ap.add_argument("--out", default="clusters-vec")
    a = ap.parse_args()

    docs = json.load(open(a.data, encoding="utf-8"))
    t0 = time.time()
    for i, d in enumerate(docs, 1):
        text = d.get("title_zh") or d["title"]
        d["vec"] = ollama_embed(text, a.model)
        d["nums"] = nums(d["title"])
        if i % 40 == 0:
            print(f"  向量 {i}/{len(docs)}  {time.time()-t0:.0f}s", file=sys.stderr)

    order = sorted(range(len(docs)), key=lambda i: -len(docs[i].get("title_zh") or docs[i]["title"]))
    buckets = []
    for i in order:
        A = docs[i]
        best, best_sim = None, 0.0
        for b in buckets:
            if len(b["members"]) >= 6:
                continue
            if any(docs[m]["source"] == A["source"] for m in b["members"]):
                continue
            sims = [cos(A["vec"], docs[m]["vec"]) for m in b["members"]]
            if min(sims) < a.thr - a.margin:
                continue
            s = sum(sims) / len(sims)
            if s >= a.thr and s > best_sim:
                best, best_sim = b, s
        if best:
            best["members"].append(i)
            best["sim"] = min(best["sim"], best_sim)
        else:
            buckets.append({"members": [i], "sim": 1.0})

    clusters = []
    for b in buckets:
        ms = [docs[i] for i in b["members"]]
        clusters.append({
            "members": ms, "size": len(ms),
            "sources": sorted({m["source"] for m in ms}),
            "regions": sorted({m["region"] for m in ms}),
            "sim": round(b["sim"], 3),
            "conflict": _conflict(ms),
        })
    clusters.sort(key=lambda c: (-c["size"], -len(c["sources"])))

    md = ["# 向量聚类结果", "", f"- 条目 {len(docs)} · 簇 {len(clusters)} · "
          f"多源簇 {sum(1 for c in clusters if len(c['sources']) > 1)} · 阈值 {a.thr}", ""]
    for idx, c in enumerate(clusters, 1):
        tag = " · 数字冲突" if c["conflict"] else ""
        md.append(f"\n## {idx}. {c['members'][0].get('title_zh') or c['members'][0]['title'][:50]}")
        md.append(f"`{c['size']} 条 · {len(c['sources'])} 家 · 相似度 {c['sim']}{tag}`")
        for m in c["members"]:
            md.append(f"- [{m['source']}] {m['title'][:64]}")
        if c["conflict"]:
            md.append(f"\n> 数字不一致：{c['conflict']}")
        md.append("")

    json.dump([{k: v for k, v in c.items() if k != "members"} | {"titles": [
        {"source": m["source"], "title": m["title"], "title_zh": m.get("title_zh"),
         "url": m["url"], "region": m["region"]} for m in c["members"]]}
        for c in clusters], open(a.out + ".json", "w", encoding="utf-8"),
        ensure_ascii=False, indent=1)
    open(a.out + ".md", "w", encoding="utf-8").write("\n".join(md))

    multi = [c for c in clusters if len(c["sources"]) > 1]
    print(f"条目 {len(docs)} · 簇 {len(clusters)} · 多源簇 {len(multi)} · "
          f"数字冲突 {sum(1 for c in multi if c['conflict'])}")
    for c in multi[:10]:
        first = c["members"][0]
        print(f"  [{c['size']}条/{len(c['sources'])}家 sim={c['sim']}] "
              f"{(first.get('title_zh') or first['title'])[:40]}")


def _conflict(ms):
    """簇内各来源的数字集合若不一致，返回说明。"""
    per = {m["source"]: m["nums"] for m in ms if m["nums"]}
    if len(per) < 2:
        return ""
    vals = {tuple(sorted(v)) for v in per.values()}
    if len(vals) <= 1:
        return ""
    return "；".join(f"{s}: {','.join(sorted(v))}" for s, v in list(per.items())[:4])


if __name__ == "__main__":
    main()
