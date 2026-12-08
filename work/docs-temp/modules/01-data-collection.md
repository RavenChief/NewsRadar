# 数据采集模块

> 模块：rss_run.py / list_run.py / fix_reuters.py / merge_fetch.py / source_survey.py
> 最后更新：2026-12-04

---

## 一、模块概述

数据采集是 NewsRadar 的第一步，负责抓取新闻标题、链接、正文。

**数据来源**：
- RSS 源（rss_run.py）：读取 `survey-result.json` 中 `verdict="RSS可用"` 且带 `feed` 的来源
- 列表页源（list_run.py）：按内置站点规则解析 21 个无 RSS 来源
- Reuters 特殊处理（fix_reuters.py）
- 合并 + 抓正文（merge_fetch.py）
- 来源探测（source_survey.py）：生成 `survey-result.json`

**产出**：`daily-digest.json`（条数随当日来源与时间窗变化，含标题、链接、正文、来源、时间）

所有采集脚本只使用 Python 标准库（`urllib`、`re`、`gzip`、`ssl`、`concurrent.futures`），不依赖 `feedparser`、`requests` 或 `BeautifulSoup`。

---

## 二、rss_run.py — RSS 抓取

### 2.1 功能

从 `survey-result.json` 中的可用 RSS 源抓取最新新闻，默认每个源取最近 3 条，时间窗 48 小时。

### 2.2 输入

- `survey-result.json`：RSS 源配置（URL、来源名、国家）

### 2.3 输出

- `rss-digest.json`：抓取的原始新闻列表

### 2.4 核心逻辑

```python
# 1. 读取 survey-result.json，筛选 verdict="RSS可用" 且含 feed 的来源
# 2. ThreadPoolExecutor（默认 8 线程）并发抓取
# 3. 用正则解析 RSS <item> 或 Atom <entry>，提取标题、链接、时间
# 4. 优先取 48 小时内的条目；窗口内无更新时回退到最新条目
# 5. 每个源最多取 3 条，写入 rss-digest.json
```

### 2.5 关键技术

- **urllib + 正则**：标准库抓取与 XML 解析，无第三方依赖
- **代理**：`configure_proxy(GEPROXY, bypass_local=True)` 在 `main()` 内调用
- **NO_PROXY**：localhost/127.0.0.1 不走代理（RSSHub 本地实例）
- **参数**：`--hours`（默认 48）、`--per-source`（默认 3）、`--workers`（默认 8）、`--survey`、`--out`

### 2.6 特殊源处理

| 源 | 处理方式 |
|---|---|
| AP News | RSSHub `/apnews/rss`（本地实例） |
| Reuters | Google News RSS（需 fix_reuters.py 解码） |
| Bloomberg/FT/Politico | 官方 RSS（公开，不需要订阅） |

### 2.7 常见问题

| 问题 | 原因 | 解决 |
|---|---|---|
| RSS 源返回空 | 源挂了或被墙 | 检查代理，换 RSSHub |
| 时间解析失败 | RSS 格式不标准 | `parse_feed()` 逐条容错，无法解析时间时按窗口回退 |
| 重复新闻 | 多个源报同一事件 | 后续聚类处理 |

---

## 三、list_run.py — 列表页抓取

### 3.1 功能

按站点规则从 21 个无 RSS 来源抓取新闻标题和链接。

### 3.2 输入

- 内置 `RULES`：每个域名的正文链接特征（作用于 URL path）
- `survey-result.json` 中需要列表页解析的来源

### 3.3 输出

- `list-digest.json`：抓取的原始新闻列表

### 3.4 核心逻辑

```python
# 1. 对每个列表页：
#    - 用 urllib 抓取 HTML
#    - 用正则提取候选链接，按 RULES 的 path 特征过滤
#    - 用 NAV 正则剔除标签页、作者页、登录页等导航链接
#    - 取最近 5 条
# 2. 写入 list-digest.json
```

### 3.5 关键技术

- **标准库 urllib + 正则**：HTML 抓取与链接提取
- **CSS 选择器**：每个源定制选择器
- **Scrapling**：部分源用 Scrapling 抓取（更强大的反爬能力）

### 3.6 常见问题

