# NewsRadar 产品开发文档

> 最后更新：2026-12-05
> 下次 Review：2026-12-14
> **变更计数规则**：每 10 次开发变更后必须统一更新本文档和功能模块文档

---

## 一、产品概述

NewsRadar 是一个本地 CLI 工具，每天从 Chrome 书签的 60+ 来源抓取 160+ 条国际新闻，聚类同事件，产出多源差异分析 + 深度评论 + 日报 HTML。

**核心产物**：`news-daily-YYYY-MM-DD.html`

**用户画像**：关注国际时事的中国普通读者，希望看到有深度、有幽默感、跟中国相关的新闻评论。

---

## 二、功能模块

> 详细文档见 [modules/](modules/) 目录

| 模块 | 文档 | 脚本 | 功能 |
|------|------|------|------|
| **数据采集** | [01-data-collection.md](modules/01-data-collection.md) | rss_run.py / list_run.py / fix_reuters.py / merge_fetch.py / source_survey.py | RSS + 列表页 + Reuters 解码 + 抓正文；来源由 `survey-result.json` 驱动 |
| **翻译** | [02-translation.md](modules/02-translation.md) | translate.py | 中文跳过；日文 Google 优先，其他 Ollama 优先，云端可选兜底 |
| **聚类** | [03-clustering.md](modules/03-clustering.md) | cluster.py / embed_cluster.py / verify_cluster.py | 词频、向量与混合聚类实验；定时流水线使用 `verify_cluster.py` |
| **差异分析** | [08-diff-analysis.md](modules/08-diff-analysis.md) | analyze_diff.py | L1–L4 四层差异 |
| **概述生成** | [04-summary.md](modules/04-summary.md) | gen_summary.py | 30–55 字概述 + 质量门 + 一次重试 |
| **深度评论** | [05-deep-commentary.md](modules/05-deep-commentary.md) | news_writing_agent.py / gen_script_deep.py（旧基线） | 固定章程 + StoryBrief + 分阶段审校 + 人工发布 |
| **日报构建** | [06-daily-report.md](modules/06-daily-report.md) | build_daily.py | 渲染日报 HTML；import 无副作用 |
| **共享核心** | 本文 3.5 | newsradar_core.py | 数字提取、并查集、Ollama 调用、代理与 `.env` 加载 |
| **定时任务** | [07-scheduler.md](modules/07-scheduler.md) | nr_pipeline.sh / com.newsradar.daily.plist | 每日 07:30 运行采集→聚类→差异分析，不自动发布 |

### 2.1 运行流程

```text
定时流水线（launchd，07:30）
  rss_run → list_run → merge_fetch → translate → verify_cluster → analyze_diff

独立/人工步骤
  gen_summary                       # 生成 summary-zh.json
  news_writing_agent.py propose     # 全量候选 + 正文回灌，固定请求 20 题
  用户选择恰好 5 题
  news_writing_agent.py research    # 无主动时间过滤的历史检索与展示
  用户从五题短名单选择 1 题
  news_writing_agent.py run         # 人工看图后只写这一篇并审校
  用户审阅 + A/B + 按需 revise/recheck
  news_writing_agent.py publish     # 明确批准后写 script-draft.json 并构建日报
```

定时流水线不包含 `gen_summary.py`、`build_daily.py` 和写作 Agent 的发布命令；`publish` 必须由用户明确批准，禁止加入自动任务。

---

## 三、Skill 清单

### 3.1 分阶段写作 Agent（news_writing_agent.py）

**固定章程**：`writing_agent/charter/author-charter.md` v1。所有阶段共用固定语气、身份真实性和公众利益立场；模型不得改章程，每条审校记录保存章程 SHA-256。

