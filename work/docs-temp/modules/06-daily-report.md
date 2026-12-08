# 日报构建模块

> 模块：build_daily.py
> 最后更新：2026-12-05

---

## 一、模块概述

将所有数据渲染成日报 HTML，包含 Hero 区域、热点评论卡片、完整新闻列表。

**产出**：`news-daily-YYYY-MM-DD/news-daily-YYYY-MM-DD.html`

**热点数量**：写作 Agent 新流程每次只发布最终入选的一篇，因此正常只有一张本次深度评论卡片。`build_daily.py` 仍读取 `script-draft.json` 的实际记录并兼容最多五条旧数据，不要求凑五张，也不自动替选或补写。

**结构**：`build_daily.py` 已拆为可导入函数，import 时不读取输入、不写输出。`main()` 依次调用 `load_inputs()`、`build_indexes()`、`audit_titles()` 和 `render_html()`；渲染阶段再调用 `build_list()`、`build_cluster_section()` 与 `build_hotspot_card()`。热点卡片数量由实际 `script-draft.json` 决定。

**发布边界**：`propose`、`research`、`run`、`recheck` 和 `revise` 都不调用日报构建，不自动覆盖旧日报。只有用户明确批准后的 `publish` 才写入 `script-draft.json`、复制已审图片并构建日报；审校未通过、快照或图片哈希不符时不得写入。发布前还会重新读取已审图片字节并核对其 SHA-256，防止人工看图后图片被替换或重新绑定；构建成功后日报 HTML 才作为本次发布结果保留。

---

## 二、页面结构

### 2.1 Hero 区域

- 标题：NewsRadar 日报
- 动态统计：文章数、来源数、多源簇数
- 背景：点状网格 + 对角渐变 + SVG 噪点
- Hero 图：优先使用首篇评论的已审真图 `script.image.local_path`，说明文字由该评论来源生成；图片文件不存在或没有评论时渲染内置雷达占位图，不再硬编码 `assets/cluster1-nytimes.jpg`。

### 2.2 热点区域

- 新 Agent 正常为 1 张本次深度评论卡片；旧 `script-draft.json` 最多可渲染 5 张，按实际记录数输出，不凑数。
- 每张卡片：排名 + 标题 + 概述 + 配图 + 字数，点击展开完整评论。
- 新 Agent 发布记录必须已有通过程序与人工双门槛的真图；旧数据没有新图时才使用历史映射，都没有则不渲染图片，不自动生成新闻图片。

### 2.3 来源健康度

- 独立区块 `#sourceHealth`，默认折叠，不改变 Hero 与列表中的活跃来源统计。
- 数据来自 `survey-result.json`（存在时由 `load_inputs()` 读取，缺失则面板不渲染）。
- 只列出 `blocked=true`、HTTP 401/403/405，或 verdict 含“403/拦截”的来源，并标注今日是否有产出：
  - **降级可用**：站点直连受限，但 RSS 代理当日仍有产出。
  - **不可用**：没有可用订阅，或 RSS 代理当日无产出。
- 面板头部展示 `配置 / 今日活跃 / 降级可用 / 不可用` 四个计数；来源名、状态和原因均经过 `html.escape`。

### 2.4 列表区域

- 分页：按分类块聚合，每页最多 200 条，页数随数据量动态变化
- 搜索功能
- 分类分组（科技/政治/商业经济/国际地缘/文娱健康）
- 国家列、来源中文列、概述 30–55 字、分类色标签

---

## 三、数据对齐

### 3.1 动态统计

```python
# render_html() 内按实际输入计算
N_ARTICLES = len(dd)
N_SOURCES = len(set(d["source"] for d in dd))
N_MULTI = len([c for c in clusters if len(c.get("sources", [])) > 1])
```

### 3.2 配图策略

```python
# writing_agent/daily.py::hotspot_image(script, index)
# 1. 优先使用 script["image"]["local_path"]（通过双门槛的真图）
# 2. 旧稿没有新图时，回退到历史 v6-topic-N 映射
# 3. 都没有 → 不渲染图片，不自动生成漫画
```

---

## 四、配色方案

| 元素 | 颜色 | 说明 |
|------|------|------|
| 主色 | `#0F2C4D` | 深蓝藏青 |
| 强调色 | `#E8722A` | 暖橙 |
| 背景 | `#FAFAF8` | 米白 |
| 文字 | `#1A1A2E` | 深灰 |

---

## 五、交互功能

- **热点卡片**：点击展开完整评论，每次只显示一个
- **搜索**：按标题/来源/概述搜索
- **分页**：`MAX_ITEMS_PER_PAGE=200`，按分类块合并，支持翻页
- **分类筛选**：按分类筛选新闻

---

## 六、开发注意事项