| 问题 | 原因 | 解决 |
|---|---|---|
| 选择器失效 | 网站改版 | 更新选择器 |
| 反爬拦截 | Cloudflare/WAF | 换 UA，加 header |
| 内容为空 | JS 渲染 | 需要 Playwright（未实现） |

---

## 四、fix_reuters.py — Reuters 链接解码

### 4.1 功能

将 Google News RSS 里的 Reuters 跳转链接解码成原始 Reuters URL。

### 4.2 背景

Reuters 官方 RSS 全站 401，无法直接抓取。通过 Google News RSS 可以获取 Reuters 新闻标题和 Google 跳转链接，但需要解码才能得到原始 URL。

### 4.3 核心逻辑

```python
# 1. 读取 rss-digest.json
# 2. 找到 source 含 "Reuters" 的条目
# 3. 如果 link 含 "news.google.com"：
#    - 提取 Google News 文章 ID
#    - 调用 Google News RPC 接口解码
#    - 替换成原始 Reuters URL
# 4. 写回 rss-digest.json
```

### 4.4 关键技术

- **Google News RPC**：`https://news.google.com/_/DotsSplashUi/data/batchexecute`
- **Base64 解码**：Google News 文章 ID 是 Base64 编码

### 4.5 注意事项

- 只处理含 `news.google.com` 的链接，已解码的跳过
- Reuters 正文全站 401，merge_fetch 阶段标记为"标题only"

---

## 五、merge_fetch.py — 合并 + 抓正文

### 5.1 功能

合并 RSS 和列表页数据，抓取每条新闻的正文，自检删除无效条目。

### 5.2 输入

- `rss-digest.json`
- `list-digest.json`

### 5.3 输出

- `daily-digest.json`（条数随当日抓取变化，含正文）

### 5.4 核心逻辑

```python
# 1. 合并 rss-digest.json 和 list-digest.json
# 2. 对每条新闻：
#    - 检查 .fetch-memory.json 黑名单
#    - 5 级 fetch fallback 抓正文
#    - 提取正文文本（去 HTML 标签）
#    - 自检：正文 < 80 字 → 尝试 RSS summary 兜底
#    - 自检：正文仍 < 80 字 → 删除
# 3. 写入 daily-digest.json
```

### 5.5 5 级 Fetch Fallback

| 级别 | 方法 | 适用场景 |
|------|------|----------|
| 1 | Chrome UA + 清 cookie + Referer 伪装 | 普通站点 |
| 2 | Safari UA | 部分反爬站点 |
| 3 | Windows UA | 部分反爬站点 |
| 4 | Google Cache | 付费墙站点（NYTimes 等） |
| 5 | archive.org | 有快照的站点 |

### 5.6 STRICT_PAYWALL 白名单

以下域名累计失败 3 次后进入黑名单，后续直接跳过：

```
nytimes.com, wsj.com, bloomberg.com, ft.com, politico.com,
fastcompany.com, arstechnica.com, autocar.co.uk, reuters.com, economist.com
```

**注意**：AP News、CBS News 等开放站点不在白名单里，即使失败也不会进黑名单。

### 5.7 RSS Summary Fallback

如果正文抓取失败（< 100 字），但 RSS 自带 summary ≥ 100 字，则用 summary 兜底：

```python
if len(body) < 100 and len(rss_summary) >= 100:
    body = rss_summary
    body_status = "RSS摘要兜底"
```

**效果**：32 条新闻通过 RSS summary 兜底保住。

### 5.8 自检删除规则

| 规则 | 说明 |
|------|------|
| 3 次全失败 + body 无效 | 删除 |
| 标题 < 8 字 | 删除 |
| 图片 alt 标题 | 删除 |
| body < 80 字（含 RSS 兜底后） | 删除 |

### 5.9 代理配置

```python
GEPROXY = os.environ.get("GEPROXY", "http://127.0.0.1:17890")

def configure_network():
    configure_proxy(GEPROXY, lowercase=True)   # newsradar_core.py
    install_opener(build_opener(ProxyHandler({...})))
```

代理环境变量和 urllib opener 只在 `main()` 内配置，import 脚本时不再产生副作用；`rss_run.py`、`fix_reuters.py` 同样在 `main()` 内调用 `configure_proxy()`。

### 5.10 常见问题