**内部模块**：`cli.py` 解析并分发六个命令；`services.py` 负责 `propose/research/run/recheck/revise/publish` 编排、续跑、明确改选归档与落盘，每代际收尾只执行一次 `_save`；`run_state.py` 负责运行目录、状态机、选择解析、输入快照和哈希；`selection.py` 负责全量候选正文回灌、编辑兴趣评分、picker 和 shortfall；`history.py` 负责不主动限制时间的检索、`prior_report/context/current_cluster` 分类、正文质量与缓存；`pipeline.py` 负责单题写作、审校留痕、修订和哈希复检；`models.py` 校验 StoryBrief；`store.py` 提供统一的 JSON/文本原子写入；`audit.py`、`sources.py`、`images.py`、`llm.py`、`publish.py` 分别负责静态风格扫描、候选质量、真图门槛、模型调用与发布回滚。

**候选与研究输入**：`propose` 从全量 `clusters-hybrid.json` 和 `daily-digest-zh.json` 回灌正文，固定请求 20 个较有编辑价值的候选；编辑兴趣评分不是平台热榜，`clusters-hybrid-diff.json` 只提供信号。候选不足如实记录 shortfall；显式 `topic_id` 只能是安全的单一路径段，拒绝非字符串、空值、绝对路径、`.`/`..` 和路径分隔符。用户选恰好五题后，`research` 不主动按时间过滤地检索并展示历史；只有实际正文合格的 `prior_report`/`context` 才能进入 brief，`current_cluster` 不作为历史证据。

**Skill 来源**：项目内 `writing_agent/skills/` 共有 7 个 Skill，不依赖全局副本。当前 Pipeline 只直接加载其中 5 个新闻 Skill，选题、证据、评论设计/写作、去味和主编审校分阶段执行，每阶段使用独立上下文；两个黄西 Skill 是已安装的可选幽默机制能力，不是当前 CLI 的直接执行阶段。

**统一 StoryBrief**：最终入选的一篇形成 StoryBrief，包含选题理由、S1/S2… 当前报道来源、H1/H2… 合格历史来源、事实与指控、当前状态、相关方、未知项、读者影响、观察信号及最好/最坏情景。历史条目保留 `body`、`body_sha256` 和 `category`，正文只能依据 StoryBrief 和固定章程写作。

**真图门槛**：`og:image` 必须先通过真实字节下载和格式校验，再由人工实际看图确认与新闻直接相关并填写内容描述。未确认时 `run` 返回退出码 2、进入 `image_pending`；不得凭 URL、alt 或文件名猜测。批准时描述为空是可纠正的输入错误；已记录 SHA-256 的图片若字节变化必须拒绝，不能在审核后重绑定另一张图。

**命令与运行目录**：每次运行使用 `writing-output/YYYY-MM-DD/runs/<run_id>/`，`--draft` 始终指向该运行目录。`state.input_sha256`、`candidates_sha256`、`history_sha256` 绑定实际 JSON 内容，续跑和发布都会重新计算核对。

```bash
python3 news_writing_agent.py propose --date 2026-12-05 --count 20
python3 news_writing_agent.py research --draft writing-output/2026-12-05/runs/<run_id> --select 1,2,3,4,5
python3 news_writing_agent.py run --draft writing-output/2026-12-05/runs/<run_id> --select 1
python3 news_writing_agent.py run --draft writing-output/2026-12-05/runs/<run_id> --select 1 --image-decisions <决定JSON路径>
python3 news_writing_agent.py recheck --draft writing-output/2026-12-05/runs/<run_id>
python3 news_writing_agent.py revise --draft writing-output/2026-12-05/runs/<run_id> --index 1 --note "修订说明"
python3 news_writing_agent.py publish --draft writing-output/2026-12-05/runs/<run_id> --approved-by-user
python3 news_writing_agent.py distribute --draft writing-output/2026-12-05/runs/<run_id>
python3 news_writing_agent.py distribute --draft writing-output/2026-12-05/runs/<run_id> --json
```

