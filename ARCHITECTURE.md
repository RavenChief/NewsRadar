# NewsRadar 架构设计文档

| 项 | 内容 |
|---|---|
| 版本 | v2.0.0（双链合一） |
| 更新 | 2026-12-07 |
| 角色 | Python 代码重构架构师 |
| 依据 | AI 架构六层模型（感知 / 记忆 / 推理规划 / 工具动作 / 输出 / 安全监控） |

---

## 1. 重构背景与目标

重构前，项目由两条互不隶属的链组成：

- **采集分析链**（原 `News_Reader`）：抓取 → 翻译 → 聚类 → 差异 → 日报，纯本地 Ollama，零付费调用。
- **写作发布链**（原 `temp_20261203_01/writing_agent`）：选题 → 历史核查 → 深度评论 → 审校 → 发布 → 多渠道分发，依赖 DeepSeek 付费接口。

存在问题：

1. **重复实现**：`newsradar_core.py` 与 `newsreader/core.py` 内容完全一致，两份拷贝易漂移。
2. **双 CLI 分裂**：`newsreader` 与 `news-writing-agent` 各自解析参数，无法统一调用。
3. **命令定义漂移风险**：写作链参数若在两个 CLI 各写一遍，改一处漏一处。
4. **打包资源分散**：章程、Skill、审校规则未纳入统一构建，换环境即失效。

**目标**：按 AI 六层架构重组为单一工程、单一 CLI、单一构建产物；消除重复；保留两条链的全部能力与既有命令契约。

---

## 2. 六层架构映射

| 层 | 职责 | 采集分析链模块 | 写作发布链模块 | 本次动作 |
|---|---|---|---|---|
| 1 感知层 | 采集与清洗原始信息 | `fetch_rss`、`fetch_list`、`merge` | — | 保持，纳入统一 CLI |
| 2 记忆层 | 上下文 / 知识库 / 配置 | `resources/*.json`、digest 中间产物 | `history-cache`、`charter`、`skills` | 数据集中，构建内置 |
| 3 推理规划层 | 理解、拆解、决策、生成 | `translate`、`cluster`、`diff`、`summarize` | `propose`、`research`、`run`、`revise`、`recheck` | 双链编排统一入口 |
| 4 工具 / 动作层 | 模型与 API 调用 | `core`（Ollama / 代理 / env） | `deepseek`、`images`、`wechat`、`publish` | **消除 core 重复**，建门面 |
| 5 输出层 | 结果整理与交付 | `daily`（HTML 日报） | `distribute`（9 文件）、公众号草稿 | 统一 CLI 暴露 |
| 6 安全 / 监控层 | 过滤、审计、状态、成本 | — | `audit`、`models.validate_brief`、`run_state` 状态机 | 保留护栏与人工审批 |

> 安全监控层为贯穿层：事实状态分级（reported / official / corroborated）、来源引用校验、双重审校（factual + review）、`publish` 强制 `--approved-by-user`、`wechat-draft` 只建草稿不群发。

---

## 3. 关键架构决策

### 决策 1：用门面消除重复实现（ADR-001）

`newsradar_core.py` 由"重复拷贝"改为**薄转发门面**，实现唯一真源落在 `newsreader.core`。

- 收益：写作链既有 `from newsradar_core import ...` 零改动，回归风险为零；打包只内置一份实现。
- 取舍：保留一个兼容模块名，但不再承载逻辑。

### 决策 2：命令定义单一真源（ADR-002）

写作链命令参数集中在 `writing_agent.cli.attach_commands()`：

- 独立 CLI：`build_parser()` 以 `with_workdir=False` 挂接，保持历史行为。
- 统一 CLI：`newsreader` 以 `with_workdir=True` 挂接，自动注入 `--workdir`。
- 分派集中在 `writing_agent.cli.dispatch()`，两个 CLI 共用。

### 决策 3：双链合一但能力隔离（ADR-003）

统一 `newsreader` CLI 暴露全部命令，但两条链的数据与依赖保持隔离：

- 采集链不触发付费接口；写作链仅在调用时才读取 `DEEPSEEK_API_KEY`。
- 未设置密钥时，写作链命令给出明确错误，不影响采集链。

### 决策 4：资源随包内置（ADR-004）

`build.sh` 通过 `--add-data` 内置 charter / skills / references，`--collect-submodules` 收全两个包，`--hidden-import` 覆盖四个顶层脚本。可执行文件可在任意工作目录运行。

---

## 4. 统一命令接口

```bash
# 采集分析链（本地 Ollama，零付费）
newsreader pipeline --workdir ./data
newsreader fetch --workdir ./data
newsreader translate --workdir ./data --limit 5
newsreader cluster --workdir ./data
newsreader diff --workdir ./data
newsreader daily --workdir ./data --date 2026-12-07

# 写作发布链（需 DEEPSEEK_API_KEY）
newsreader propose --date 2026-12-07 --count 20 --workdir ./data
newsreader research --draft <run> --select "1 2 3 4 5"
newsreader run --draft <run> --select 3
newsreader recheck --draft <run>
newsreader revise --draft <run> --index 1 --note "补充来源"
newsreader publish --draft <run> --approved-by-user
newsreader distribute --draft <run> --json

# 自检
newsreader selftest --workdir /tmp
```

**边界不变**：`publish` 必须显式 `--approved-by-user`；`wechat-draft` 只建草稿、不群发；`distribute --json` 成功/失败均输出结构化 JSON，失败退出码 2。

---

## 5. 依赖与配置

| 类别 | 依赖 | 说明 |
|---|---|---|
| 运行时 | Python 标准库 | 打包产物无需外部 Python |
| 本地服务 | Ollama `127.0.0.1:11434` | `qwen2.5:7b-instruct` / `bge-m3`，仅采集链 |
| 抓取代理 | `127.0.0.1:17890` | 可用 `GEPROXY` 覆盖 |
| 付费接口 | DeepSeek API | 仅写作链，需 `DEEPSEEK_API_KEY` |
| 构建期 | PyInstaller ≥ 6.0 | `build/build.sh` 自动创建 venv |

---

## 6. 分层质量约束

1. **单一真源**：配置、命令参数、core 实现各只有一份；新增知识点/命令不得复制定义。
2. **能力隔离**：采集链常量路径不得出现付费 SDK 调用；写作链密钥缺失时快速失败。
3. **可移植**：所有资源相对 `__file__` 解析，打包后任意 cwd 可用。
4. **可验证**：`selftest` 同时校验双链模块、章程、Skill 与配置完整性。
5. **安全护栏**：事实分级、来源校验、人工审批与草稿边界不得以重构名义弱化。