| 问题 | 原因 | 解决 |
|---|---|---|
| 付费墙抓不到 | BPC 是浏览器扩展，Python 用不了 | Google Cache fallback |
| 正文乱码 | 编码问题 | 自动检测编码 |
| 正文污染 | `<script>` 标签混入 | 正则清理 |
| 抓取太慢 | 并发不足 | `rss_run.py` 用 `ThreadPoolExecutor`；列表页同样并发 |

---

## 六、数据流程图

```
survey-result.json
       ↓
  rss_run.py ──→ rss-digest.json
                      ↓
               fix_reuters.py（解码 Reuters 链接）
                      ↓
  list_run.py ──→ list-digest.json
                      ↓
               merge_fetch.py（合并 + 抓正文 + 自检）
                      ↓
               daily-digest.json（动态条数）
```

---

## 七、配置参数

| 参数 | 位置 | 默认值 | 说明 |
|------|------|--------|------|
| `--hours` | rss_run.py | 72 | 抓取最近 N 小时的新闻 |
| `--per-source` | rss_run.py | 5 | 每个源取 N 条 |
| `GEPROXY` | merge_fetch.py | `http://127.0.0.1:17890` | GeLink 代理地址 |
| `STRICT_PAYWALL` | merge_fetch.py | 10 个域名 | 严格付费墙白名单 |
| `body_threshold` | merge_fetch.py | 200 | 正文最小长度 |
| `RSS fallback` | merge_fetch.py | 100 | RSS summary 最小长度 |

---

## 八、开发注意事项

1. **新增 RSS 源**：在 `survey-result.json` 里添加，需要包含 URL、来源名、国家
2. **新增列表页源**：在 `list_run.py` 里添加 URL 和 CSS 选择器
3. **新增付费墙域名**：在 `STRICT_PAYWALL` 里添加
4. **修改代理**：在 `merge_fetch.py` 里修改 `GEPROXY`
5. **调试抓取**：用 `--dry-run` 模式（未实现，建议添加）

---

## 九、具体开发步骤

### 9.1 新增一个 RSS 源

**步骤**：
1. 找到 RSS feed URL（通常在网站底部或 `/feed` 路径）
2. 测试 feed 是否可用：`curl -I "https://example.com/feed"`
3. 在 `survey-result.json` 里添加条目
4. 运行 `python3 rss_run.py --survey survey-result.json` 验证

**代码示例**：

```json
// survey-result.json 新增条目
{
  "name": "Example News",
  "url": "https://example.com",
  "feed": "https://example.com/feed",
  "group": "科技",
  "region": "美国",
  "verdict": "RSS可用"
}
```

```bash
# 验证新源
python3 rss_run.py --survey survey-result.json --hours 72 --per-source 5
```

### 9.2 新增一个列表页源

**步骤**：
1. 打开列表页，用浏览器开发者工具找到新闻标题的 CSS 选择器
2. 在 `list_run.py` 里添加 URL 和选择器
3. 运行 `python3 list_run.py` 验证

**代码示例**：

```python
# list_run.py 新增源
SOURCES.append({
    "name": "Example News",
    "url": "https://example.com/news",
    "selector": "article h2 a",  # CSS 选择器
    "group": "科技",
    "region": "美国",
})
```

### 9.3 新增一个付费墙域名

**步骤**：
1. 确认域名有严格付费墙（NYTimes/Bloomberg 等）
2. 在 `merge_fetch.py` 的 `STRICT_PAYWALL` 里添加
3. 运行 `python3 merge_fetch.py` 验证

**代码示例**：

```python
# merge_fetch.py
STRICT_PAYWALL = {
    "www.nytimes.com",
    "www.bloomberg.com",
    "www.ft.com",
    "www.wsj.com",
    "www.politico.com",
    "www.fastcompany.com",
    "arstechnica.com",
    "www.autocar.co.uk",
    "www.economist.com",
    "www.newpaywall.com",  # 新增
}
```

### 9.4 修改代理配置

**步骤**：
1. 确认新的代理地址和端口
2. 在 `merge_fetch.py` 和 `rss_run.py` 里修改 `GEPROXY`
3. 重启流水线

**代码示例**：

```python
# merge_fetch.py / rss_run.py
GEPROXY = os.environ.get("GEPROXY", "http://127.0.0.1:17890")  # 修改端口
```

