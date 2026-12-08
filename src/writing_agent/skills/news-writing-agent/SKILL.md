---
name: news-writing-agent
description: Use when 用户要求提出、研究、运行、复检、修订或发布 NewsRadar 写作任务，或需要处理图片人工审核、中断续跑与明确改选时。
---

# news-writing-agent

## 主编职责

作为主编入口，只负责 `propose`、`research`、`run`、`recheck`、`revise`、`publish` 调度、阶段顺序、独立上下文、状态与快照、结果保存和人工发布门槛。不得直接生成或改写新闻正文，不得兼任选题、证据、评论或去味 Skill。

Trae 与 CLI 使用同一套固定章程、Skill 和流水线，不另建一套写作提示词。用户的选择、图片决定、修订意见和发布批准必须显式传递，不得由主编猜测。

## 固定流程与运行边界

严格按以下顺序执行，不得跳步：

```text
propose：全量候选与正文回灌，固定请求 20 题
→ 用户选择恰好 5 题
→ research：不主动时间过滤地检索并展示历史
→ 用户按五题短名单顺序选择唯一 1 题
→ run：真图下载与人工实际看图
→ news-topic-scout 选题
→ news-evidence brief
→ news-commentary-craft design
→ news-commentary-craft draft
→ news-humanize
→ news-evidence audit / verdict
→ 最终编辑 review / review_verdict
→ ready / needs_human / rejected
→ 按需 revise 或 recheck
→ 用户明确批准
→ publish / 日报
```

每次运行只写最终入选的一篇。所有产物随阶段写入：

```text
writing-output/<date>/runs/<run_id>/
```

运行目录包含 `state.json`、`inputs/` 快照、`candidates.json/md`、`history.json/md`、`history-cache.json`、`image-review.json`、`images/`、`draft.md/json`、`audit.json`、`rejected.json`；明确改选时旧 attempt 归档到 `attempts/`。这些文件随阶段生成，不要求初始化时全部存在。

主状态路径为：

```text
initialized → proposed → researched → selected / image_pending → auditing
→ ready / needs_human / rejected
ready → published
```

只有 ready 可以发布。`propose`、`research`、`run`、`recheck`、`revise` 不得更新 `script-draft.json` 或自动覆盖旧日报。

## propose 调度

- 输入是全量 `clusters-hybrid.json` 和 `daily-digest-zh.json`，按 URL 回灌正文、正文状态、摘要、中文标题和时间等字段；`clusters-hybrid-diff.json` 存在时只作差异信号，不限制候选池。
- 固定请求 20 题；`--count` 省略时默认为 20，提供时也只能为 20，其他数量必须拒绝。编辑兴趣评分综合中国普通读者相关性、人物/冲突/数字信号、独立来源数和正文充分性，不是平台热榜、点击预测或事实质量证明。
- 保存实际输入快照、候选、排除原因、picker 状态与 shortfall。`state.input_sha256`、`candidates_sha256` 绑定输入和候选 JSON 的规范化内容；候选不足必须如实展示，不得编造，也不得在后续自动替用户换题。
- 显式 `topic_id` 必须是非空字符串和安全的单一路径段，禁止绝对路径、`.`/`..` 与路径分隔符。
- 本阶段不写评论、不下载真图、不发布。

## research 调度

- `--select` 必须包含恰好五个不重复且有效的候选序号。研究完成后再次查看时不得静默替换原短名单。
- 不主动按时间过滤检索；展示每题查询状态、结果、抓取状态、正文合格性和无证据原因，并说明只覆盖本次查询和可访问页面，不代表穷尽互联网。
- 结果分类为 `prior_report`、`context`、`current_cluster`。只有实际抓取正文通过质量门槛、`eligible=true` 的 `prior_report`/`context` 可进入后续 brief；当前簇、标题摘要、抓取失败或正文不合格结果不得作为历史证据。
- 保存 `history.json/md` 和 `history-cache.json`，以 `state.history_sha256` 绑定历史 JSON 内容；最终 run 只能使用与这份五题快照对应的候选，续跑与发布均重新核对输入、候选和历史哈希。

## run 调度与单题写作