1. **修改配色**：在 `render_html()` 的 CSS 变量里修改 `--accent` / `--ink`
2. **修改配图**：在 `writing_agent/daily.py::hotspot_image()` 调整优先级
3. **修改布局**：在 `render_html()` 的 HTML 模板里修改结构
4. **调试**：用 `python3 build_daily.py` 重新构建；也可在临时目录设置 `NEWS_DATE` 和 `PYTHONPATH` 验证输出
5. **Agent 发布日期**：`publish` 从运行 `state.date` 注入 `NEWS_DATE`，不得从含时间戳和随机后缀的 `run_id` 推导；非发布命令不自动重建或覆盖旧日报。发布校验同时要求正文非空、`word_count=len(script)`、`sources` 等于最终候选快照来源，并匹配输入、候选、历史及审校规则代际哈希
6. **热点数量**：新流程一篇是正常结果，`scripts[:5]` 只是旧数据兼容上限，不是生成目标
7. **发布回滚**：发布进程捕获到异常或 `KeyboardInterrupt` 时，除 `script-draft.json`、本次同名图片、运行 audit/state 外，也恢复本次日报 HTML 的原有字节；若 HTML 原先不存在则删除本次新文件。该机制不承诺断电或进程被强制终止时仍能执行回滚，也不表示整个日报目录是单一事务
8. **Hero 配图**：`hero_image_html()` 只引用实际存在的已审图片，缺图时使用 `.hero-img-empty` 内置占位图；不要恢复对固定 `assets/` 文件的硬编码引用

---

## 七、具体开发步骤

### 7.1 修改配色方案

**步骤**：
1. 确定新的配色（主色、强调色、背景色）
2. 在 CSS 变量里修改
3. 重新构建日报

**代码示例**：

```python
# build_daily.py
CAT_COLOR = {
    "科技": "#2D7FD4",      # 深蓝 → 改为 #1E40AF
    "政治": "#8B5CF6",      # 紫罗兰 → 改为 #7C3AED
    "商业经济": "#D946EF",  # 品红 → 改为 #C026D3
    "国际地缘": "#DC2626",  # 红色
    "汽车": "#F59E0B",      # 琥珀
    "文娱健康": "#10B981",  # 翠绿
    "其他": "#6B83A0",
}
```

```css
/* HTML 模板里的 CSS 变量 */
:root {
  --accent: #0F2C4D;    /* 主色：深蓝藏青 */
  --accent2: #E8722A;   /* 强调色：暖橙 */
  --bg: #FAFAF8;        /* 背景：米白 */
  --ink: #1A1A2E;       /* 文字：深灰 */
}
```

### 7.2 修改配图策略

**步骤**：
1. 确定新的配图策略（如优先真图 → 抓不到用占位图）
2. 在 `writing_agent/daily.py::hotspot_image()` 里调整优先级
3. 重新构建日报

**代码示例**：

```python
# writing_agent/daily.py
def hotspot_image(script, index):
    image = (script.get("image") or {}).get("local_path")
    legacy = ["images/v6-topic-1.jpg", ..., None]
    return image or legacy[index]
```

如需增加占位图，应在 `build_hotspot_card()` 里判断返回值为空后再渲染，仍不得自动生成新闻图片。

### 7.3 修改页面布局

**步骤**：
1. 确定新的布局；区分“实际卡片数量”和“旧数据兼容上限”，不要把上限当成必须凑满的产量。
2. 在 HTML 模板里修改结构。
3. 重新构建日报。

**当前热点切片**：

```python
# build_daily.py::render_html()
# 新 Agent 的 scripts 正常只有 1 条；最多 5 条用于兼容旧数据。
hotspot_scripts = [(None, s) for s in scripts[:5]]

# 热点区域标题等布局直接在 render_html 的 HTML 模板里修改。
```

### 7.4 添加新功能（如导出 PDF）

**步骤**：
1. 确定新功能（如导出 PDF）
2. 在 `build_daily.py` 里添加新功能
3. 测试新功能

**代码示例**：

```python
# build_daily.py 新增导出 PDF 功能
import weasyprint

def export_pdf(html_path, pdf_path):
    """将 HTML 日报导出为 PDF"""
    weasyprint.HTML(html_path).write_pdf(pdf_path)

# 在 main() 里添加
if args.pdf:
    export_pdf(output_html, output_pdf)
```

---

## 八、核心代码示例

### 8.1 入口与数据加载

直接执行 `build_daily.py` 时读取环境变量或默认值；由写作 Agent 发布时，调用方明确设置 `NEWS_DATE=state.date`。`run_id` 只标识运行目录，不作为日报日期。

```python
def main():
    date = os.environ.get("NEWS_DATE", "2026-12-03")
    inputs = load_inputs()
    zh_map, cluster_urls = build_indexes(inputs["ddzh"], inputs["clusters"])
    audit_titles(inputs["dd"], zh_map)
    page = render_html(
        date,
        inputs["dd"],
        inputs["clusters"],
        inputs["scripts"],
        inputs["source_zh"],
        inputs["cat_map"],
        inputs["country_map"],
        zh_map,
        cluster_urls,
        inputs["summary_map"],
    )
    ...
```

### 8.2 动态统计（render_html）

```python
N_ARTICLES = len(dd)
N_SOURCES = len(set(d["source"] for d in dd))
N_MULTI = len([c for c in clusters if len(c.get("sources", [])) > 1])
```

### 8.3 热点卡片

```python
def build_hotspot_card(idx, cluster, script):
    zh_title = script.get("title") or script.get("topic", "")
    sources_html = " · ".join(script.get("sources", []))
    first_para = paragraphs(script.get("script", ""))[0] or ""
    summary = first_para[:90] + ("…" if len(first_para) > 90 else "")
    img_src = hotspot_image(script, idx)
    ...
```

### 8.4 完整列表

```python
def build_list(dd, cat_map, zh_map, summary_map, cluster_urls, source_zh, country_map):
    # 1. 按分类分组，多源簇条目单独展示
    # 2. 输出分类块与隐藏的 flatList（供搜索读取 data-title/data-source/data-cat）
    # 3. 返回 HTML 字符串
    ...
```
