# 翻译模块

> 模块：translate.py
> 最后更新：2026-12-04

---

## 一、模块概述

将抓取到的英文/日文/其他语言标题翻译成中文，供后续聚类、概述、评论使用。

**产出**：`daily-digest-zh.json`（含 `title_zh` 字段）

---

## 二、核心逻辑

```python
# 1. 读取 daily-digest.json
# 2. 对每条新闻：
#    - 检测标题语言（日文/英文/其他）
#    - 日文 → gtrans 优先
#    - 其他 → local（Ollama）优先
#    - 失败 → 逐级 fallback
# 3. 写入 daily-digest-zh.json
```

---

## 三、翻译通道

### 3.1 通道优先级

| 语言 | 第一优先 | 第二优先 | 第三优先 |
|------|----------|----------|----------|
| **日文** | gtrans（Google Translate） | cloud | local（Ollama） |
| **英文** | local（Ollama qwen2.5:7b） | gtrans | cloud |
| **其他** | local | gtrans | cloud |

### 3.2 为什么日文优先走 gtrans？

7B 模型翻日文质量差：
- 半保留半翻译（「スパイ」→ "斯py"）
- 断句错误
- 技术词/人名不完整翻译

Google Translate 翻日文质量碾压 7B。

### 3.3 通道说明

| 通道 | 技术 | 速度 | 质量 |
|------|------|------|------|
| **local** | Ollama qwen2.5:7b-instruct | ~2s/条 | 英文好，日文差 |
| **gtrans** | Google Translate 免费 HTTP 接口 | ~0.5s/条 | 日文好，英文好 |
| **cloud** | Groq 或 Gemini（需要 API key） | 取决于网络 | 作为最后兜底；未配置 key 时返回空 |

每级结果都要通过 `quality_ok()`（至少 3 个中文字符、长度比例 0.15–3.5）才会采用；全部失败时沿用原标题。

---

## 四、语言检测

```python
CJK = re.compile(r"[\u4e00-\u9fff]")

def is_zh(text):
    """已是中文：不含假名，且汉字数量达到阈值"""
    if re.search(r"[\u3040-\u30ff]", text):
        return False
    return len(CJK.findall(text)) >= max(4, len(text) // 6)

def is_jp(text):
    """含平假名或片假名"""
    return bool(re.search(r"[\u3040-\u30ff]", text))

def quality_ok(zh, orig):
    """翻译质量门槛：有中文、长度比例合理"""
    if not zh or len(zh) < 2:
        return False
    if len(CJK.findall(zh)) < 3:
        return False
    ratio = len(zh) / max(len(orig), 1)
    return 0.15 <= ratio <= 3.5
```

---

## 五、关键技术

- **Ollama**：本地 qwen2.5:7b-instruct 模型，`localhost:11434`
- **gtrans**：Google Translate 免费接口
- **语言检测**：正则匹配假名/英文字符

---

## 六、常见问题

| 问题 | 原因 | 解决 |
|---|---|---|
| 日文标题翻坏 | 7B 翻日文质量差 | 日文优先走 gtrans |
| 翻译结果含乱码 | 7B 输出截断 | 检查句末标点，重试 |
| 翻译太慢 | Ollama 模型加载慢 | 预热模型 |
| 部分标题未翻译 | 检测失败 | 手动检查 |

---

## 七、历史运行示例

以下是某次运行的通道分布，仅用于量级参考，不是固定配置：

| 通道 | 条数 | 占比 |
|------|------|------|
| local（Ollama） | 69 | 43% |
| gtrans（Google） | 42 | 26% |
| 原文跳过 | 27 | 17% |
| 其他 | 24 | 14% |

---

## 八、开发注意事项

1. **新增语言**：在 `is_jp()` / `is_zh()` 旁添加检测规则，并在 `main()` 的通道选择处接入
2. **调整通道优先级**：在 `main()` 里修改 `chain` 的构建逻辑
3. **调试翻译**：用 `--limit` 只翻前 N 条，用 `--provider` 固定单一通道
4. **批量重翻**：删除或备份 `daily-digest-zh.json` 后重新运行

---

## 九、具体开发步骤

### 9.1 新增一种语言检测