`distribute --json` 只在标准输出打印一行 JSON：`ok`、`command`、`out`、`files`（生成文件名列表）和 `metadata`（与 `metadata.json` 同源）。失败时同样输出 JSON（`ok=false`、`error`、`error_type`）并返回退出码 2，便于 WorkBuddy 直接解析，不必读取生成文件。

`distribute` 只接受审校 `all_passed=true` 且状态为 ready/published 的单篇运行，在运行目录生成 `distribution/`：公众号、知乎、头条、小红书、B2B、合规清单、落地页和 metadata。它不调用平台 API，不自动发布；标题含隐私/未定罪表述、缺少来源归属、单一来源或图库图片未标注时写入 `risk_flags` 并在清单中要求人工处理。

### 公众号草稿

1. 公众号后台 → 设置与开发 → 基本配置，取得 AppID / AppSecret。
2. 在同一页的 IP 白名单加入当前公网 IP（本机当前为 `77.93.89.105`；使用 VPN/代理会变化，以 `--check` 报错中的 IP 为准）。
3. 在 `.env` 添加：

```bash
WECHAT_APP_ID=你的AppID
WECHAT_APP_SECRET=你的AppSecret
WECHAT_AUTHOR=NewsRadar
```

4. 校验凭据与 IP 白名单：

```bash
python3 news_writing_agent.py wechat-draft --check
```

5. 创建草稿（只建草稿，不群发）：

```bash
python3 news_writing_agent.py wechat-draft --draft writing-output/2026-12-06/runs/<run_id>
```

需要已认证的订阅号/服务号并具备草稿箱接口权限；成功后在运行目录写入 `wechat-draft.json`，不保存 access_token。

### 打包可执行文件

`dist/newsradar` 是 macOS arm64 单文件可执行程序，内置 Python 运行时、`writing_agent`、Skill、章程和审校规则，供 WorkBuddy 直接调用：

```bash
dist/newsradar --help
dist/newsradar distribute --draft /绝对路径/runs/<run_id>
dist/newsradar distribute --draft /绝对路径/runs/<run_id> --json
dist/newsradar publish --draft /绝对路径/runs/<run_id> --approved-by-user
```

- `propose` / `run` / `publish` 需要 `.env` 和采集输入文件，建议在项目根目录调用；`distribute` 可用绝对 run 路径从任意目录调用。
- 运行时仍从当前工作目录读取 `.env`，不会把密钥打进二进制。
- 重新打包时使用带 PyInstaller 的构建环境；打包后先跑 `dist/newsradar __selftest`，确认章程、Skill 和顶层模块都已内置。

`propose --count` 省略时默认为 20，提供时也只能为 20；`research --select` 必须恰好五项；`run --select` 是五题短名单中的唯一一项。状态依次为 `initialized → proposed → researched → selected/image_pending → auditing → ready/needs_human/rejected`，只有 ready 可进入 published。状态允许时用户明确改选会归档旧 attempt，不静默覆盖。

**审校与复检**：`audit.json` 同时保留 `raw_audit/factual_verdict/factual`、`raw_review/review_verdict/review` 和风格问题。Python 分配问题 ID，verdict 只逐项给出 `keep/drop` 与理由，每项一次；`pass=false` 且无 issues 的矛盾响应直接拒绝。审校绑定正文、标题、brief、章程、`audit.py` 静态规则和五个新闻 Skill 的 SHA-256；相同代际 `recheck` 零模型调用，变化才重审，复检不得改正文。真实问题不放宽，未通过稿件保存为 `needs_human`。

**发布门槛**：不带 `--approved-by-user` 必须在读取状态或草稿前拒绝。即使已批准，仍要求 `state.stage=ready`、草稿恰好一篇且正文非空、`word_count=len(script)`、`sources` 等于最终候选来源、`audit.batch_complete=true`、`audit.all_passed=true`、唯一选择属于五题短名单、输入/候选/history 内容哈希及短名单对应有效、正文/标题/brief/章程/静态审校规则/五 Skill 哈希一致、真图双门槛通过且 brief 图片与草稿一致，并重新核对实际图片字节 SHA-256。旧 2026-12-04 扁平目录或其他缺少新 `state.json` 的草稿不得补字段绕过发布。`propose/research/run/recheck/revise` 只写运行目录，不更新日报或 `script-draft.json`。

