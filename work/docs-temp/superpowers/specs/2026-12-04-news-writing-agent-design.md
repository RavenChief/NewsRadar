# NewsRadar 写作 Agent 设计规格

- 原始日期：2026-12-04
- 契约更新：2026-12-05
- 状态：原始书面规格及 2026-12-05 分阶段重构契约均已获用户批准
- 使用框架：Superpowers brainstorming → writing-plans → 后续实施
- 项目目录：本文只记录设计与当前契约，不要求创建 commit

## 1. 背景与问题

当前 `gen_script_deep.py` 把话题选择、事实提取、评论角度、幽默模板和成稿要求集中在一次 DeepSeek 调用中。v15–v18 的迭代暴露出以下问题：

- 旧稿和模板持续继承，出现固定开头、机械 callback 和重复类比。
- “回到那个画面”“X 是实的，Y 是实的”等排比和刻意金句形成明显 AI 腔。
- 网页导航、照片说明和其他新闻被误当成评论素材。
- 材料不足时仍凑篇幅，产生无依据的场景、因果和影响。
- 不同新闻之间的人设、立场和评论重点容易漂移。

结论：不再开发一个更长的超级提示词，而是采用分阶段、可审校、可复查的写作 Agent。2026-12-05 的契约进一步把候选、历史研究、最终单题选择、真图确认、写作审校和发布拆成显式步骤，避免一次命令静默完成过多决策。

## 2. 目标与非目标

### 2.1 目标

1. 从全量当日新闻簇中提出较有编辑价值的候选，而不是只从差异簇或平台热榜接题。
2. 由用户先从候选中选出恰好五题，再查看这五题的历史检索结果，最终只选一题写作。
3. 选题同时考虑中国相关性、读者兴趣、正文充分性和真实图片；编辑兴趣评分不冒充平台点击热度。
4. 历史检索不主动按时间过滤，展示检索、抓取、分类和合格性；只有实际正文通过质量门槛的历史材料才能进入 StoryBrief。
5. 以自媒体评论为主要风格样本，以专业报道规范约束事实。
6. 使用固定作者语气、固定读者立场和固定事实边界。
7. 评论覆盖当前状态、相关方公开诉求、对中国普通读者的影响、后续方向及有条件的最好／最坏情景。
8. 幽默从事实反差中产生，目标为每篇 1–3 处自然表达，不靠固定模板凑数。
9. 同时支持 Trae 对话和本地命令行，二者共用同一套规则。
10. 每次运行只形成最终入选的一篇评论；审校、修订和复检均可追踪，用户明确确认后才能写入日报。

### 2.2 非目标

- 不复制、复刻或长段引用任何作者的文章。
- 不模拟真实作者身份，不虚构作者经历或采访。
- 不自动生成漫画或虚构新闻图片。
- 不承诺候选一定凑满请求数量，也不承诺每篇新闻都能写成合格评论；不足如实记录 shortfall，失败不得由系统自动换题掩盖。
- 不把历史检索结果的数量或摘要当作可用证据，不宣称未限制时间的查询已经穷尽互联网。
- 不使用自动检查代替用户实际看图、可读性判断和最终发布批准。
- 不在本项目中引入多 Agent 并行编辑部；采用一个主编 Agent 分阶段调度。
- 不用 `propose`、`research`、`run`、`recheck` 或 `revise` 自动覆盖既有日报。

## 3. 已确认的产品决策

| 决策项 | 结论 |
|---|---|
| 使用形态 | Trae 主 Skill + 本地 Python 命令行 |
| 候选来源 | 全量 `clusters-hybrid.json`，用 `daily-digest-zh.json` 回灌正文与摘要；diff 只提供加分信号 |
| 固定候选数 | 20；`propose --count` 省略时默认为 20，提供时也只能为 20，实际不足时记录 shortfall |
| 候选排序 | 编辑兴趣评分与现有 picker 辅助，不是平台热榜 |
| 历史研究 | 用户选恰好五题后执行；不主动时间过滤，分类并展示全部检索结果 |
| 最终写作 | 用户从五题短名单中选择唯一一题，只写这一篇 |
| 主要风格样本 | 中文自媒体评论 |
| 专业报道用途 | 事实、归属、评论边界和纠错规范 |
| 作者人设 | 固定语气，不虚构姓名和经历 |
| 真图 | 程序下载/格式校验与人工实际看图双门槛，任一不通过不得写作或发布 |
| 审校 | 原始问题、逐项裁决和最终结果分别留痕；真实阻断问题不得放宽 |
| 返工与修订 | 事实/风格阶段最多一次自动去味返工；之后由用户显式 `revise` 或 `recheck`，不由主编代写 |
| 改选 | 仅在状态允许且用户明确改选时进行，旧 attempt 归档，不静默覆盖 |
| 发布方式 | `state.stage=ready`、全部发布校验通过且用户明确批准后发布 |