- `--select` 是五题短名单中的 1–5，不是默认候选清单的原始序号；一次只能选一项并锁定唯一 topic ID。
- 先完成真图双门槛，再执行选题和写作。未经程序验证和人工实际视觉确认，不得进入 brief 或正文阶段；选题 reject 时不得继续写作。
- 每阶段使用独立上下文，只传该阶段规定的输入和必要的上游结构化结果，不把无关候选混入。模型文本响应必须为非空字符串；空响应由程序拒绝，不能当作空稿继续审校或发布。
- 不得向任何阶段喂入 `script-v15` 至 `script-v19` 旧稿，也不得把旧稿当作写作输入、事实来源或金标准。
- 最终编辑审校只检查事实审校结果、跑题、固定立场和章程，不代写正文。需要内容修改时使用规定的职责 Skill 或用户显式 revise。
- 中断时保存真实状态，续跑不得把半成品标为 ready。`selected` 且 `final_selection=null` 可恢复选择；`needs_human` 但尚无 `draft.json` 的临时异常允许同题重试。已有完整草稿的同题处于 needs_human/rejected 时，重复 run 不得把旧失败直接变成通过。

### StoryBrief 来源合入

在 `news-evidence brief` 返回后、任何下游阶段前，主编按程序规则合入来源：

1. 按 `candidate.titles` 顺序建立 S1/S2… 当前报道来源。
2. 只取 history 快照中属于最终 topic、`eligible=true` 且分类为 `prior_report/context` 的历史条目，依次建立 H1/H2…。
3. brief 的历史条目保留实际 `body`、`body_sha256`、`category` 等字段；`source_catalog` 追加 H 来源的媒体、标题、URL、发布时间、分类和正文哈希。
4. 模型只引用已有 S/H ID，不输出或保存来源目录，不自行增删或重排。后续 audit 只能接收含完整目录的 StoryBrief。

`news-commentary-craft design` 返回后，主编将 `reader_impact`、`observation_signals`、`scenarios`、`humor_candidates`、`core_conflict` 合入 StoryBrief，再把包含本条 design 的完整 brief 与 author-charter 传给 draft，不另设 design 输入通道。

### 返工与淘汰

初稿首次 `news-humanize` 输入为 `issues=audit_text(draft)`，允许空数组。事实或风格审校失败后的唯一一次自动返工仍交给 `news-humanize`，传入事实和风格 issues，不改交 draft 或 revise。无法在不新增事实的前提下安全修复时，保持失败并记录原因。

每次 humanize 后都必须重新执行事实审校，不得沿用编辑前结果。真实事实、跑题、立场或语义问题不得为了通过而放宽；仍未通过的完整稿件保存为 `needs_human`，明确淘汰保存为 `rejected`。主编不得代写规避淘汰，也不得自动改选另一题。

只有当前状态允许且用户明确改选另一短名单项时，才归档旧 `draft.*`、`audit.json` 等到 `attempts/<topic_id>-<suffix>/` 并建立新 attempt。处理中或 ready 状态不得通过 run 静默换题；ready 后需要另题时应另建运行。

## 内部 review 子模式

流水线以 `mode=review` 调用最终编辑审校，输入为包含 `draft`、完整 `brief`、`charter`、最新事实审校结果 `factual` 和 `charter_sha256` 的 JSON 对象。`charter_sha256` 由 Pipeline 根据当前章程计算并传入；主编不得自行计算或反推 SHA。

审校必须检查是否跑题、是否符合给定 charter 的固定立场、brief 的语义覆盖、预测是否带条件、幽默是否越界。只依据当前 draft 的最新 factual 通过结果（`pass=true` 且 `issues=[]`）和输入章程作判断，不得沿用旧审校结果或另换章程。

此外还必须检查：