**保存与回滚边界**：每次写作、修订或复检收尾只调用一次服务层 `_save`，统一计算 `batch_complete/all_passed` 并落盘；先写阻断发布的 audit，再逐文件原子替换，避免手工拼出“分项通过、总状态失败”。发布进程捕获到异常或 `KeyboardInterrupt` 时会恢复 `script-draft.json`、本次同名 `agent-topic-N` 图片、本次日报 HTML、`audit.json` 和 `state.json`；原先不存在的 HTML 会删除，不承诺断电等进程无法执行回滚的场景。草稿保存和发布都不是跨所有文件的完整事务；异常后必须检查文件代际。发布构建的 `NEWS_DATE` 来自 `state.date`，不是 `run_id`。新流程正常只发布一张本次深度评论卡片，日报构建仍兼容最多五条旧数据，不凑五张，也不由非发布命令自动覆盖旧日报。

**回归验证**：不写死测试项数量，使用完整命令并以当次输出为准：

```bash
PYTHONPATH=.:tests/writing_agent python3 -m unittest discover \
  -s tests/writing_agent -p 'test_*.py' -v
```

### 3.2 旧版深度评论基线（gen_script_deep.py）

v11–v19 文件和旧提示词只保留作历史追溯与人工 A/B 对照，**不是新 Agent 的输入、事实来源或风格金标准**。新 Agent 仅沿用其 `pick_interesting_topics` 接口；验收期间不得运行会覆盖 `script-draft.json` 的旧生成器。

旧版曾试验相声和脱口秀技巧，并禁止谐音梗、AI 高频词、强行搞笑和拿弱势群体开玩笑。这些历史经验不替代当前独立章程，也不预设 A/B 优胜方。

### 3.3 概述生成 Skill（gen_summary.py）

**核心规则**：
- 目标 30–55 字，审计允许 20–70 字
- 覆盖“谁、在哪里、做了什么、有什么结果”
- 句末必须有 `。！？`
- PR 稿检测 → 禁止“行业/广受/受到/备受”等评价词
- 脑补词库扫描与无端推测语气检查
- 不合格时把具体问题反馈给模型重试一次；仍不合格标记失败，不静默写入

### 3.4 翻译 Skill（translate.py）

**核心规则**：
- 已是中文的标题直接跳过，写入 `title_zh` 与 `tr="原文"`
- 繁体中文走 opencc 繁简转换（`t2s`），不再原样保留
- 日文标题优先 Google Translate，因为本地 7B 翻日文质量差
- 默认链：Google Translate（零积分）→ 统一接入层（用户选中的模型）
- 本机 Ollama 保留为**显式开启**的零积分通道（`--local-model` / `NEWSRADAR_LOCAL_MODEL`），
  不再默认使用项目原先的 `qwen2.5:7b-instruct`
- 云端兜底不再直连 Groq / Gemini，统一走 `writing_agent/llm.py`
- 每级候选都经过 `quality_ok()`（中文比例、长度比例）后再采用；失败沿用原标题，不阻断后续聚类

### 3.5 共享核心（newsradar_core.py）

采集与分析脚本共用的纯工具与本地 Ollama 调用集中在此：

- `nums()`：数字集合提取，供 `cluster.py`、`embed_cluster.py`、`verify_cluster.py` 共用。
- `UnionFind`：聚类并查集。
- `ollama_generate()` / `ollama_embed()`：统一请求构造；各脚本仍保留自己的温度、token 上限、超时和异常策略。
- `configure_proxy()`：代理环境变量配置；只在各自 `main()` 内调用，import 时不再产生副作用。
- `load_env_file()`：读取项目根 `.env`，只补充未设置的环境变量，不覆盖已有值、不打印内容。