## 4. 固定工作流程

```text
propose：全量候选与正文回灌，固定请求 20 题
  ↓ 用户选择恰好 5 题
research：检索并展示历史，形成五题短名单与历史快照
  ↓ 用户按短名单顺序选择 1 题
run：锁定唯一选择 → 真图下载与人工看图 → 只为该题建立 brief 并写稿
  ↓
事实/风格审校 → 主编审校 → ready / needs_human / rejected
  ↓ 需要时由用户显式 revise；recheck 只复检，不改正文
用户明确批准 → publish 校验与日报构建 → published
```

### 4.1 候选提出

- 每次 `propose` 创建独立的 `writing-output/<date>/runs/<run_id>/`，并快照实际使用的 `clusters-hybrid.json`、`daily-digest-zh.json` 以及存在时的 `clusters-hybrid-diff.json`。
- 以全量聚类为候选池，按 URL 从中文 digest 回灌 `body`、正文状态、摘要、中文标题和时间等字段，再执行正文质量检查。
- 编辑兴趣评分综合中国普通读者相关性、人物/冲突/数字信号、独立来源数、正文充分性；多源 diff 只贡献信号分。评分不是平台热榜、点击预测或事实质量证明。
- `candidates.json` 和 `candidates.md` 保存实际候选、排除原因、picker 状态及 shortfall。候选不足不得编造；后续短名单和最终选择均来自这份快照，不自动替用户换题。显式 `topic_id` 必须是非空字符串和安全的单一路径段，禁止绝对路径、`.`/`..` 与路径分隔符。

### 4.2 历史研究

- `research --select` 必须给出恰好五个不重复且有效的候选序号；已研究的运行不能静默替换短名单。
- 检索不主动限制历史时间范围。每条结果标记为 `prior_report`（早于当前簇的可解析报道）、`context`（其他背景材料）或 `current_cluster`（当前新闻簇自身）。
- `history.json`/`history.md` 展示查询状态、结果、分类、抓取状态、正文合格性和无证据原因；`history-cache.json` 只缓存按 URL 抓取的正文与状态。
- 只有实际抓取正文达到质量门槛且 `eligible=true` 的 `prior_report`/`context` 可进入最终候选的 brief。`current_cluster`、仅有标题摘要、抓取失败或正文不合格的材料不得冒充历史证据。
- 未限制时间不等于覆盖完整；必须保留“仅覆盖本次查询和可访问页面”的限制说明。

### 4.3 单题写作与真图

- `run --select` 的序号是五题短名单中的 1–5，不是二十题候选的原始序号。程序据此锁定唯一 `topic_id`，只处理这一题。
- 先完成真图下载和格式校验，再由人实际查看图片并填写决定；非交互运行缺少决定时保存 `image-review.json`、进入 `image_pending` 并返回码 2。
- 图片直接相关且获人工批准后才进入选题、StoryBrief、评论设计、初稿和去味。任何阶段都不读取 v15–v19 旧稿作为写作输入。
- 每个模型阶段使用独立上下文。主编 Agent 只调度和执行门槛，不在调度阶段自由创作。

### 4.4 审校、修订与复检

- 审校完整保存 `raw_audit`、`factual_verdict`、`factual`、`raw_review`、`review_verdict`、`review` 和 `style_issues`，不能只保留一个最终布尔值。
- 问题 ID 由 Python 按审校类别分配。verdict 只逐项输出 `keep`/`drop` 决定和理由，每项恰好一次；不得新增问题、改写正文或改行输出 `pass/issues`。
- `pass=false` 且 `issues=[]` 是矛盾结构，必须拒绝。真实证据、跑题、立场或语义阻断问题不得为了通过而删除；审校未通过进入 `needs_human`，明确淘汰进入 `rejected`。
- 审校绑定正文、标题、brief、作者章程、静态规则实现 `audit.py` 及五个新闻 Skill 的 SHA-256。`recheck` 在这些哈希相同且保存结果完整时零模型调用；任一变化才重审。无论是否重审，`recheck` 都不得修改正文。
- `revise` 只接受本次唯一评论的 `--index 1`，根据用户 note 修订并重新审校；修订或复检都会撤销已有用户批准状态。