- 是否交代事件时间线和关键前置事件；只写最近一场听证、导致读者看不懂来龙去脉的，判失败。
- 公司、机构、人物身份和专业术语首次出现是否解释；裸名称和“一问三不知”式段落判失败。
- 段落、章节之间是否有自然过渡；突兀跳转，或用“这些是……”“还有一条……”硬切段落的，判失败。
- 证据措辞是否精确；把“没有发现能够证明 X 的证据”写成“证明 X 不存在”，或把指控写成结论的，判失败。
- 未解决指控是否写清已知、未知和后续追踪口子；只写“没有证据”就结束的，判失败。
- 行业层面影响是否使用“对中国的影响”；没有个人层面材料却声称个人影响的，判失败。
- 说明无法判断后，是否给出可观察信号及其可能结果；只有“暂无结论”而没有信号→结果的，判失败。
- 情景是否自然衔接、条件与结果是否一一对应；机械堆叠“若……那么……”的，判失败。
- 中文语法、主谓搭配和代词指代是否清晰；并列成分不搭配、代词存在歧义，或列举段落机械重复同一动词的，判失败。
- 标题由用户最终决定。若标题是用户明确指定，只检查标题是否包含未证实事实、是否与正文直接矛盾；不得以风格、语气、吸引力或“框架不符”为由判失败。输入没有提供文章主标题时，不得评价、推测或重建标题，也不得要求正文出现标题。

`issues` 只列必须阻止发布的实质问题。符合章程、可接受、不判失败、来源标注正确等正面评价，以及不影响理解的可选措辞建议，不得写入 issues；没有阻断问题时必须通过，不得把审校日志写成失败理由。

只输出无 Markdown 围栏的 JSON 对象，不输出解释或正文。通过时输出：

```json
{"pass":true,"issues":[]}
```

失败时输出 `pass=false`，且 issues 必须是包含具体非空 reason 的对象数组，例如 `{"pass":false,"issues":[{"reason":"预测缺少触发条件"}]}`。`pass=false` 且 `issues=[]` 是矛盾结构，程序必须拒绝。主编仍不得代写、改写或补写正文，也不得给出替代稿。

## 内部 review_verdict 子模式

当 `mode=review_verdict` 时，输入额外包含原始主编审校结果 `review`，其中问题 ID 已由 Python 分配。只有 raw review 存在候选 issues 时才调用本模式；没有候选问题时不调用，也不得编造 decisions。只复核其中的候选 issues，不得新增问题、改写正文或问题文本、修改 ID、重新编号或另换章程。真实阻断问题不得为了提高通过率而删除。

逐项对照当前 draft、输入 brief 和 charter，删除以下候选意见：

- 正面评价、审校日志、“符合章程”“可接受”“不判失败”等非阻断说明。
- 声称正文缺少某内容，但该内容实际已经存在的误报。
- 输入未提供文章主标题时出现的任何标题评价、标题推测或标题补充要求。
- 要求补充 brief 没有记录的因果、时间、季度、程序影响或其他事实才能解决的意见。
- 不影响读者理解、事实准确、固定立场或条件预测的可选风格建议。
- 重复意见，以及虽有问题但不达到阻断发布程度的意见。

只保留能够由当前正文和输入材料证明的实质阻断问题，例如跑题、固定立场漂移、必要语义缺失、把指控写成事实、条件预测被写成必然结论。不得为了保留问题而提高其严重程度。

每个输入 ID 必须恰好裁决一次，decision 只能为 `keep` 或 `drop`，reason 必须非空。只输出无代码围栏的 JSON，唯一顶层字段为 `decisions`，不得直接输出 `pass/issues`；最终通过状态由程序根据保留项计算：

```json
{
  "decisions": [
    {"id": "R001", "decision": "keep", "reason": "当前正文和 brief 能证明这是实质阻断问题"},
    {"id": "R002", "decision": "drop", "reason": "这是误报或非阻断建议"}
  ]
}
```

## 审校留痕与 recheck

每次写作和修订后的 `audit.json` 必须保留：

- 事实层：`raw_audit`、`factual_verdict`、`factual`。
- 主编层：`raw_review`、`review_verdict`、`review`。
- 当前 `style_issues`、完整 brief，以及正文、标题、brief、作者章程、静态规则实现 `audit.py`（`audit_rules_sha256`）和五个新闻 Skill 的 SHA-256。

问题 ID 由 Python 分配，事实和主编 verdict 都只输出 decisions；每个问题逐项一次，不新增、不改写。`pass=false` 无 issues 的矛盾结构必须拒绝。事实未通过或风格未通过时主编层保持阻断，不得伪造成已执行且通过。

