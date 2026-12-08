# 深度评论模块

> 当前入口：`news_writing_agent.py`
> 旧版基线：`gen_script_deep.py`（保留用于历史追溯和人工 A/B 对照）
> 最后更新：2026-12-05（分阶段单篇写作契约）

---

## 一、当前实现：分阶段写作 Agent

### 1.1 固定流程、输入与运行目录

新入口为项目根目录的 `news_writing_agent.py`，由 `writing_agent/cli.py` 分发 `propose`、`research`、`run`、`recheck`、`revise`、`publish`。默认通过 `AgentServices.default()` 使用 DeepSeek、项目内 SkillLoader，以及 `gen_script_deep.py` 暴露的 `pick_interesting_topics` 话题挑选接口。沿用 picker 不代表旧评论稿会进入写作上下文。

固定流程如下：

```text
propose：从全量 clusters-hybrid.json + daily-digest-zh.json 回灌正文并提候选
  ↓ 用户选择恰好 5 题
research：不主动时间过滤地检索并展示五题历史
  ↓ 用户从五题短名单选择 1 题
run：真图人工确认 → 只写这一篇 → 审校
  ↓ 按需 revise / recheck
用户明确批准 → publish
```

`propose --count` 省略时默认为 20，提供时也只能为 20；其他数量明确拒绝。编辑兴趣评分综合中国普通读者相关性、人物/冲突/数字信号、独立来源数和正文充分性；它不是平台热榜或点击热度。`clusters-hybrid-diff.json` 存在时只提供多源差异信号，不再限制候选池。候选不足时 `candidates.json/md` 和 state 如实记录 `shortfall`，不编造候选，也不在后续自动替用户换题。

每次运行写入独立目录，文件随阶段生成：

```text
writing-output/YYYY-MM-DD/runs/<run_id>/
```

| 文件或目录 | 内容 |
|------|------|
| `state.json` | schema 版本、运行日期、run_id、阶段、请求/实际候选数、短名单、唯一最终选择，以及输入、候选和历史 JSON 的内容哈希 |
| `inputs/` | 实际使用的 `clusters-hybrid.json`、`daily-digest-zh.json`，以及存在时的 `clusters-hybrid-diff.json` 快照 |
| `candidates.json` / `candidates.md` | 全量候选池产生的实际候选、编辑评分、排除原因、picker 状态和 shortfall |
| `history.json` / `history.md` | 五题的查询状态、检索结果、分类、正文合格性、失败原因和覆盖限制 |
| `history-cache.json` | 按 URL 缓存的历史正文、抓取状态和详情 |
| `image-review.json` | 最终单题真图的下载校验与人工视觉确认状态 |
| `images/` | 通过字节下载和格式校验的候选真图 |
| `draft.json` / `draft.md` | 最终入选的一篇评论；JSON 含主题、正文、来源和已审真图 |
| `audit.json` | StoryBrief、事实与主编各层审校、风格问题、哈希和批次状态 |
| `rejected.json` | 当前选择被淘汰的真实原因 |
| `attempts/` | 状态允许且用户明确改选时归档的旧 attempt |

主状态路径为 `initialized → proposed → researched → selected/image_pending → auditing → ready/needs_human/rejected`，只有 `ready` 能迁移到 `published`。`selected` 表示唯一选择已锁定，`image_pending` 表示等待看图，`needs_human` 表示仍有阻断问题或需要人工处理，`rejected` 表示当前选择被明确淘汰。

恢复语义保持显式：`selected` 且 `final_selection=null` 时可补锁同一选择；`needs_human` 但尚无 `draft.json` 的临时模型/写入异常允许同题重试。已有完整草稿的同题 `needs_human/rejected` 不会被重复 `run` 洗成通过，只能 `recheck`、`revise`，或由用户在允许状态下明确改选。

### 1.2 历史研究与 StoryBrief

`research --select` 必须选择恰好五个不重复且有效的候选序号。历史检索不主动限制时间范围，但仍受本次查询和可访问页面限制，不宣称穷尽互联网。结果分为：

- `prior_report`：发布时间可解析且早于当前簇最早可解析时间的报道。
- `context`：不属于当前簇、也未被判为 prior report 的背景材料。
- `current_cluster`：URL 属于当前新闻簇的结果；不作为历史证据抓取或引用。