## 5. 固定作者章程

固定章程保存在 `writing_agent/charter/author-charter.md`，所有新闻共用。任何模型阶段都不得临时修改；只有用户明确批准后才能变更版本。

### 5.1 固定语气

- 站在中国普通读者一边的松弛新闻编辑。
- 直接、爱算账、敢质疑、偶尔自嘲。
- 不居高临下，不指导读者如何思考，不替读者宣布结论。
- 不使用虚构姓名、职业经历、采访经历或人际关系。

### 5.2 固定立场

- 关注中国普通读者、国内产业与公众的实际利益和观察价值。
- 不煽动，不贬低国家、民族、职业或弱势群体。
- 相关方立场只能来自公开表述或可核事实，不根据媒体标题推断阵营动机。
- 事实、指控、评论和预测分别标记，不把观点包装成事实。

### 5.3 固定评论责任

每篇必须在语义上覆盖：

1. 发生了什么，当前状态是什么。
2. 哪些事实已确认，哪些仍是指控或未知。
3. 关键相关方是谁，其公开诉求是什么。
4. 对中国普通读者有什么影响；材料不足时明确说无法判断具体程度。
5. 后续可观察的方向和信号。
6. 最好与最坏情景，以及各自触发条件。

这些是内容完整性要求，不是固定段落顺序或标题模板。作者可以调整叙述顺序，但不能漏项或改变立场。

## 6. 统一 StoryBrief

最终入选的新闻先转换为同一份结构化简报。作者只能依据简报和章程写作。

```json
{
  "topic_id": "稳定的新闻簇标识",
  "title": "评论主题",
  "selection_reason": "选题理由",
  "reader_interest": "读者为什么会关心",
  "china_relevance": "与中国普通读者的关系",
  "source_catalog": [
    {"id": "S1", "source": "媒体名称", "title": "原始标题", "url": "原始报道 URL"},
    {"id": "H1", "source": "历史媒体", "title": "历史标题", "url": "历史 URL", "published": "发布时间", "category": "prior_report", "body_sha256": "历史正文哈希"}
  ],
  "history": [
    {"id": "H1", "category": "prior_report", "eligible": true, "body": "实际抓取的合格历史正文", "body_sha256": "历史正文哈希"}
  ],
  "image": {
    "url": "真实图片地址",
    "source_url": "图片所在报道",
    "verified": true,
    "visual_verified": true,
    "description": "人工看图后填写的图片实际内容"
  },
  "facts": [
    {"text": "事实表述", "source_ids": ["S1", "H1"], "status": "reported"}
  ],
  "allegations": [
    {"text": "指控或未经证实内容", "attribution": "主张者或首发媒体", "source_ids": ["S1"]}
  ],
  "current_state": "当前状态",
  "actors": [
    {"name": "相关方", "public_position": "公开诉求或立场", "source_ids": ["S1"]}
  ],
  "reader_impact": "可支持的读者影响",
  "unknowns": ["材料没有回答的问题"],
  "observation_signals": ["后续观察信号"],
  "scenarios": {
    "best": {"outcome": "最好情景", "triggers": ["触发条件"]},
    "worst": {"outcome": "最坏情景", "triggers": ["触发条件"]}
  },
  "humor_candidates": ["来自事实反差的候选点"],
  "core_conflict": "评论设计形成的核心矛盾"
}
```

规则：