---

## 四、外部服务与配置

| 服务 | 用途 | 配置 |
|------|------|------|
| **WorkBuddy 云服务 LLM 网关** | 全部大模型调用（选题、检索、写作、审校、翻译兜底） | `NEWSRADAR_BASE_URL` + `NEWSRADAR_PUBLISHABLE_KEY`；模型由 `NEWSRADAR_MODEL` 决定 |
| **DeepSeek API** | 仅显式配置 `provider=openai` 时的兼容端点 | `DEEPSEEK_API_KEY`；模型默认 `deepseek-chat`（**非默认通道**） |
| **Ollama** | 本地 embedding、概述、聚类判定、差异分析 | `http://127.0.0.1:11434`；模型 `qwen2.5:7b-instruct`、`bge-m3` |
| **RSSHub** | Reuters / AP News 等 RSS 代理 | 本地实例 `localhost:1200`，目录 `rsshub/` |
| **GeLink Proxy** | 抓取代理 | 默认 `http://127.0.0.1:17890`，可用 `GEPROXY` 覆盖 |
| **Google Translate** | 日文标题翻译 | `translate.py` 直接请求免费 HTTP 接口，不依赖 `gtrans` 库 |
| **Groq / Gemini** | 已停用 | 原来的翻译云端兜底，现已并入统一接入层 |

### 4.1 配置项

| 名称 | 默认值 | 作用 |
|------|--------|------|
| `NEWSRADAR_LLM_PROVIDER` | `workbuddy` | 模型通道：`workbuddy`（云服务网关）/ `openai`（任意 OpenAI 兼容端点）/ `ollama`（本机） |
| `NEWSRADAR_MODEL` | `space-bunny` | **模型选型唯一真源**：换模型只改这一处，全项目生效 |
| `NEWSRADAR_BASE_URL` | 空 | `workbuddy` 通道的网关地址（云服务 publicConfig.endpoint） |
| `NEWSRADAR_PUBLISHABLE_KEY` | 空 | `workbuddy` 通道的 publishableKey |
| `NEWSRADAR_API_KEY` | 空 | `openai` 通道的 API Key |
| `NEWSRADAR_TIMEOUT` | `180` | 单次模型请求超时（秒） |
| `NEWSRADAR_TEMPERATURE` | `0.7` | 默认采样温度 |
| `NEWSRADAR_MAX_TOKENS` | `4000` | 单次输出上限 |
| `NEWSRADAR_REASONING_EFFORT` | 空（走网关默认 max） | 推理档位 `low`/`medium`/`high`/`xhigh`/`max`。思考 token 单独计费，实测 `low` 比默认 `max` 省约 8%；仅 WorkBuddy 网关支持，OpenAI 兼容端点不传 |
| `NEWSRADAR_LOCAL_MODEL` | 空 | 本机 Ollama 模型名；留空则翻译不启用本地通道 |
| `DEEPSEEK_API_KEY` | 无 | 仅 `provider=openai` 时使用；缺失时明确报错，不再回退到代码内密钥 |
| `DEEPSEEK_MODEL` | `deepseek-chat` | 仅兼容路径使用；默认通道不读它 |
| `GEPROXY` | `http://127.0.0.1:17890` | `rss_run.py` / `merge_fetch.py` 的代理地址 |
| `NEWS_DATE` | `2026-12-03` | `build_daily.py` 输出目录与页面日期；Agent 发布时从 `state.date` 注入，不从 `run_id` 推导 |
| `.env` | 项目根，可选 | 启动时由 `AgentServices.default()` 和 `gen_script_deep.main()` 补充未设置变量 |

`Http/Https/No_Proxy` 由 `newsradar_core.configure_proxy()` 在脚本 `main()` 内设置；import 脚本不会修改环境。launchd plist 当前注入 `HTTP_PROXY`、`HTTPS_PROXY`、`NO_PROXY` 与 `PATH`，不写入 API key。