`recheck --draft` 只接受已有完整审校记录的单篇运行：

- 当前正文、标题、brief、章程、`audit.py` 静态规则和五 Skill 哈希与保存值相同，且保存的 factual/review/style 结果完整时，属于相同代际，零模型调用并复用结果。
- 任一哈希变化或保存结果不完整时才重新审校。
- recheck 不得修改正文；执行后撤销既有用户批准状态，再按最新结果进入 ready 或 needs_human。
- 写作、revise、recheck 的每次收尾只调用一次服务层 `_save`，由程序统一计算 `batch_complete/all_passed` 并保存产物；先写阻断发布的 audit，再逐文件原子替换，不得手工拼装审校状态。

## revise 调度

- 只有 ready 或 needs_human 的完整单篇记录可以修订；必须传 `--index 1`，其他序号拒绝。
- 只把当前唯一评论交给 `news-commentary-craft revise`，根据用户 `--note` 修改，不得由主编代写或顺带换题。
- 用户意见不能覆盖事实证据、事实归属或固定立场。修改后重新执行去味、事实、风格和主编审校，保存全部审校层与当前哈希。
- 审校仍不合格则进入 needs_human，不得发布。本命令不表示用户已批准发布，并撤销既有批准状态。

## 图片审核与退出码 2

非交互 run 缺少最终候选的图片内容决定时，在本次运行目录写入 `image-review.json`，进入 `image_pending` 并返回退出码 2，停止尚未完成的写作。

### Trae 续跑

1. 遇到返回码 2 时读取 `image-review.json`，取得最终候选的 `topic_id` 和 `local_path`。
2. 使用 Read 打开 `local_path` 指向的实际图片并查看画面。不得只看 URL、文件名、alt、图说或媒体来源，也不得把程序格式验证当作视觉确认。
3. 把该 topic_id 的 `approved` 布尔值和根据实际画面填写的 `description` 写入决定 JSON。只有画面真实、与候选新闻直接相关且适合作为配图时才设 `approved=true`；通过时 description 必须描述实际内容，拒绝时可为空。

```json
{
  "<topic_id>": {
    "approved": true,
    "description": "实际查看后记录的画面内容"
  }
}
```

4. 使用相同运行目录和 `run --select <1-5> --image-decisions <决定JSON路径>` 续跑。程序仍须保持 `verified=true`；只有批准并写入实际内容描述的候选才能形成 `visual_verified=true`。批准但描述为空是可纠正的输入错误，应查看实际画面后补充，不得编造。已有 `sha256` 的图片若本地字节变化必须拒绝，不得在审核后重绑定另一张图。未视觉确认或未获批准的候选不得进入写作。

纯终端环境可对 `local_path` 执行 `open <local_path>`，向用户询问 `y/N` 并记录实际内容描述，再按同一决定格式续跑。

### 图片源被拦截时

如果程序下载图片遇到 403、405、超时或页面没有 `og:image`，不得换用无关图片、装饰图或伪造记录。应把候选原文链接交给用户，由用户自行打开并截图保存，再用相同运行目录执行：

```bash
python3 news_writing_agent.py run --draft <run目录> --select <1-5> \
  --image-file <用户截图路径> --image-decisions <决定JSON路径>
```

用户截图仍要通过格式校验、实际字节 `sha256` 绑定和人工视觉确认，记录 `origin=user_provided`；未确认前不得写作。只有用户明确要求自行供图时才使用该路径。

如果用户明确坚持使用图库素材或 AI 渲染图，只能标注为示意图：记录 `origin=user_provided_stock`、`illustration=true` 和 `label`（例如“图库 3D 渲染示意图（非新闻现场照片）”）。页面不得显示“人工已审真图”，该图也不得作为事实证据。

## publish 人工门槛

只有在用户明确说“确认发布”后，才可执行 `publish`。缺少 `--approved-by-user` 时必须在读取 state、草稿、候选、history 或调用构建前拒绝；主编不得代替用户批准，也不得把 run、revise 或 recheck 当成发布授权。