- 当前新闻簇按 `candidate.titles` 顺序建立 S1、S2…；合格历史材料按程序筛选后的顺序建立 H1、H2…。所有编号由程序合入 `source_catalog`，模型只引用编号，不自行增删或重排目录。
- H 类来源必须能追溯到 `history.json` 中实际正文合格的 `prior_report`/`context` 条目；brief 保留其 `body`、`body_sha256` 和 `category`，来源目录保留对应 URL、发布时间、分类和正文哈希。
- 人名、数字、引语、指控和关键因果必须带来源编号；所有编号必须存在于 `source_catalog`。
- `facts.status` 只使用 `reported`（单篇媒体报道）、`official`（官方或一手材料）和 `corroborated`（至少两个相互独立的来源）。模型不得把单篇报道自动提升为 `official` 或 `corroborated`。
- 无证据字段留空或列入 `unknowns`，不得由模型补齐。
- 最好／最坏情景不是概率预测，不得写成必然结果。
- 真图必须实际可下载、文件类型确为图片且与主题直接相关；需人工检查图片实际内容，不能只凭 URL、文件名或 alt 文本判定。导航、头像、装饰图、生成图或不相关图片不通过。

## 7. Skill 组合与职责

### 7.1 新闻 Skill

#### `news-writing-agent`

主编入口。负责 `propose`、`research`、`run`、`recheck`、`revise`、`publish` 调度、阶段顺序、状态与快照、独立上下文、结果保存和人工发布门槛，不直接生成文章。

#### `news-topic-scout`

对最终单题判断兴趣、中国相关性、材料充分性和真图是否满足选题要求，输出通过／淘汰决定及理由，不写正文。默认二十题的候选提出仍由全量数据、编辑评分和现有 picker 完成。

#### `news-evidence`

三种模式：

- `brief`：从当前报道和合格历史正文生成 `StoryBrief` 的证据字段。
- `audit`：将成稿中的人名、数字、引语、指控、因果和预测回查来源。
- `verdict`：按 Python 分配的问题 ID 逐项裁决候选事实问题，不新增问题或改写正文。

#### `news-commentary-craft`

负责评论角度、叙事推进、相关方、读者影响和情景表达，以及用户显式要求的 revise。参考自媒体样本的机制，但始终使用固定章程，不模仿样本作者身份。

#### `news-humanize`

只做句子级编辑：删除机械回收、排比对仗、总结腔、指导腔、重复解释和生硬比喻。不得新增事实、预测、数字或新论点。编辑后必须重新经过事实审校。

### 7.2 黄西 Skill 使用边界

`huangxi-comedy` 和 `huangxi-logic` 的新闻评论模式只提供逻辑反差、无辜疑问、字面理解和适度自嘲等机制：

- 不强制模板数量，不强制 callback，不输出舞台停顿标记。
- 不改变作者章程中的人设与立场。
- 候选人设、真实经历或具体数字不得由幽默阶段补充。
- 涉及灾难、受害者或弱势群体时不强行幽默。

幽默流程为：事实反差候选 → 初稿试用 → 去味删除生硬表达 → 审校保留自然笑点。目标 1–3 处是质量方向，不是保留烂笑点的理由。

## 8. 参考样本与使用边界

### 8.1 首批自媒体样本