**步骤**：
1. 确定语言特征（如韩文 Hangul、俄文 Cyrillic）
2. 在 `translate.py` 里添加检测函数
3. 在通道优先级里添加新语言的处理逻辑

**代码示例**：

```python
# 新增韩文检测
def is_kr(t):
    """含韩文 Hangul → 韩文标题"""
    return bool(re.search(r"[\uac00-\ud7af]", t))

# 在 main() 的通道选择处添加
if is_kr(title):
    chain = [("gtrans", gtrans), ("local", lambda t: ollama(t, model))]
```

### 9.2 调整翻译通道优先级

**步骤**：
1. 确定哪种语言走哪个通道
2. 在 `main()` 里修改 `chain` 的构建顺序
3. 测试翻译质量

**代码示例**：

```python
# 当前：日文优先 gtrans，其他优先 local
if is_jp(title):
    chain = [("gtrans", gtrans), ("local", lambda t: ollama(t, model)), ("cloud", cloud)]
else:
    chain = [("local", lambda t: ollama(t, model)), ("gtrans", gtrans), ("cloud", cloud)]

# 修改：所有语言都优先 gtrans（如果 local 质量不好）
chain = [("gtrans", gtrans), ("local", lambda t: ollama(t, model)), ("cloud", cloud)]
```

### 9.3 调试翻译质量

**步骤**：
1. 用 `--limit` 先跑少量条目，或用 `--provider` 固定单一通道
2. 检查翻译结果是否有乱码/截断
3. 如果质量差，换通道重试

**代码示例**：

```bash
# 只翻前 20 条，并固定走 Google
python3 translate.py --limit 20 --provider gtrans

# 检查翻译结果
python3 -c "
import json
data = json.load(open('daily-digest-zh.json'))
for d in data:
    if 'nytimes' in d.get('source', '').lower():
        print(f\"原文: {d['title']}\")
        print(f\"译文: {d.get('title_zh', 'N/A')}\")
        print()
"
```

---

## 十、核心代码示例

### 10.1 语言检测（translate.py）

```python
CJK = re.compile(r"[\u4e00-\u9fff]")

def is_zh(t):
    """检测是否已是中文"""
    if re.search(r"[\u3040-\u30ff]", t):  # 含假名 → 日文，需翻译
        return False
    return len(CJK.findall(t)) >= max(4, len(t) // 6)

def is_jp(t):
    """含平假名/片假名 → 日文标题"""
    return bool(re.search(r"[\u3040-\u30ff]", t))
```

### 10.2 翻译通道（translate.py）

```python
def ollama(text, model, timeout=60):
    """本机 Ollama 翻译"""
    body = json.dumps({
        "model": model,
        "prompt": PROMPT % text,
        "stream": False,
        "options": {"temperature": 0, "num_predict": 120}
    }).encode()
    req = Request(OLLAMA, data=body, headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=timeout) as r:
        out = json.loads(r.read().decode()).get("response", "")
    return clean(out)

def gtrans(text, timeout=12):
    """Google Translate 免费接口"""
    from urllib.parse import quote
    u = ("https://translate.googleapis.com/translate_a/single?client=gtx&sl=auto&tl=zh-CN"
         "&dt=t&q=" + quote(text))
    try:
        with urlopen(Request(u, headers={"User-Agent": "Mozilla/5.0"}), timeout=timeout) as r:
            d = json.loads(r.read().decode())
        return clean("".join(x[0] for x in d[0] if x[0]))
    except Exception:
        return ""
```

### 10.3 通道选择逻辑（translate.py::main）

```python
for d in docs:
    title = d["title"]
    if is_zh(title):
        d["title_zh"], d["tr"] = title, "原文"
        continue

    # 日文优先 Google；其他语言按 --provider，auto 时 local → gtrans → cloud
    chain = ["gtrans", "cloud", "local"] if is_jp(title) else (
        ["local", "gtrans", "cloud"] if a.provider == "auto" else [a.provider]
    )

    for prov in chain:
        cand = attempt(prov, title)
        if quality_ok(cand, title):
            d["title_zh"], d["tr"] = cand, prov
            break
    else:
        d["title_zh"], d["tr"] = title, "失败"
```

`--provider` 可固定单一通道；`--limit` 用于小批量验证。失败条目沿用原标题，不阻断聚类。
