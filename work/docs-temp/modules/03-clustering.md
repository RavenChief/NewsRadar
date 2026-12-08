# 聚类模块

> 模块：verify_cluster.py
> 最后更新：2026-12-04

---

## 一、模块概述

将当日新闻按“同一事件”聚类，找出多源报道的事件；条数与多源簇数量随当日数据变化。

**产出**：`clusters-hybrid.json`（多源簇 + 单源条目，数量随当日数据变化）

---

## 二、核心逻辑

```python
# 1. 读取 daily-digest-zh.json
# 2. 用 bge-m3 embedding 计算每条新闻的向量
# 3. 相似度召回：向量相似度 > 0.55 的条目进入候选簇
# 4. qwen2.5:7b 二次判定：候选簇里的条目是否真的是同一事件
# 5. 写入 clusters-hybrid.json
```

---

## 三、混合聚类策略

### 3.1 为什么用混合聚类？

纯向量阈值聚类的问题：
- 阈值太高 → 漏掉同事件
- 阈值太低 → 不同事件被聚在一起

混合策略：
1. **bge-m3 召回**：用向量相似度找出候选簇（召回率高）
2. **qwen2.5:7b 判定**：用 LLM 判断候选簇里的是否真的是同一事件（准确率高）

### 3.2 技术参数

| 参数 | 值 | 说明 |
|------|-----|------|
| embedding 模型 | bge-m3 | Ollama 本地模型 |
| 相似度阈值 | 0.55 | 向量相似度 > 0.55 进入候选 |
| 判定模型 | qwen2.5:7b-instruct | Ollama 本地模型 |
| 判定方式 | 逐对判定 | 候选簇里每对条目判定一次 |

---

## 四、关键技术

- **bge-m3**：多语言 embedding 模型，支持中英日文
- **Ollama**：本地模型服务，`localhost:11434`
- **向量相似度**：余弦相似度

**共享实现**：`verify_cluster.py`、`embed_cluster.py` 和 `cluster.py` 的数字提取与并查集来自 `newsradar_core.py`；embedding 与 LLM 判定也通过 `newsradar_core.ollama_embed()` / `ollama_generate()` 构造请求。各脚本仍保留原有阈值、超时和异常回退策略。

---

## 五、聚类结果

历史运行示例（不是固定输出）：

| 簇 | 事件 | 来源数 |
|---|------|--------|
| 1 | 英伟达黄仁勋国会听证 | 3 |
| 2 | 俄罗斯空袭基辅 | 2 |
| 3 | OpenAI-SpaceX 协议 | 2 |
| 4 | 西班牙桑切斯指控 | 2 |
| 5 | 美国 AR-15 禁令 | 2 |

---

## 六、常见问题

| 问题 | 原因 | 解决 |
|---|---|---|
| 同事件没聚在一起 | 向量相似度不够 | 降低阈值 |
| 不同事件聚在一起 | 向量相似度太高 | 提高阈值或加强 LLM 判定 |
| 聚类太慢 | 逐对判定太多 | 减少候选簇大小 |

---

## 七、开发注意事项

1. **调整阈值**：在 `verify_cluster.py` 里修改 `SIMILARITY_THRESHOLD`
2. **调整判定 prompt**：在 `verify_cluster.py` 里修改 LLM 判定逻辑
3. **调试聚类**：用 `--recall` 调整召回阈值，用 `--out` 写入临时文件

---

## 八、具体开发步骤

### 8.1 调整相似度阈值

**步骤**：
1. 确定新的阈值（如 0.6 或 0.5）
2. 在 `verify_cluster.py` 里修改 `SIMILARITY_THRESHOLD`
3. 重新运行聚类

**代码示例**：

```python
# verify_cluster.py
SIMILARITY_THRESHOLD = 0.55  # 当前值

# 调整为 0.6（更严格，减少误判）
SIMILARITY_THRESHOLD = 0.6

# 调整为 0.5（更宽松，增加召回）
SIMILARITY_THRESHOLD = 0.5
```

### 8.2 调整 LLM 判定逻辑

**步骤**：
1. 确定新的判定规则（如要求标题关键词重叠）
2. 在 `verify_cluster.py` 里修改判定 prompt
3. 重新运行聚类

**代码示例**：

```python
# verify_cluster.py
VERIFY_PROMPT = """判断以下两条新闻是否报道同一事件。

新闻 A：{title_a}
新闻 B：{title_b}

要求：
1. 如果两条新闻报道的是同一事件，回答"是"
2. 如果两条新闻报道的是不同事件，回答"否"
3. 如果两条新闻标题关键词重叠度 < 30%，回答"否"
4. 只回答"是"或"否"，不要解释

回答："""
```

### 8.3 调试聚类结果

**步骤**：
1. 查看聚类结果文件 `clusters-hybrid.json`
2. 检查是否有误判（不同事件聚在一起）
3. 检查是否有漏判（同事件没聚在一起）
4. 调整阈值或判定逻辑

**代码示例**：

```bash
# 查看聚类结果
python3 -c "
import json
clusters = json.load(open('clusters-hybrid.json'))
for i, c in enumerate(clusters):
    if len(c.get('sources', [])) > 1:
        print(f'簇 {i}: {c.get(\"title\", \"\")}')
        for t in c.get('titles', []):
            print(f'  - {t.get(\"title\", \"\")} ({t.get(\"source\", \"\")})')
        print()
"
```

---

## 九、核心代码示例

### 9.1 向量召回（verify_cluster.py）

```python
import numpy as np
from sklearn.metrics.pairwise import cosine_similarity

def embed_titles(titles, model="bge-m3"):
    """用 Ollama bge-m3 计算标题向量"""
    vectors = []
    for title in titles:
        result = subprocess.run(
            ["ollama", "run", model, f"embed: {title}"],
            capture_output=True, text=True
        )
        vec = json.loads(result.stdout)
        vectors.append(vec)
    return np.array(vectors)

def recall_clusters(vectors, threshold=0.55):
    """向量相似度召回候选簇"""
    sim_matrix = cosine_similarity(vectors)
    clusters = []
    used = set()
    
    for i in range(len(vectors)):
        if i in used:
            continue
        cluster = [i]
        used.add(i)
        for j in range(i+1, len(vectors)):
            if j in used:
                continue
            if sim_matrix[i][j] > threshold:
                cluster.append(j)
                used.add(j)
        clusters.append(cluster)
    
    return clusters
```

### 9.2 LLM 判定（verify_cluster.py）

```python
def verify_pair(title_a, title_b, model="qwen2.5:7b-instruct"):
    """用 LLM 判定两条新闻是否同一事件"""
    prompt = VERIFY_PROMPT.format(title_a=title_a, title_b=title_b)
    result = subprocess.run(
        ["ollama", "run", model, prompt],
        capture_output=True, text=True
    )
    answer = result.stdout.strip()
    return answer == "是"

def verify_clusters(clusters, titles):
    """对候选簇进行 LLM 二次判定"""
    verified = []
    for cluster in clusters:
        if len(cluster) == 1:
            verified.append(cluster)
            continue
        
        # 逐对判定
        valid = []
        for i in cluster:
            for j in cluster:
                if i < j and verify_pair(titles[i], titles[j]):
                    valid.append((i, j))
        
        # 构建有效簇
        if valid:
            verified.append(list(set([i for pair in valid for i in pair])))
    
    return verified
```