即使带有批准参数，发布前仍必须同时满足：

1. `state.stage=ready`，草稿恰好一篇且正文为非空字符串，`word_count=len(script)`，`sources` 与最终候选快照完全一致；审校只包含对应 topic ID，`batch_complete=true`、`all_passed=true`，事实、主编和风格均无阻断问题。
2. 固定请求 20 题，五题短名单完整无重复，唯一最终选择属于该短名单；输入、候选、history 的内容 SHA-256 与 state 一致，候选索引、topic ID 和 history 五题顺序也与短名单一致。
3. 最新正文、标题、brief、作者章程、`audit.py` 静态规则及五个新闻 Skill 的 SHA-256 与当前值全部一致；最后一次 humanize 或 revise 后没有未审校内容。
4. 真图均为 `verified=true` 和 `visual_verified=true`，保留实际内容描述，且 `brief.image` 与最终草稿 image 完全一致；重新读取本地图片实际字节并核对 `image.sha256`，审核后替换图片必须拒绝。
5. 用户已明确批准本次运行，命令提供 `--approved-by-user`。

任一条件不满足都必须拒绝，不得写入日报。2026-12-04 旧扁平目录或其他没有新 state 的草稿缺少运行代际与选择信息，不得通过补字段绕过校验发布。

发布时 `NEWS_DATE` 来自 `state.date`，不是 run_id。新流程正常只发布本次一张深度评论卡片；build_daily 仍兼容最多五条旧数据，但不要求凑五张。只有显式 publish 才更新日报，其他命令不得自动覆盖旧日报。

构建或发布过程中捕获到异常或 `KeyboardInterrupt` 时，恢复 `script-draft.json`、本次同名发布图片、本次日报 HTML、`audit.json` 和 `state.json`；原先不存在的 HTML 删除。不得把该回滚承诺扩大为断电保护或整个日报目录的完整事务。

## CLI

```bash
# --count 省略时默认为 20，提供时也只能为 20
python3 news_writing_agent.py propose --date 2026-12-05 --count 20

# 恰好五个候选序号
python3 news_writing_agent.py research --draft writing-output/2026-12-05/runs/<run_id> --select 1,2,3,4,5

# 五题短名单中选择唯一一项
python3 news_writing_agent.py run --draft writing-output/2026-12-05/runs/<run_id> --select 1

# 看图后的同题续跑
python3 news_writing_agent.py run --draft writing-output/2026-12-05/runs/<run_id> --select 1 --image-decisions <决定JSON路径>

# 复检不改正文
python3 news_writing_agent.py recheck --draft writing-output/2026-12-05/runs/<run_id>

# 本次唯一评论只能使用 index 1
python3 news_writing_agent.py revise --draft writing-output/2026-12-05/runs/<run_id> --index 1 --note "再压缩"

# 仅在用户明确批准后执行
python3 news_writing_agent.py publish --draft writing-output/2026-12-05/runs/<run_id> --approved-by-user

# 生成变现分发包（不自动发布）
python3 news_writing_agent.py distribute --draft writing-output/2026-12-05/runs/<run_id>

# 校验公众号凭据与 IP 白名单
python3 news_writing_agent.py wechat-draft --check

# 创建公众号草稿（只建草稿，不群发）
python3 news_writing_agent.py wechat-draft --draft writing-output/2026-12-05/runs/<run_id>
```

公众号需要 `.env` 中的 `WECHAT_APP_ID`、`WECHAT_APP_SECRET`，并在后台把当前公网 IP 加入白名单。`wechat-draft` 仅在审校通过且 ready/published 时创建草稿，成功后写入运行目录的 `wechat-draft.json`，不保存 access_token。

### 变现分发包

`distribute` 只接受审校通过且 ready/published 的单篇运行，输出 `distribution/` 下的公众号、知乎、头条、小红书、B2B、checklist、landing.html 和 metadata.json。它不会调用平台发布接口，也不会绕过人工审核。若 `metadata.json` 的 `risk_flags` 非空，必须先按 `checklist.md` 改题、补来源、补图片标注或替换未授权图片；图库/AI 渲染图只能作为示意图展示。