程序实际抓取非当前簇结果的正文，并记录 `body`、摘录、`body_sha256`、抓取状态与质量检查。只有 `eligible=true` 且分类为 `prior_report` 或 `context` 的条目可进入最终候选的历史输入；只有标题摘要、抓取失败、正文不足或其他质量不合格的材料不能进入 brief。重复执行已完成的研究只能查看原短名单结果，不能静默替换五题。

最终入选新闻先形成统一 `StoryBrief`，正文只能依据该简报和固定章程写作：

- 选题字段：`topic_id`、`title`、`selection_reason`、`reader_interest`、`china_relevance`。
- 当前报道来源：按 `candidate.titles` 顺序建立 S1、S2…，写入 `source_catalog`。
- 历史来源：程序将合格历史依次编号为 H1、H2…；`brief.history` 保留实际 `body`、`body_sha256`、`category` 等字段，`source_catalog` 追加对应 URL、标题、媒体、发布时间、分类和正文哈希。
- 证据字段：`facts`、`allegations`、`current_state`、`actors`、`unknowns`。事实状态为 `reported`、`official` 或 `corroborated`；`corroborated` 至少需要两个独立媒体来源，指控必须保留归属。
- 评论设计：`reader_impact`、`observation_signals`、`scenarios`、`humor_candidates`、`core_conflict`。最好和最坏情景都要有结果与触发条件。
- 真图：`image` 必须同时通过程序校验和人工实际内容确认，且与最终草稿图片一致。

S/H 编号由程序合入来源目录，模型只引用已有编号，不自行输出、增删或重排 `source_catalog`。正文用读者语言保留归属，不打印 S1/H1 或事实状态标签。

### 1.3 固定作者章程与写作顺序

固定章程位于 `writing_agent/charter/author-charter.md`，当前为 v1：

- 语气：站在中国普通读者一边的松弛新闻编辑，直接、爱算账、敢质疑、偶尔自嘲；不居高临下，不替读者宣布结论。
- 身份：不虚构姓名、职业经历、采访经历或人际关系。
- 立场：关注中国普通读者、国内产业与公众实际利益；不煽动、不贬低群体；事实、指控、评论和预测分别标记。
- 每篇语义覆盖：事件与当前状态、已确认事实与未知、相关方及公开诉求、读者影响、观察信号、最好/最坏情景及触发条件。

模型调用不得修改章程。只有用户明确批准才提升章程版本；审校记录保存章程、静态规则实现 `audit.py` 和五个新闻 Skill 的 SHA-256，发布要求与当前文件一致。

真图通过后的处理顺序为：`news-topic-scout` 选题、`news-evidence brief`、来源目录合入、`news-commentary-craft design`、初稿、`news-humanize`、事实与风格审校、主编审校。每阶段使用独立上下文，主编不在调度阶段代写。

模型文本响应必须为非空字符串；空响应直接拒绝。显式 `topic_id` 只能是安全的单一路径段，禁止非字符串、空值、绝对路径、`.`/`..` 和路径分隔符。事实或风格不合格时最多自动去味返工一轮；仍不合格则保存 `needs_human`，不是降低门槛。主编 review 发现实质问题时也不由主编直接补写。需要内容变化时由用户显式执行 `revise`。

### 1.4 审校留痕、裁决与复检

`audit.json` 对唯一稿件保留以下完整层次：

- `raw_audit`：事实审校原始响应；`factual_verdict`：逐项事实裁决；`factual`：裁决后仍保留的阻断问题与通过状态。
- `raw_review`：主编审校原始响应；`review_verdict`：逐项主编裁决；`review`：裁决后的最终结果。
- `style_issues`：当前正文的静态风格扫描。
- `brief`、正文/标题/brief 哈希、章程哈希、`audit_rules_sha256`（`audit.py` 当前文件字节）和五个新闻 Skill 哈希。

问题 ID 由 Python 分配，事实为 F 前缀、主编为 R 前缀。verdict 输入包含原问题，输出只能是 `{"decisions":[{"id":"...","decision":"keep|drop","reason":"..."}]}` 结构：每个 ID 恰好裁决一次，不新增问题、不改写正文、不直接输出 `pass/issues`。`pass=false` 却没有 issues 属于矛盾结构，程序拒绝；真实问题不能为了通过而放宽。

事实问题可以用当前正文中的 `sentence` 或 `quote` 精确定位；缺失必要信息而没有可定位原文时使用 `category/type=omission` 并在 reason 说明缺口。`notes` 只记录非阻断观察，不参与通过判定。