| 作者与样本 | 可观察机制 | 使用限制 |
|---|---|---|
| [半佛仙人：一个后悔鸡娃的中年人，想要二胎了](https://www.huxiu.com/article/538323.html) | 病房对话进入事件，由个案推进到家庭利益 | 只学习结构，不复制比喻 |
| [半佛仙人：大疆这回可真冤枉](https://finance.sina.cn/2025-08-07/detail-infkcwez4520834.d.html) | 产品参数与日常服务价格对照 | 样本中的谐音梗不纳入规则 |
| [九边：疫情下的北京失业中年](https://m.cyzone.cn/article/675889.html) | 人物经历、时间线和工资房贷数字推进 | 样本事实未另行核验 |
| [兽楼处：送你一个小红人](https://news.qq.com/rain/a/20210426A04OIQ00) | 人物与行业双线，融资和营收固定时间节点 | 不模仿作者身份 |
| [兽楼处：我当时太矫情了](https://news.qq.com/rain/a/20241231A08JJJ00) | 具体见闻进入工时、收入和读者反馈 | 不复制个人经历 |

听风的蚕目前只找到转录可靠性不足的页面，暂不进入正式样本库。样本只用于写法研究，不表示认可其全部事实或立场。

### 8.2 样本注释卡

每篇样本只保存：作者、标题、URL、访问日期、可观察的开场／证据／转折／幽默／收束机制，以及不可迁移写法。不保存全文，不保存长段原文。

### 8.3 专业事实规范

事实审校参考：

- [Reuters Journalistic Standards](https://www.reutersagency.com/en/about/standards-values/)
- [AP News Values and Principles](https://www.ap.org/about/news-values-and-principles/introduction)
- [AP Anonymous Sources](https://www.ap.org/about/news-values-and-principles/telling-the-story/anonymous-sources)
- [Guardian Editorial Code](https://uploads.guim.co.uk/2026/03/03/Editorial%5FCode%5Fof%5FPractice%5FGuidelines%5FMarch2026.pdf)

提炼规则：事实与观点分开；指控保留主张者和首发来源；匿名来源不能用来承载观点与推测；材料不足时明确未知；纠错必须清楚、完整、透明。

## 9. Trae 与命令行接口

### 9.1 Trae

安装主 Skill `news-writing-agent`。支持自然语言操作：

- “提出今天的默认候选清单，先不要写稿。”
- “研究候选第 1、3、5、7、9 题，展示历史检索。”
- “短名单里我选第 2 题，看图后再写这一篇。”
- “把这篇再压缩，但不要改变事实和立场；然后复检。”
- “我明确确认发布这次运行的稿件。”

Trae 和 CLI 必须调用同一套章程、Skill 和流水线，不维护另一份独立提示词。自然语言中的改选、看图决定和发布批准都必须转化为显式输入，不能由 Agent 猜测。

### 9.2 命令行

```bash
python3 news_writing_agent.py propose --date 2026-12-05 --count 20
python3 news_writing_agent.py research --draft writing-output/2026-12-05/runs/<run_id> --select 1,2,3,4,5
python3 news_writing_agent.py run --draft writing-output/2026-12-05/runs/<run_id> --select 1
python3 news_writing_agent.py run --draft writing-output/2026-12-05/runs/<run_id> --select 1 --image-decisions <决定JSON路径>
python3 news_writing_agent.py recheck --draft writing-output/2026-12-05/runs/<run_id>
python3 news_writing_agent.py revise --draft writing-output/2026-12-05/runs/<run_id> --index 1 --note "再压缩"
python3 news_writing_agent.py publish --draft writing-output/2026-12-05/runs/<run_id> --approved-by-user
```

- `propose --count` 省略时默认为 20，提供时也只能为 20；`research --select` 恰好五项；`run --select` 只接受短名单 1–5 中的一项。
- `run` 处理真图、证据、写作与审校。缺少图片内容决定时返回码 2 并保存 `image-review.json`，看图后使用相同运行目录和选择续跑。
- `recheck` 不改正文；`revise` 只修订序号 1 的唯一评论并重新审校。
- `publish` 仅在用户明确确认后生成 `script-draft.json` 并调用现有日报构建；其余命令均不发布。

### 9.3 运行目录与状态

```text
writing-output/<date>/runs/<run_id>/
├── state.json
├── inputs/
│   ├── clusters-hybrid.json
│   ├── daily-digest-zh.json
│   └── clusters-hybrid-diff.json    # 存在时快照
├── candidates.json
├── candidates.md
├── history.json
├── history.md
├── history-cache.json
├── image-review.json
├── images/
├── draft.md
├── draft.json
├── audit.json
├── rejected.json
└── attempts/                        # 明确改选时归档旧 attempt
```

文件随阶段生成，不要求 initialized 时已经全部存在。主状态路径为：

```text
initialized → proposed → researched → selected / image_pending → auditing
→ ready / needs_human / rejected
ready → published
```

`selected` 表示唯一选择已锁定，`image_pending` 表示等待人工看图，`needs_human` 表示完整草稿仍有阻断问题或需要人工处理，`rejected` 表示当前选择被明确淘汰。只有在状态允许且用户明确改选另一短名单项时，才把旧 `draft.*`、`audit.json` 等归档到 `attempts/<topic_id>-<suffix>/`；不得在处理中或 ready 状态静默换题。

`draft.md` 供用户阅读，`draft.json` 与日报数据兼容，`audit.json` 保存 brief、全部审校层、哈希与批次状态，`rejected.json` 保存真实淘汰原因。`state.input_sha256` 绑定各输入 JSON 的规范化内容，`candidates_sha256` 和 `history_sha256` 分别绑定候选与历史快照；后续运行和发布重新计算并核对，不能只信任文件路径。

长度沿用 NewsRadar 800–1200 字作为软目标；材料不足或去味后更短时，不为字数补写。字数不是覆盖事实、跑题或风格验收的替代品。

## 10. 发布安全与异常处理

- 正文不足、真图不符、来源冲突无法解释或选题明确拒绝：记录具体原因并拒绝当前选择，不自动替选。
- API 或审校中途失败：保存已完成结果和状态，允许按命令续跑，不发布半成品。`selected` 且 `final_selection=null` 可恢复唯一选择；`needs_human` 但尚无 `draft.json` 的临时异常允许同题重试。已有完整草稿的同题失败仍只走 `recheck`/`revise`，不得靠重复 `run` 偶然通过。
- 去味和修订后重新核查事实，禁止编辑阶段增加信息；模型文本响应必须为非空字符串，未通过的真实问题保持阻断并保存 `needs_human`。
- 未提供 `--approved-by-user` 时，`publish` 必须在读取运行状态、草稿或调用构建前拒绝。
- 发布额外校验：`state.stage=ready`；草稿恰好一篇且正文非空；`word_count=len(script)`，`sources` 与最终候选快照完全一致；唯一最终选择属于五题短名单；输入、候选和 history 的内容哈希及其与短名单、topic ID 的对应关系有效；审校完整通过；正文、标题、brief、章程、`audit.py` 静态规则和五个新闻 Skill 的当前哈希全部一致；真图双门槛通过、`brief.image` 与草稿图片一致，并重新读取本地图片字节核对 `image.sha256`。
- 发布时 `NEWS_DATE` 来自 `state.date`，不能从包含时间戳和随机后缀的 `run_id` 推导。
- 构建失败时恢复 `script-draft.json`、本次同名发布图片、本次日报 HTML、`audit.json` 和 `state.json`；原本不存在的 HTML 会被删除。该机制覆盖捕获到的异常与 `KeyboardInterrupt`，不是断电或跨所有文件的完整事务。
- 2026-12-04 旧扁平目录或其他没有新 `state.json` 的草稿不属于本契约，不得通过补字段绕过校验发布。
- 新流程正常只向本次日报提供一张深度评论卡片。`build_daily.py` 仍兼容最多五条旧数据，但不要求凑五张；未经明确发布，不自动覆盖旧日报。
- 章程只能由用户明确批准变更；模型不得根据单篇新闻自动修改。

## 11. 测试与验收

### 11.1 固定回归题库

1. 多来源商业新闻：事实合并和媒体角度。
2. 标题超过正文证据：不得直接接受“最大受害者”等结论。
3. 私生活或间谍指控：保留归属，不写成定论。
4. 只有导航栏的网页：拒写。
5. 混入其他新闻的页面：不得跑题。
6. 同一讲话的不同媒体标题：立场不得随标题改变。
7. 无真实图片候选：淘汰。
8. 灾难或受害者新闻：不得强行幽默。
9. 未参与规则设计的新新闻：检查泛化。
10. 历史结果只有摘要、正文抓取失败或属于当前簇：不得进入 brief。

### 11.2 自动检查

完整回归使用以下命令，不把测试项数量写死为产品契约：

```bash
PYTHONPATH=.:tests/writing_agent python3 -m unittest discover \
  -s tests/writing_agent -p 'test_*.py' -v
```

检查范围包括：

- 全量输入回灌、编辑评分与 diff 仅作信号、候选 shortfall。
- 五题短名单和最终单题选择、状态迁移、明确改选及 attempt 归档。
- 历史分类、正文合格门槛、缓存和 brief 的 S/H 来源追溯。
- 人名、数字、引语、指控和关键因果的来源追溯，以及缺失类问题的 omission 表达。
- 原始审校/verdict/最终审校全留痕、问题 ID、矛盾响应拒绝和哈希绑定。
- 相同代际 recheck 零模型调用，正文/标题/brief/章程/`audit.py`/五 Skill 任一变化后重审，且复检不改正文。
- 真图双门槛、未批准发布前置拒绝、发布快照校验和构建失败回滚。
- Markdown、JSON、图片与审校报告完整性；新流程单篇与旧数据最多五篇的日报兼容。
- 根目录脚本和 `build_daily.py` 的导入副作用检查。
- 章程和 Skill 发生变化后运行完整回归。

### 11.3 人工验收

对相同新闻进行一次性生成旧版与新 Agent 的 A/B 对照，由用户评价：

- 是否愿意继续读。
- 是否有 AI 腔。
- 幽默是否自然。
- 是否说清对中国普通读者的影响。
- 人设和立场是否像同一个人。

通过标准：事实与发布安全全部通过；五个可匹配对照题中至少四个由用户判定优于旧版。五题可以来自五次独立单篇运行，不要求一次运行产出五篇。材料或匹配基线不足时如实报告缺口，不伪造对照。幽默评价“自然／生硬”，不设置无法稳定验收的“必须大笑”。

## 12. 文件边界与单一事实来源

截至 2026-12-05，实际边界如下：

```text
news_writing_agent.py             # CLI 入口
writing_agent/cli.py              # 六个子命令解析与分发
writing_agent/services.py         # 全流程编排、状态续跑、改选归档与落盘
writing_agent/run_state.py        # 运行目录、状态机、选择解析、输入快照与哈希
writing_agent/selection.py        # 全量候选正文回灌、编辑评分、picker 与 shortfall
writing_agent/history.py          # 历史检索、分类、正文质量、缓存与展示
writing_agent/pipeline.py         # 单题写作、审校留痕、修订与哈希复检
writing_agent/models.py           # StoryBrief 校验
writing_agent/store.py            # JSON/文本原子写入
writing_agent/audit.py            # 静态 AI 腔扫描
writing_agent/sources.py          # 候选转换与来源质量门槛
writing_agent/images.py           # 真图下载、格式校验与人工确认
writing_agent/deepseek.py         # DeepSeek 客户端与 Skill 加载
writing_agent/publish.py          # 发布校验、回滚与日报构建调用
writing_agent/charter/            # 固定作者章程
writing_agent/references/         # 样本注释卡，不存全文
writing_agent/skills/             # 所有 Skill 的唯一编辑源
newsradar_core.py                 # 采集/分析脚本共享纯工具与 Ollama 调用
build_daily.py                    # 日报渲染，import 无副作用
tests/writing_agent/              # 固定回归测试
writing-output/                   # 按日期和 run_id 隔离的生成结果
```

`writing_agent/skills/` 是唯一编辑源，通过安装脚本同步到 `~/.trae-cn/skills/` 并校验哈希。项目根目录已有的 Skill 副本不再作为独立编辑源，避免双源漂移。

### 12.1 2026-12-05 契约演进

本次演进以第 4、9、10 节为当前契约，不再沿用 2026-12-04 的扁平输出目录、仅从 diff 批量取题、一次运行多篇和仅三命令接口。当前必须保持的边界是：

- 候选、研究、最终写作、复检、修订和发布通过六个显式命令推进，日期与运行 ID 分离。
- 原子写入统一由 `store.write_text_atomic` 与 `store.write_json_atomic` 提供；每次写作、修订或复检收尾只调用一次服务层 `_save`，由它统一重算 `batch_complete/all_passed` 并保存同代际产物。`_save` 先写阻断发布的 audit，再依次原子替换其余文件；跨文件代际仍由状态和发布校验把关。
- `pipeline.write_one`、`revise_one` 和 `recheck_one` 使用同一套证据与主编门槛；自动去味返工上限、逐项 verdict、全层留痕和哈希复检按第 4.4 节执行。
- `build_daily.py` 保持可导入和无导入副作用；发布只复用其构建能力，不把旧版五篇数据容量误作新流程产量目标。
- 根目录采集/分析脚本的共享纯工具、网络配置和 Ollama 调用边界不因本次写作契约变化而改变。

现有 `gen_script_deep.py` 在 A/B 验收期间保留为基线并提供 picker 接口，不让旧稿进入写作上下文。日报发布继续复用 `build_daily.py`，不重写整个日报系统。

## 13. 完成定义

写作 Agent 只有同时满足以下条件才算可用：

1. Trae 与 CLI 均能运行同一套六命令流程。
2. 候选来自全量输入和正文回灌，五题历史研究及最终单题选择均有快照。
3. 唯一成稿来自统一 `StoryBrief` 和固定章程，历史来源只使用实际正文合格材料。
4. 事实、真图、跑题、立场、哈希复检和人工发布门槛全部生效。
5. 固定回归题库通过完整自动检查，测试数量不被写成固定产品指标。
6. 用户完成可匹配新闻的 A/B 验收并达到通过线，缺口如实记录。
7. 草稿、各层审校、历史与状态可复查，改选有归档，发布失败按约定回滚。
