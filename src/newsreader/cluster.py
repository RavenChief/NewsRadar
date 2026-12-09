#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""混合聚类：bge-m3 召回候选对，qwen2.5 判定是否同一事件，再合并成簇。"""
import argparse, json, sys, time

from newsreader.core import UnionFind, load_env_file, local_llm_model, nums, ollama_embed, ollama_generate

PROMPT = (
    "你是一个只有两个词的分类器。读完两条标题后，只能输出「是」或「否」，不能输出任何其他字。\n"
    "判断规则：同一事件 = 时间/地点/事件类型一致（允许伤亡数字不同）。\n"
    "示例：A=基辅遭袭致10人死亡；B=乌克兰称俄军袭击造成24人死亡 → 是\n"
    "示例：A=最高法院审理步枪禁令；B=参议院通过法案 → 否\n"
    "现在判断。只输出一个字「是」或「否」：\nA：%s\nB：%s"
)


def ask(a, b, model):
    out = ollama_generate(PROMPT % (a, b), model, num_predict=32, timeout=120)
    # 更宽松：输出含"是"且不含"否"就算通过（防止模型啰嗦但关键词在里面）
    has_yes = "是" in out
    has_no = "否" in out
    if has_yes and not has_no:
        return True
    # 模型输出 "不是同一事件" 这种长文本的情况
    if out.startswith("是") or out.lower().startswith("yes"):
        return True
    return False


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="daily-digest-zh.json")
    ap.add_argument("--emb", default="bge-m3")
    ap.add_argument("--llm", default=None, help="默认取 NEWSRADAR_LOCAL_MODEL")
    ap.add_argument("--recall", type=float, default=0.55)
    ap.add_argument("--out", default="clusters-hybrid")
    a = ap.parse_args(argv)
    load_env_file()
    model = a.llm or local_llm_model()

    docs = json.load(open(a.data, encoding="utf-8"))
    t0 = time.time()
    for i, d in enumerate(docs, 1):
        d["vec"] = ollama_embed(d.get("title_zh") or d["title"], a.emb)
        d["nums"] = nums(d["title"])
        if i % 50 == 0:
            print(f"  向量 {i}/{len(docs)} {time.time()-t0:.0f}s", file=sys.stderr)

    cand = []
    for i in range(len(docs)):
        for j in range(i + 1, len(docs)):
            if docs[i]["source"] == docs[j]["source"]:
                continue
            s = sum(x * y for x, y in zip(docs[i]["vec"], docs[j]["vec"]))
            if s >= a.recall:
                cand.append((s, i, j))
    cand.sort(reverse=True)
    print(f"候选对 {len(cand)} 组，交给模型判定", file=sys.stderr)

    uf = UnionFind(len(docs))
    kept = 0
    for k, (s, i, j) in enumerate(cand, 1):
        if uf.find(i) == uf.find(j):
            continue
        A = docs[i].get("title_zh") or docs[i]["title"]
        B = docs[j].get("title_zh") or docs[j]["title"]
        try:
            ok = ask(A, B, model)
        except Exception as e:
            print(f"    判定异常 {e}", file=sys.stderr)
            ok = s >= 0.72  # 模型不可用时退回高阈值
        if ok:
            uf.union(i, j)
            kept += 1
        if k % 10 == 0:
            print(f"  判定 {k}/{len(cand)}  确认 {kept}", file=sys.stderr)

    groups = {}
    for i in range(len(docs)):
        groups.setdefault(uf.find(i), []).append(docs[i])

    clusters = []
    for ms in groups.values():
        per = {m["source"]: m["nums"] for m in ms if m["nums"]}
        vals = {tuple(sorted(v)) for v in per.values()}
        conflict = ""
        if len(vals) > 1:
            conflict = "；".join(f"{s}:{','.join(sorted(v))}" for s, v in list(per.items())[:4])
        clusters.append({"members": ms, "size": len(ms),
                         "sources": sorted({m["source"] for m in ms}),
                         "regions": sorted({m["region"] for m in ms}),
                         "conflict": conflict,
                         "langs": sorted({m.get("lang0", "") for m in ms})})
    clusters.sort(key=lambda c: (-c["size"], -len(c["sources"])))

    md = ["# 混合聚类结果", "", f"- 条目 {len(docs)} · 簇 {len(clusters)} · "
          f"多源簇 {sum(1 for c in clusters if len(c['sources'])>1)} · 召回阈值 {a.recall}", ""]
    for idx, c in enumerate(clusters, 1):
        tag = " · **数字冲突**" if c["conflict"] else ""
        md.append(f"\n## {idx}. {c['members'][0].get('title_zh') or c['members'][0]['title'][:50]}")
        md.append(f"`{c['size']} 条 · {len(c['sources'])} 家{tag}`")
        for m in c["members"]:
            md.append(f"- [{m['source']}] {m['title'][:66]}")
        if c["conflict"]:
            md.append(f"\n> {c['conflict']}")
        md.append("")

    json.dump([{k: v for k, v in c.items() if k != "members"} | {"titles": [
        {"source": m["source"], "title": m["title"], "title_zh": m.get("title_zh"),
         "url": m["url"], "region": m["region"]} for m in c["members"]]}
        for c in clusters], open(a.out + ".json", "w", encoding="utf-8"),
        ensure_ascii=False, indent=1)
    open(a.out + ".md", "w", encoding="utf-8").write("\n".join(md))

    multi = [c for c in clusters if len(c["sources"]) > 1]
    print(f"条目 {len(docs)} · 簇 {len(clusters)} · 多源簇 {len(multi)} · "
          f"数字冲突 {sum(1 for c in multi if c['conflict'])} · 耗时 {time.time()-t0:.0f}s")
    for c in multi:
        print(f"  [{c['size']}条/{len(c['sources'])}家] {(c['members'][0].get('title_zh') or c['members'][0]['title'])[:44]}")


if __name__ == "__main__":
    main()