`recheck` 重新计算正文、标题、brief、章程、`audit.py` 静态规则和五 Skill 的当前哈希。保存结果完整且全部哈希相同，代表同一代际，直接复用审校结果并做到零模型调用；任一变化才重新执行事实与主编审校。无论哪条路径，`recheck` 都不得修改正文，并会撤销既有用户批准状态。

### 1.5 真图下载与人工内容确认

真图是两道独立门槛：

1. 程序从最终候选首篇报道提取 `og:image`，实际下载字节，并验证 JPEG、PNG、GIF 或 WEBP 文件头及 10MB 上限；通过后 `verified=true`。
2. 人工必须实际查看图片，并结合对应候选新闻判断是否直接相关。灾难现场、站点导航、头像、装饰图或与主题无关的图片应拒绝。批准后填写真实内容描述，`visual_verified=true`。

只看 URL、alt 文本或文件名不算视觉确认。非交互运行若没有提供决定，会留下 `image-review.json`、进入 `image_pending` 并返回退出码 2；此时没有完成写作，不应猜测图片内容。

如果站点拒绝程序访问（如 403、405）或页面没有 `og:image`，不得用无关图片、装饰图或伪造记录替代。应把候选原文链接交给用户，由用户自行打开并截图保存，然后以 `run --image-file <用户截图路径>` 导入。用户截图仍要走同一套字节格式校验、`sha256` 绑定和人工视觉确认，记录中 `origin=user_provided`；通过前不得进入写作。

如果用户明确坚持使用图库素材或 AI 渲染图，只能作为“示意图”使用，不能当作新闻真图：记录 `origin=user_provided_stock`、`illustration=true` 和明确的 `label`（如“图库 3D 渲染示意图（非新闻现场照片）”），页面展示必须使用该标签，不得显示“人工已审真图”，也不得用该图支撑任何事实判断。

图片决定文件是一个以最终 `topic_id` 为键的 JSON 对象，例如：

```json
{
  "候选主题ID": {
    "approved": true,
    "description": "人工看图后填写的实际内容及相关性说明"
  }
}
```

`approved` 必须是 JSON 布尔值。通过时 description 不能为空；拒绝时设 `approved=false`，description 可为空。批准但描述为空是可纠正的输入错误，补充真实描述后可续跑，不会伪装成审校通过。已记录 `sha256` 的本地图片若字节变化或格式失效必须拒绝，不能在人工审核后重绑定另一张图片。未视觉确认或未获批准的候选不得进入写作。

### 1.6 六个命令

```bash
# 1. 建立新运行并生成候选；--count 省略或为 20 均可，其他数量拒绝
python3 news_writing_agent.py propose --date 2026-12-05 --count 20

# 2. 从候选快照选择恰好五题做历史研究
python3 news_writing_agent.py research \
  --draft writing-output/2026-12-05/runs/<run_id> \
  --select 1,2,3,4,5

# 3. 按五题顺序选择唯一一题；未提供图片决定时可能返回码 2
python3 news_writing_agent.py run \
  --draft writing-output/2026-12-05/runs/<run_id> \
  --select 1

# 看图后使用相同目录和选择续跑
python3 news_writing_agent.py run \
  --draft writing-output/2026-12-05/runs/<run_id> \
  --select 1 \
  --image-decisions <决定JSON路径>

# 4. 相同代际零模型复检；变化才重审，不修改正文
python3 news_writing_agent.py recheck \
  --draft writing-output/2026-12-05/runs/<run_id>

# 5. 本次运行只有一篇，唯一合法序号是 1；修订后重新审校
python3 news_writing_agent.py revise \
  --draft writing-output/2026-12-05/runs/<run_id> \
  --index 1 \
  --note "压缩重复表达，保留事实归属"

# 6. 用户明确批准后发布
python3 news_writing_agent.py publish \
  --draft writing-output/2026-12-05/runs/<run_id> \
  --approved-by-user
```

`propose`、`research`、`run`、`recheck` 和 `revise` 均不发布。`run --select` 的 1–5 是短名单位置，不是原候选位置；`revise --index` 只能是 1。已有完整草稿的 `needs_human` 或 `rejected` 同题重复 run 不会把失败变成通过，应按要求 recheck、revise，或由用户明确改选另一短名单项；唯一例外是 `needs_human` 下尚无 `draft.json` 的临时异常，可同题重试。

只有在状态允许且用户明确改选时，旧 `draft.json/md`、`audit.json` 等才归档到 `attempts/<topic_id>-<suffix>/`。处理中不得静默换题；ready 稿不能通过直接改 select 覆盖，如需另题应另建运行。

