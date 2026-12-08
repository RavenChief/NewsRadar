---
name: news-evidence
description: Use when 需要把原始新闻材料整理为可追溯的 StoryBrief，或需要回查成稿中事实、指控与未知项时。
---

# news-evidence

## 职责与模式

只负责证据整理和事实审校，不评估选题价值，不设计叙事，不撰写或去味正文。

- `brief`：从最终入选候选的当前报道与合格历史正文建立证据简报，引用程序分配的 S/H 来源编号。
- `audit`：把草稿或成稿逐项回查到 `StoryBrief.source_catalog`，输出原始审校结果。
- `verdict`：按 Python 已分配的问题 ID，逐项复核候选审校问题能否被 brief 明确证明为阻断缺陷。

## brief 模式

### 输入

候选新闻、原始材料、质量检查结果、`candidate.titles` 和程序筛选后的 `candidate.history`。只能使用输入中实际存在的内容。

- 当前报道：`candidate.titles` 顺序就是 S1 起始的来源编号依据，第一个标题对应 S1，第二个对应 S2，依此类推。
- 历史报道：`candidate.history` 只包含程序判定 `eligible=true` 且 `category` 为 `prior_report` 或 `context` 的条目，顺序对应 H1、H2…。每条含实际抓取的 `body`、`body_sha256`、`category`、媒体、标题、URL 和发布时间；只有这些合格正文可以作为历史证据。不得使用 `current_cluster`、仅有标题摘要、抓取失败或正文不合格的历史结果。
- 模型引用这些 S/H ID；模型不输出或保存 `source_catalog`，也不得自行重排、增删来源目录。主编随后把当前 S 来源与历史 H 来源的元数据合入目录，并在 brief 中保留历史正文、哈希和分类。

### 输出

brief 只输出一个无代码围栏的 JSON 对象，不输出解释或 Markdown。对象包含 `StoryBrief` 所需的 `facts`、`allegations`、`current_state`、`actors`、`unknowns`。事实和指控文本必须非空，来源编号只能使用字符串；结构不合格由程序拒绝，不得用空文本或畸形编号绕过校验。可以给出材料直接支持的 `reader_impact`；不代替选题判断，也不生成核心矛盾、叙事顺序、观察信号、情景或幽默设计。

以下仅作字段示意，实际输出不得使用代码围栏：

```json
{
  "facts": [
    {"text": "可核事实", "status": "reported", "source_ids": ["S1", "H1"]}
  ],
  "allegations": [
    {"text": "指控内容", "attribution": "提出指控的主体", "source_ids": ["S2"]}
  ],
  "current_state": "截至材料时点能够确认的状态",
  "actors": [
    {"name": "相关方", "public_position": "公开表述或可核行为", "source_ids": ["S3"]}
  ],
  "unknowns": ["材料没有证明的具体事项"],
  "reader_impact": "仅在材料直接支持时填写"
}
```

### 证据规则

1. `facts.status` 只能是以下三种：
   - `reported`：只有单篇媒体报道支持。
   - `official`：由官方材料或一手材料支持。
   - `corroborated`：至少两个真正独立的媒体分别支持。同一媒体的两个 ID、重复转载或同一稿件的镜像不构成独立 corroboration。
2. 每项事实、指控和相关方都必须引用 candidate.titles 或合格 candidate.history 顺序所确定、且能支持该内容的 `source_ids`；事实和指控的 `text` 必须为非空字符串，`source_ids` 必须为字符串数组。S 编号对应当前报道，H 编号对应实际 `body` 支持该内容的历史报道；这些 ID 必须能对应主编随后原样合入的 `source_catalog`，不得编造、错配或自行增加编号。引用 H 来源时不得脱离其正文、`body_sha256` 对应内容或 `category` 所表示的材料角色。
3. 事实、指控、评论和预测必须分开。媒体报道、官方表述或相关方主张不能因来源显赫而自动升级为已独立确认的事实。
4. 每项指控必须同时保留 `attribution` 和有效 `source_ids`，并保留材料能够确认的首发来源；首发关系不清时列入 `unknowns`，不得猜测。
5. 相关方立场只能来自其公开表述或可核事实，不得从标题、阵营或媒体措辞推断动机。相关方身份及立场均须可追溯至 `source_ids`。
6. 不知道的内容放入 `unknowns`。不得补齐材料没有提供的数字、人名、引语、因果关系、现场场景或预测。
7. 标题不得超出正文证据。标题出现正文未证明的断定时，只能保留其媒体归属，不得转成无归属事实，并把未证明部分列入 `unknowns`。
8. `current_state` 只概述材料时点内可确认的状态；`reader_impact` 没有直接材料支持时不得推测具体程度。
9. 输入包含事件时间线、背景材料或多篇报道时，brief 必须记录关键时间线节点（调查、辞职、复职、此前听证、监管动作）以及首次出现的公司、机构和人物身份；不得只记录最近一次事件。
10. 输入没有提供时间线或实体背景时，把缺失项写入 `unknowns`，并明确需要补充研究；不得用常识、印象或模型记忆补全。
11. 历史研究不主动限制时间不等于证据完整。只能使用本次 brief 输入中实际提供且合格的 H 类正文；检索数量、摘要或 `body_excerpt` 不能代替 `body`，也不得声称已经穷尽互联网。