### 4.2 模型选型（唯一真源）

**规则：用户在 WorkBuddy 里选哪个模型，项目就用哪个模型；不得沿用项目原先写死的模型。**

实现方式：

- 统一接入层 `writing_agent/llm.py` 提供 `build_client()` 工厂，Provider 可插拔。
- 模型只由 `NEWSRADAR_MODEL` 决定（默认 `space-bunny`），换模型改这一处即可，
  业务代码里不允许再出现具体厂商的 key / endpoint / model 名。
- 通道由 `NEWSRADAR_LLM_PROVIDER` 决定：
  - `workbuddy`：WorkBuddy 云服务网关，免密钥，消耗的是用户自己的 WorkBuddy 积分；
    只支持流式，客户端自行解析 SSE；鉴权头按 Bearer → X-Publishable-Key → query
    顺序自动探测，命中后缓存。
  - `openai`：任意 OpenAI 兼容端点（需自备 key）。
  - `ollama`：本机 Ollama，零积分。
- 旧模块 `writing_agent/deepseek.py` 降级为兼容层，只保留 `SkillLoader` 与
  `DeepSeekClient` 别名，默认通道不再走它。

---

## 五、数据文件

| 文件 | 说明 |
|------|------|
| `daily-digest.json` | merge_fetch 最新输出；条数随当日抓取变化 |
| `daily-digest-zh.json` | 含 `title_zh` 与 `tr` 翻译通道标记；`propose` 按 URL 回灌正文、摘要与时间字段 |
| `summary-zh.json` | 每条 30–55 字概述（`url → summary`） |
| `clusters-hybrid.json` | `verify_cluster.py` 的混合聚类结果；`propose` 的全量候选池 |
| `clusters-hybrid-diff.json` | `analyze_diff.py` 输出；`propose` 存在时快照，仅作编辑评分信号 |
| `clusters-vec.json` / `clusters.json` | 向量聚类与词频聚类实验输出 |
| `cat.json` | 7 类分类：科技、政治、商业经济、国际地缘、汽车、文娱健康、其他 |
| `country.json` | 来源国家映射 |
| `source-zh.json` | 来源中文译名 |
| `.fetch-memory.json` | 域名级失败记忆 |
| `script-draft.json` | 当前日报使用的深度评论；新流程正常一条，旧数据最多五条；只能由用户明确批准后的发布命令更新 |
| `writing-output/YYYY-MM-DD/runs/<run_id>/` | 独立运行的 state、inputs 快照、candidates、history/cache、真图审核、draft、audit、rejected 与改选 attempts；非发布命令不更新日报 |
| `news-daily-YYYY-MM-DD/` | 日报 HTML 与已发布图片 |
| `survey-result.json` | 来源探测与 RSS 配置 |
| `run-YYYY-MM-DD_HHMM.log` | `nr_pipeline.sh` 的 tee 日志 |
| `launchd-stdout.log` / `launchd-stderr.log` | launchd 标准输出与错误日志 |

---

## 六、开发日志

### 2026-12-03（第一天）

**数据采集**：
- 完成 42 个 RSS 源 + 20 个列表页源
- 新增 AP News（Flipboard 代理）、CBS News、The Hill
- Reuters 通过 Google News RSS + RPC 解码
- 修复 merge_fetch 代理问题（GeLink）
- 新增 5 级 fetch fallback
- 新增 RSS summary fallback（32 条兜底）

**翻译**：
- 修复日文标题翻译（7B 翻日文质量差 → gtrans 优先）
- 修复 6 条翻译问题（乱码、断句错误、术语模糊）

**概述**：
- 修复 5 条截断问题
- 新增句末句号门禁
- 新增 PR 稿检测
- 新增脑补词库扫描