### 1.7 人工发布与回滚边界

不带 `--approved-by-user` 的发布必须在读取 state、草稿或其他运行产物前被拒绝。即使带该参数，也仍需同时满足：

1. `state.stage=ready`，草稿恰好一篇且正文为非空字符串，`word_count=len(script)`，`sources` 与最终候选快照完全一致；审校只有对应 topic ID，`batch_complete=true`、`all_passed=true`，事实/主编/风格均无阻断问题。
2. 固定请求 20 题，五题短名单完整且无重复，唯一最终选择属于该短名单；输入、`candidates.json`、`history.json` 的内容 SHA-256 与 state 一致，候选索引、topic ID 和五题顺序也一致。
3. 最新正文、标题、brief、章程、`audit.py` 静态规则和五个新闻 Skill 的 SHA-256 与当前值全部一致；最后一次 humanize、revise 后没有未审校内容。
4. 真图同时满足 `verified=true`、`visual_verified=true`，有实际内容描述，且 `brief.image` 与草稿 image 完全一致；重新读取 `local_path` 的实际字节并核对 `image.sha256`，审核后替换图片必须拒绝。
5. 用户已明确批准本次发布，命令带有 `--approved-by-user`。

2026-12-04 旧扁平目录或其他没有新状态文件的草稿不具备上述代际和选择信息，不得补字段后绕过校验发布。

发布沿用 `build_daily.py`，通过 `NEWS_DATE=state.date` 指定日期，不从 `run_id` 或运行目录末段推导。它写入 `script-draft.json`、复制已审图片到对应日报目录，然后构建日报。新流程正常只有本次一张深度评论卡片；`build_daily.py` 仍支持最多五条旧数据，不要求凑五张。只有显式 publish 才更新日报，其他命令不自动覆盖旧日报。

发布进程捕获到异常或 `KeyboardInterrupt` 时，发布层恢复发布前的 `script-draft.json` 字节、恢复或删除本次同名 `agent-topic-N` 图片、恢复或删除本次日报 HTML，并恢复 `audit.json` 与 `state.json`。断电等进程无法执行回滚的场景不在承诺范围内；该机制也不表示所有文件处于同一事务。

每次写作、修订或复检收尾只调用一次服务层 `_save`，由它统一重算 `batch_complete/all_passed`，不得手工拼出总状态。草稿保存是逐文件原子替换，而非跨 `audit.json`、`rejected.json`、`draft.md`、`draft.json` 的完整事务。保存开始时会先写阻断发布的审校状态；进程崩溃后应检查各文件代际，不得把不同代际文件当成可发布稿件。`auditing` 且已有草稿时可用服务层收尾恢复，而不是直接调用私有审校函数。

### 1.8 静态与回归验证

完整测试使用以下命令，不把测试项数量写成固定指标：

```bash
PYTHONPATH=.:tests/writing_agent python3 -m unittest discover \
  -s tests/writing_agent -p 'test_*.py' -v

python3 -c 'from pathlib import Path; files=list(Path("writing_agent/skills").glob("*/SKILL.md")); assert len(files)==7; assert all(f.read_text(encoding="utf-8").startswith("---\nname:") for f in files); print("Skill frontmatter PASS")'
```

测试不替代真实图片人工确认、事实安全检查或用户 A/B 阅读验收。重点覆盖候选 shortfall、五题/单题选择、状态迁移、历史正文门槛、审校全留痕、矛盾响应、哈希复检、发布前置拒绝与失败回滚。

### 1.9 内部模块边界

| 模块 | 职责 |
|------|------|
| `cli.py` | 解析 `propose` / `research` / `run` / `recheck` / `revise` / `publish`，延迟创建默认服务 |
| `services.py` | 六命令编排、状态续跑、图片决定、明确改选归档、保存与发布调用 |
| `run_state.py` | 运行目录、状态机、选择解析、输入快照与 JSON SHA-256 |
| `selection.py` | 全量候选正文回灌、编辑兴趣评分、picker、shortfall 与候选展示 |
| `history.py` | 历史检索、分类、正文抓取与质量、缓存、合格历史筛选和展示 |
| `pipeline.py` | 单题选题、证据、设计、初稿、去味、全层审校、修订与复检 |
| `models.py` | `StoryBrief` 字段、来源编号、事实状态、真图与情景校验 |
| `store.py` | `write_text_atomic` / `write_json_atomic` 统一原子写入 |
| `audit.py` | 固定 AI 腔、机械 callback、虚构身份和舞台提示扫描 |
| `sources.py` | 新闻簇转候选、正文质量门槛 |
| `images.py` | `og:image` 下载、文件头校验、人工视觉确认写回 |
| `deepseek.py` | DeepSeek 调用、JSON 解析重试、Skill 加载 |
| `publish.py` | ready/短名单/快照/来源字数/规则与真图字节哈希校验，script/images/daily HTML/audit/state 回滚 |