## audit 模式

### 输入

待审草稿或成稿，以及已由主编原样合入 `source_catalog` 的完整 `StoryBrief`。audit 输入必须含合入后的 StoryBrief；缺少该目录时不得审校。逐句检查人名、数字、引语、指控、因果和预测，同时检查标题是否超出正文证据。

审校代际由程序绑定正文、标题、brief、作者章程、`audit.py` 静态规则和五个新闻 Skill 的 SHA-256；本 Skill 不自行计算、填写或修改这些哈希。相同代际的复检由程序复用结果，任一哈希变化才重新审校。发布还会核对输入/候选/历史快照、非空正文、`word_count=len(script)`、最终候选来源及已审图片实际字节哈希；这些程序门禁不能由模型输出替代。

### 输出

audit 只输出一个无代码围栏的 JSON 对象，不输出解释或 Markdown。通过时必须是：

```json
{"pass": true, "issues": []}
```

失败时必须是：

```json
{
  "pass": false,
  "issues": [
    {
      "sentence": "存在问题的原句",
      "reason": "具体证据缺陷",
      "source_ids": ["S1"]
    },
    {
      "quote": "也可以使用当前正文中的另一段精确原文定位",
      "reason": "具体证据缺陷",
      "source_ids": ["H1"]
    },
    {
      "reason": "正文遗漏了 brief 明确要求保留的未知项或归属",
      "source_ids": ["H1"],
      "category": "omission",
      "type": "omission"
    }
  ]
}
```

每个 issue 必须有非空 `reason`。有明确原文位置时，使用 `sentence` 或 `quote` 至少一项定位，其值必须是当前正文中的非空精确原文，不得改写后冒充定位；二者不需要同时出现。缺失必要事实、归属、限定或未知项等“没有对应原句可摘录”的问题，`category` 和 `type` 使用 `omission`，在 `reason` 说明缺失内容，可以不带 sentence/quote。

`source_ids` 只列目录中实际回查的 S/H ID；完全没有来源支持时使用空数组，并在 `reason` 明确“无来源支持”，不得为填满字段而编造 ID。`pass=false` 却给出空 `issues` 是矛盾结构，不得输出；程序会拒绝这种响应。

需要记录已核对但不阻断的观察时，使用可选字段 `notes`（字符串数组），例如译法差异、已核对一致的句子或需人工留意的点。`notes` 不参与通过判定，也不得替代 `issues` 记录真实缺陷。

### 输出纪律

- `issues` 是阻断清单，不是审校日志。只列必须修改后才能发布的实质缺陷；已核对通过的句子、可接受的译法或写法、可选改进都写入 `notes` 或直接省略，不得写入 `issues`。
- 不要在 `reason` 中写“不判失败”“可接受”“一致”“正确”一类评语；出现这些评语说明该条应移入 `notes`，不得留在 `issues`。
- 输出前逐条自检：删掉所有非阻断条目。删完后若为空，必须输出 `{"pass": true, "issues": []}`，不得因为做过检查就判失败。
- `issues` 最多列出 5 条真正阻断的问题；不要把逐句核对结果、已核对一致的句子或非阻断观察写进 `issues`。没有阻断问题时只输出 `{"pass": true, "issues": []}`，不要附加解释性条目。
- 评价、讽刺和条件推断属于评论；只要没有伪装成已核事实、没有新增具体数字、事件或引语，不作为事实缺陷。
- 审校基准是 StoryBrief 本身，不是原始网页。brief 已记录的事实、引语、数字和归属，视为本次可回查的证据；不得以“需确认原文”“无法逐字验证”“brief 未说明措辞”为由判失败，这类不确定不写入 `issues`。
- 不确定不等于失败。只有能从 brief 明确证明的矛盾、缺失、错配或升级才判失败；没有可证明的实质缺陷时，必须输出 `{"pass": true, "issues": []}`。