### 9.5 调试抓取失败

**步骤**：
1. 检查 `.fetch-memory.json` 看失败次数
2. 手动测试 URL：`curl -I "https://example.com/article"`
3. 检查代理是否工作：`curl -x http://127.0.0.1:17890 -I "https://example.com"`
4. 尝试 Google Cache：`curl "https://webcache.googleusercontent.com/search?q=cache:https://example.com/article"`

**代码示例**：

```python
# 调试单条 URL
from merge_fetch import fetch_with_retry
raw, cs, body, status, attempts = fetch_with_retry("https://example.com/article")
print(f"状态: {status}, 尝试次数: {attempts}, 正文长度: {len(body)}")
```

---

## 十、核心代码示例

### 10.1 RSS 抓取（rss_run.py）

```python
def fetch(url, timeout=15):
    """带重试的 RSS 抓取"""
    for attempt in range(2):
        try:
            req = Request(url, headers={"User-Agent": UA, "Accept-Encoding": "gzip"})
            with urlopen(req, timeout=timeout) as r:
                raw = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
                return raw.decode("utf-8", "ignore")
        except (HTTPError, URLError, TimeoutError, ssl.SSLError):
            if attempt == 0:
                time.sleep(1.5)
    return ""

def parse_feed(xml):
    """解析 RSS XML，提取标题/链接/时间/摘要"""
    items = []
    blocks = re.findall(r"<item\b.*?</item>", xml, re.S | re.I)
    if not blocks:
        blocks = re.findall(r"<entry\b.*?</entry>", xml, re.S | re.I)
    for b in blocks:
        t = re.search(r"<title[^>]*>(.*?)</title>", b, re.S | re.I)
        l = re.search(r"<link[^>]*>(.*?)</link>", b, re.S | re.I)
        d = re.search(r"<(pubDate|published|updated|dc:date)[^>]*>(.*?)</\1>", b, re.S | re.I)
        s = re.search(r"<(description|summary|content)[^>]*>(.*?)</\1>", b, re.S | re.I)
        items.append({
            "title": clean(t.group(1)) if t else "",
            "link": clean(l.group(1)) if l else "",
            "time": parse_date(clean(d.group(2)) if d else ""),
            "summary": clean(s.group(2))[:220] if s else "",
        })
    return items
```

### 10.2 5 级 Fetch Fallback（merge_fetch.py）

```python
def fetch_with_retry(url, body_threshold=200):
    """5 级 fallback：Chrome → Safari → Windows → Google Cache → archive.org"""
    attempts = [
        (lambda: fetch_bytes(url), 15),           # A: Chrome UA + BPC headers
        (lambda: fetch_bytes_alt(url, 1), 15),    # B: Safari UA
        (lambda: fetch_bytes_alt(url, 2), 15),    # C: Windows UA
        (lambda: fetch_google_cache(url), 20),    # D: Google Cache
        (lambda: fetch_archive(url), 20),         # E: archive.org
    ]
    
    for idx, (fn, to) in enumerate(attempts, 1):
        time.sleep(0.6 if idx > 1 else 0)
        raw, cs = fn()
        html = decode(raw, cs)
        body, status = parse_body(html)
        if body and len(body) >= body_threshold and not PAYWALL.search(body):
            return raw, cs, body, status, idx
    
    return b"", "", "", "失败", len(attempts)
```

### 10.3 RSS Summary Fallback（merge_fetch.py）

```python
# 如果正文抓不到，但 RSS 自带 summary 够长，用 summary 兜底
if len(body) < 100 and len(rss_summary) >= 100:
    body = rss_summary
    body_status = "RSS摘要兜底"
```

### 10.4 自检删除（merge_fetch.py）

```python
# 自检规则
DELETED = []
for item in items:
    # 规则 1：3 次全失败 + body 无效
    if item["attempts"] >= 3 and len(item["body"]) < 80:
        DELETED.append(item)
        continue
    # 规则 2：标题 < 8 字
    if len(item["title"]) < 8:
        DELETED.append(item)
        continue
    # 规则 3：图片 alt 标题
    if re.match(r"^(image|photo|picture)", item["title"], re.I):
        DELETED.append(item)
        continue
```