### 1.10 配置与输入输出

| 项 | 值 |
|----|----|
| API key | `DEEPSEEK_API_KEY`；缺失时明确报错，不回退到硬编码值 |
| 模型 | 默认 `deepseek-chat` |
| `.env` | 项目根可选；`AgentServices.default()` 启动时只补充未设置变量 |
| 候选输入 | 全量 `clusters-hybrid.json`、`daily-digest-zh.json`；diff 可选且只作信号 |
| 规则输入 | `writing_agent/charter/author-charter.md`、`writing_agent/skills/` |
| 运行产物 | `writing-output/YYYY-MM-DD/runs/<run_id>/` 下的 state、inputs、candidates、history/cache、image-review、draft、audit、rejected 与 attempts |
| 发布产物 | 更新 `script-draft.json` 与 `news-daily-YYYY-MM-DD/images/`，再以 `state.date` 调用 `build_daily.py` |

---

## 二、旧版一次性生成器与 v11–v19 历史

`gen_script_deep.py` 曾把话题挑选、事实提取、评论角度、幽默模板和成稿要求集中在一次性生成流程中。它目前仅为新 Agent 提供现有 picker 接口，并保留为人工 A/B 基线。

**`script-v11` 至 `script-v19` 及其提示词、旧稿都不是新 Agent 的输入、事实来源、风格金标准或自动验收答案。** 初稿和修订不得读取这些旧稿；人工对照时也不能预设旧版或新版必然优胜。历史文件继续保留，用于追溯和由用户执行的同新闻对照。

| 版本 | 历史定位 |
|------|----------|
| v1–v3 | 本地 7B，中立客观但表达平淡 |
| v4–v5 | DeepSeek V3，有深度但 AI 味重 |
| v6–v7 | 去除部分 AI 高频词，幽默仍不足 |
| v8 | 高级幽默技巧试验 |
| v9 | 自媒体风格蒸馏试验 |
| v10 | 相声技巧蒸馏试验 |
| v11 | 相声与脱口秀技巧蒸馏；旧文档曾标为当时最佳，现仅作历史版本 |
| v12–v14 | 后续一次性生成试验稿，保留对应 `script-vN` 文件供追溯 |
| v15–v18 | 暴露固定开头、机械 callback、重复类比等旧稿继承问题的历史迭代样本 |
| v19 | 已保留的旧版一次性生成稿；可作为人工匹配基线材料，不进入新 Agent 上下文 |

旧版曾使用的技巧包括三翻四抖、贯口、似褒实贬、巧妙隐喻、逻辑反转、自嘲和日常小事切入，也曾明确禁止谐音梗、AI 高频词、强行搞笑及拿弱势群体开玩笑。这些记录只说明旧版演进，不是新 Agent 的固定提示词或评分金标准；新 Agent 的唯一固定作者约束是上述独立章程和当前项目 Skill。

旧版命令仍可由其自身 CLI 查阅，但任务验收期间不得运行会覆盖 `script-draft.json` 的旧生成器，也不得自动发布。进行 A/B 时优先使用已经存在且能匹配相同新闻的基线稿；无法匹配足量新闻时应如实报告缺口，不伪造对照或评分。

---

## 三、人工 A/B 与发布前检查

按 `writing-output/acceptance/README.txt` 对相同新闻、相同图片条件的版本隐藏身份后评审五题：愿意继续读、AI 腔、幽默自然、读者影响、人设稳定。五题可来自五次独立的单篇运行，不要求一次运行产出五篇。

事实与发布安全是硬门槛；任何事实失真、无来源断言、指控丢失归属、跑题、真图门槛失效或未经明确批准的发布都不能被风格得分抵消。仅在五个安全全部通过且能匹配基线的对照题上计算风格结果，至少 4/5 由用户判新 Agent 优胜才通过。可匹配对照不足五题时，不补齐虚构材料，应把实际对照和剩余用户动作交接清楚。