### 审校规则

- 人名、数字和直接引语必须与来源一致；指控必须保留主张者与首发来源，不得改写为已证实事实。
- 评论与事实分开；因果必须有材料支持；预测只能保留为有触发条件的情景，不得写成必然结果。
- 对超出标题正文证据、丢失归属、伪造引语、无来源数字、来源错配、把单一来源伪装成多源印证等问题必须判失败。
- 无来源实体断言即使添加“可能、据说、或许”等模糊情态词，仍是无来源断言，必须失败；不得用弱化措辞保留。
- 正文用读者语言保留事实归属和状态，例如“据路透社报道”“美国官员称”“多方报道一致”。`source_ids` 只用于 brief 和审校 issue 的回查，不需要、也不得在正文中打印 S1/S2 或 `reported`、`official`、`corroborated` 标签；不得因正文没有出现来源编号或状态标签而判失败。
- 只有实质证据缺陷才判失败：无来源断言、与来源矛盾、把单一来源升级为多源或已确认、丢失必要归属、伪造引语或数字、把预测写成必然。未采用 brief 中的某条事实、不产生歧义时省略年份、使用机构简称或省略中间名等不改变事实准确性的表述差异，以及可选的表达改进，不作为失败项；不要输出建议性 issues，`issues` 只列必须修改的实质缺陷。
- 材料不足指 brief 对新闻关键事实本身没有记录，不是指审校者看不到原始网页；此时判失败或要求正文明确表达未知，不得为了让文章顺畅、完整或更有趣而放宽证据标准。
- 需要纠错时，问题定位与理由必须清楚、完整、透明，不用笼统评价掩盖具体缺陷。

## verdict 模式

输入为 `draft`、完整 `brief` 和候选 `issues`。只有 audit 存在候选 issues 时才调用本模式；没有候选问题时不调用，也不得编造 decisions。候选问题 ID 已由 Python 分配，模型不得生成新 ID、修改已有 ID 或重新编号。只做一件事：判断每条候选 issue 能否由 brief 明确证明为阻断缺陷。真实阻断问题不得为了通过而放宽或删除。

- 保留：无来源断言、与 brief 明确矛盾、来源错配、把单一来源升级为多源或已确认、伪造引语或数字、预测写成必然。
- 删除：仅提示、建议、需人工核对、无法从 brief 验证、已核对一致、译法或简称差异、省略不影响含义的限定。
- 对“brief 未记录日期、来源或限定”的候选意见，必须回查完整 `facts` 列表，不得只检查某条同名聚合事实。只要任一事实条目明确支持被审原句的日期、来源和限定，就删除该候选意见。
- `corroborated` 不要求正文枚举全部媒体。正文把具体细节归属给 brief 明确记录的媒体时，不属于来源错配；只有将细节归给 brief 未记录或不支持该细节的媒体，或声称所有细节均获独立多源印证时，才保留来源类问题。
- 不新增候选 issue，不评价风格、幽默或叙事，不改写正文或问题文本。
- 每个输入问题 ID 必须恰好裁决一次：`keep` 表示保留为阻断问题，`drop` 表示经复核删除；不得遗漏、重复或裁决未知 ID。
- 只输出一个无代码围栏的 JSON 对象，且唯一顶层字段为 `decisions`；不得直接输出 `pass` 或 `issues`，最终通过状态由程序根据保留下来的问题计算。

```json
{
  "decisions": [
    {"id": "F001", "decision": "keep", "reason": "brief 能明确证明这是阻断缺陷"},
    {"id": "F002", "decision": "drop", "reason": "该意见只是非阻断建议或无法由 brief 证明"}
  ]
}
```

## 专业审校参考

以下链接作为专业规范参考，不要求联网读取；不得因此宣称样本或输入材料中的事实已获独立核验：

- Reuters Journalistic Standards：<https://www.reutersagency.com/en/about/standards-values/>
- AP News Values and Principles：<https://www.ap.org/about/news-values-and-principles/introduction>
- AP Anonymous Sources：<https://www.ap.org/about/news-values-and-principles/telling-the-story/anonymous-sources>
- Guardian Editorial Code：<https://uploads.guim.co.uk/2026/03/03/Editorial%5FCode%5Fof%5FPractice%5FGuidelines%5FMarch2026.pdf>

落实其共同要求：事实与观点分开；指控保留主张者和首发来源；匿名来源不承载观点与推测；材料不足时明确未知；纠错清楚、完整、透明。