**深度评论**：
- v1-v3：本地 7B → 平淡如水
- v4-v5：DeepSeek V3 → 有深度但 AI 味重
- v6-v7：去掉 AI 高频词 → 有人味但不够幽默
- v8：高级幽默五种武器 → 不够好笑
- v9：蒸馏半佛仙人/九边/听风的蚕 → 有进步
- v10：蒸馏相声（郭德纲/于谦/马三立）→ 明显好转
- v11：加入脱口秀（呼兰/何广智/徐志胜/庞博/李诞）→ 当前最佳
- 删掉谐音梗（用户要求）

**日报**：
- 数据对齐（文章数、来源数动态化）
- 话题挑选加中国相关性权重
- 配图策略：优先真图 → 抓不到跳过

### 2026-12-04

- 文档整理：按功能模块重写开发文档
- 新增分阶段写作 Agent：固定作者章程、StoryBrief、事实/风格/主编审校、真图人工内容确认和显式人工发布锁
- 保留 `gen_script_deep.py` 与 v11–v19 作为历史/A/B 基线，禁止旧稿进入新 Agent 写作上下文
- 当日旧流程真实运行结果以扁平 `writing-output/2026-12-04/` 中的审校、拒绝项和图片记录为准；这些是 legacy 草稿，不具备 2026-12-05 新流程发布资格
- 全仓重构：统一原子写入、合并流水线审校循环、抽取 `newsradar_core.py`、`build_daily.py` 改为可导入函数结构；当日完成日报快照与导入副作用回归，测试验证以完整命令输出为准
- 文档同步：产品规格补充实际文件边界与重构不变量，开发文档补充内部模块与共享核心说明
- 安全修复：移除 `gen_script_deep.py` 中的硬编码 DeepSeek API key，改为仅从 `DEEPSEEK_API_KEY` 读取；缺少密钥时明确报错。新增 `.env` 补充加载，仅在变量未设置时生效，不覆盖已有环境变量
- 文档校准：按当前代码更新功能模块表、运行流程、外部服务、配置项、数据文件、日志位置与定时任务说明；修正翻译/概述/差异分析模块的旧参数与旧函数名

### 2026-12-05

- 已批准写作流程重构：新增 `propose → 用户选五题 → research → 用户选一题 → run → recheck/revise → publish`；全量 clusters 与中文 digest 回灌正文，diff 仅作信号，候选不足如实 shortfall，不自动替选
- 新增独立运行目录和状态机：`writing-output/<date>/runs/<run_id>/` 保存输入、候选、历史、真图、草稿和审校快照；历史检索不主动时间过滤，只有正文合格材料进入 brief；明确改选归档旧 attempt
- 审校升级为原始结果、逐项 verdict 和最终结果全留痕，Python 分配问题 ID；正文/标题/brief/章程/五 Skill 哈希绑定使相同代际 recheck 零模型调用，复检不改正文
- 发布增加 ready、唯一短名单选择、输入/候选/历史内容哈希、正文非空与来源/字数一致性、当前章程/Skill/`audit.py` 规则哈希、brief 真图及实际图片字节 SHA-256 校验；未批准在读取前拒绝，失败回滚 script/images/daily HTML/audit/state，`NEWS_DATE` 使用 `state.date`
- 收尾统一为每代际一次服务层 `_save`；补齐 selected 空选择、无草稿 needs_human 临时异常同题重试、空图片描述纠正和已审图片禁止重绑定等恢复边界
- 日报新增来源健康度面板：从 `survey-result.json` 单独列出被拦截或返回 4xx 的来源，按今日是否仍有产出区分“降级可用/不可用”，不改变活跃来源统计；新增 6 项回归测试
- 修复日报 Hero 图缺失：改用首篇评论的已审真图并生成来源说明，图片缺失时渲染内置雷达占位图，移除对不存在 `assets/cluster1-nytimes.jpg` 的硬编码；新增 5 项回归测试
- 日报新流程正常只有本次一篇深度评论，保留最多五条旧数据兼容；同步设计规格、模块文档和 Skill，不为测试通过率写死测试项数量

