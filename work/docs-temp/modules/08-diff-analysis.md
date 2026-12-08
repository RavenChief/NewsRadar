# 差异分析模块

> 模块：`analyze_diff.py`
> 最后更新：2026-12-04

---

## 一、模块概述

对多源新闻簇执行 L1–L4 四层差异分析，输出 JSON 与 Markdown，供写作 Agent 读取。

**输入**：`clusters-hybrid.json`（聚类结果）、`daily-digest-zh.json`（补充正文与分组）
**产出**：`clusters-hybrid-diff.json`、`clusters-hybrid-diff.md`

默认只分析多源簇；`--all` 可包含单源簇。

---

## 二、四层差异

| 层级 | 说明 | 判定方式 | 门槛 |
|------|------|----------|------|
| **L1** | 事实冲突 | 抽取数字与上下文中单位，交给 LLM 判定冲突，并过滤同一来源自相矛盾 | ≥2 篇且至少一篇含数字 |
| **L2** | 信息增量 | LLM 按来源列出独家信息，解析 `来源 \\| 条目` 行并模糊匹配来源名 | ≥2 个不同来源 |
| **L3** | 表述框架 | LLM 给每个来源 1–2 个 3–6 字框架标签与叙事侧重 | ≥2 个不同来源 |
| **L4** | 中外视角 | 按 `group` 分为 A 组（中国大陆/华语）与 B 组（欧美/日本），LLM 对比关注点与关键差异 | 必须同时有 A、B 组来源 |

`group` 来自 `region_to_group()` 对来源地区的映射。没有跨组来源时 L4 只记录“不满足门槛”，不影响 L1–L3。

---

## 三、处理流程

```python
clusters = json.load("clusters-hybrid.json")
digest = json.load("daily-digest-zh.json")
clusters = inject_body(clusters, digest)      # 用 URL 补正文/摘要

for cluster in clusters:
    if only_multi and cluster["size"] < 2:
        continue
    result = analyze_cluster(cluster)          # L1 → L2 → L3 → L4
    results.append(result)

json.dump(results, "clusters-hybrid-diff.json")
open("clusters-hybrid-diff.md").write(render_md(results))
```

单层失败只记录 `status`，不中止其他层；`_llm()` 捕获异常后返回空字符串，对应层标记“LLM 不可用”。

---

## 四、实现要点

- `_llm(prompt, timeout=180)`：通过 `newsradar_core.ollama_generate()` 调用 `qwen2.5:7b-instruct`，温度 0、`num_predict=512`。
- `fix_json(raw)`：清理代码块、截取首个 JSON 对象并修复常见尾逗号；失败时打印原文前 200 字。
- `extract_numbers()`：抽取数字、单位与 30 字上下文，过滤年份等噪声单位。
- `extract_entities()`：粗抽中文机构后缀词与大写英文实体，用于 L2 提示。
- `_match_source()`：把模型输出的来源简称匹配回原始来源名。
- `render_md()`：生成层级统计与逐簇结果；JSON 保留完整 `titles`、`sources`、`regions`、`groups`。

---

## 五、命令行

```bash
python3 analyze_diff.py                       # 默认多源簇
python3 analyze_diff.py --all                 # 包含单源簇
python3 analyze_diff.py --out /tmp/diff       # 自定义输出前缀
python3 analyze_diff.py --clusters clusters-hybrid.json --digest daily-digest-zh.json
```

---

## 六、开发注意事项

1. **新增层级**：添加 `l5_xxx(titles)`、对应 prompt，并在 `analyze_cluster()` 中写入结果，在 `render_md()` 中增加统计。
2. **调整判定**：L1 的数字抽取与误判过滤、L2/L3 的来源门槛都在对应函数内。
3. **调整分组**：修改 `REGION_GROUP` / `region_to_group()`；L4 依赖 `group` 字段。
4. **调试单簇**：当前没有 `--cluster-id` 参数；可临时在 `main()` 的循环中加过滤，或用 Python 直接调用 `analyze_cluster(cluster)`。
5. **无跨组数据**：L4 为空属于正常数据状态，不应视为失败。

---

## 七、常见问题

| 问题 | 原因 | 解决 |
|---|---|---|
| L1 总是“无数字信息” | 标题与正文都没有可识别数字 | 检查 `inject_body()` 是否补到正文 |
| L1 JSON 解析失败 | 模型输出带解释或代码块 | 查看 stderr 的原文前 200 字，必要时强化 prompt |
| L2 增量来源对不上 | 模型输出简称 | 检查 `_match_source()` 或补充别名 |
| L4 一直不满足门槛 | 簇内没有 A/B 两组来源 | 属正常；不要伪造分组 |
| 所有层都“LLM 不可用” | Ollama 未启动或模型缺失 | `ollama list`，预热 `qwen2.5:7b-instruct` |