### 2026-12-07（选题质量与繁简处理）

- **选题低价值内容过滤**：新增 `writing_agent/editorial_value.py`，识别并**直接排除**九类低新闻价值内容 —— 榜单排名、产品评测、教程说明、产品功能说明、娱乐八卦、生活软文、企业软文、促销优惠、活动预告；另排除标题结构缺陷（代词开头缺主语、被截断、缺失）
- **评分口径修正**：
  - 数字信号收紧为「金额 / 比例 / 人数 / 百分比」等有新闻意义的量，不再是任意数字即 +2（原先「2026最佳取暖器Top 8」「11月30日-12月6日」靠数字刷分）
  - 「正文充分性」不再按长度加分：产品说明与评测天然 1800 字，长度与新闻价值不相关；改为达到门槛即不加不扣
  - 独立来源权重由每家 +2 提升到每家 +4、上限 12，多源报道的硬新闻能排到前列
  - 「多源差异」保持 +1 —— 它按产品需求只作轻微排序信号，不作候选池硬限制
- **繁体标题处理**：`translate.py` 原用 `is_zh()` 判断是否已是中文，繁体中文也被判为真中文而跳过翻译，台湾媒体标题原样进入 `title_zh`。现改为繁体标题做繁简转换（opencc），转换失败才回落原文并标记 `原文(繁体未转换)`
- 回归测试由 277 增至 314（新增 `tests/writing_agent/test_editorial_value.py`，31 例）

### 2026-12-07

- `distribute` 新增 `--json`：成功时标准输出仅一行机器可读 JSON（含输出目录、9 个文件名与完整 metadata），失败时输出 `ok=false` 的结构化错误并返回退出码 2；`--open` 与默认文本输出保持不变
- 同步更新 CLI 参数解析、变现模块、CLI/变现回归测试、开发文档，并重新打包 `dist/newsradar`；完整回归 277 tests OK

---

## 七、矛盾设定记录

> 如果在开发过程中发现矛盾的设定，需要询问用户。

| 日期 | 矛盾描述 | 解决方案 | 状态 |
|------|----------|----------|------|
| 2026-12-03 | 漫画生成：自动生成 vs 用户同意 | 用户选择"抓不到就跳过，不自动生成" | ✅ 已解决 |
| 2026-12-03 | 话题挑选：国际热点 vs 中国相关 | 用户选择"必须对中国普通人有影响" | ✅ 已解决 |
| 2026-12-04 | 幽默技巧：谐音梗 vs 不要谐音梗 | 用户选择"不要谐音梗" | ✅ 已解决 |

---

## 八、下次 Review 计划

**日期**：2026-12-14

**Review 内容**：
1. 各模块是否正常运行
2. 评论质量是否达标
3. 新增来源是否需要调整
4. 矛盾设定是否有新增
5. 文档是否需要更新

---

## 九、变更计数规则

**每 10 次开发变更后必须统一更新文档**：

| 变更类型 | 计数方式 | 更新内容 |
|----------|----------|----------|
| 新增功能 | +1 | DEVELOPMENT.md 功能模块 + 对应模块文档 |
| 修改配置 | +1 | DEVELOPMENT.md 配置参数 + 对应模块文档 |
| 修复 bug | +1 | DEVELOPMENT.md 开发日志 + 对应模块文档 |
| 调整风格 | +1 | DEVELOPMENT.md Skill 清单 + 对应模块文档 |
| 新增来源 | +1 | DEVELOPMENT.md 数据文件 + 01-data-collection.md |

**当前变更计数**：5/10（最近：2026-12-07 distribute 新增 --json）

**更新流程**：
1. 开发过程中记录每次变更（在开发日志里添加条目）
2. 每 10 次变更后，统一更新所有相关文档
3. 更新后重置计数器
4. 如果变更涉及矛盾设定，先询问用户再更新
