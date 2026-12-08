# NewsRadar Writing Agent Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `trae-remote-official:superpowers:subagent-driven-development` (recommended) or `trae-remote-official:superpowers:executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 交付一个从选题、真图和证据简报开始，经固定人设写作、去 AI 腔和事实复核，最后由用户批准发布的 NewsRadar 中文评论写作 Agent。

**Architecture:** 一个 Python 主编流水线按阶段调用独立 Skill；每阶段使用新上下文，不读取历史评论稿。`StoryBrief` 是唯一新闻事实输入，固定章程是唯一作者人设与立场来源。Trae 主 Skill 和 CLI 共用同一流水线，发布前必须同时通过程序审校、真图内容确认和用户批准。

**Tech Stack:** Python 3.15 标准库、`unittest`、`urllib`、DeepSeek Chat API、Markdown Skills、现有 `build_daily.py`。当前环境没有 pytest，不新增第三方依赖。项目目录不是 Git 仓库，因此各任务以测试检查点收尾，不初始化 Git、不创建 commit。

**Approved spec:** `docs/superpowers/specs/2026-12-04-news-writing-agent-design.md`

---

## 文件结构

```text
news_writing_agent.py
writing_agent/
├── __init__.py
├── models.py
├── audit.py
├── sources.py
├── images.py
├── deepseek.py
├── pipeline.py
├── store.py
├── publish.py
├── daily.py
├── services.py
├── cli.py
├── charter/author-charter.md
├── references/style-cards.json
└── skills/
    ├── news-writing-agent/SKILL.md
    ├── news-topic-scout/SKILL.md
    ├── news-evidence/SKILL.md
    ├── news-commentary-craft/SKILL.md
    ├── news-humanize/SKILL.md
    ├── huangxi-comedy/SKILL.md
    └── huangxi-logic/SKILL.md
install_writing_skills.py
tests/writing_agent/
├── helpers.py
├── test_models.py
├── test_audit.py
├── test_sources.py
├── test_images.py
├── test_deepseek.py
├── test_pipeline.py
├── test_store.py
├── test_cli.py
├── test_publish.py
├── test_install.py
├── test_regression.py
└── fixtures/regression.json
```

`build_daily.py` 只做三处适配：读取 `NEWS_DATE`、使用评论自带的已审核图片、创建输出目录。`gen_script_deep.py` 保留为 A/B 基线，不重写。

### Task 1: 定义 StoryBrief 数据契约与原子存储

**Files:**
- Create: `writing_agent/models.py`
- Create: `writing_agent/store.py`
- Create: `writing_agent/__init__.py`
- Create: `tests/writing_agent/helpers.py`
- Create: `tests/writing_agent/test_models.py`
- Create: `tests/writing_agent/test_store.py`

- [ ] **Step 1: 写数据契约失败测试**

```python
# tests/writing_agent/helpers.py
import copy

BASE = {
    "topic_id": "t1", "title": "测试新闻", "selection_reason": "与中国读者相关",
    "reader_interest": "影响采购", "china_relevance": "涉及中国市场",
    "source_catalog": [{"id":"S1", "source":"测试媒体", "title":"测试新闻", "url":"https://example.com/a"}],
    "image": {"url": "https://example.com/a.jpg", "source_url": "https://example.com/a",
              "local_path": "images/t1.jpg", "verified": True,
              "visual_verified": True, "description": "新闻现场"},
    "facts": [{"text": "公司发布公告", "source_ids": ["S1"], "status": "official"}],
    "allegations": [], "current_state": "已公告", "actors": [],
    "reader_impact": "等待实施细节", "unknowns": ["具体价格"],
    "observation_signals": ["正式文件"],
    "scenarios": {"best": {"outcome": "顺利实施", "triggers": ["文件落地"]},
                  "worst": {"outcome": "延期", "triggers": ["文件未发布"]}},
    "humor_candidates": []
}

def valid_brief():
    return copy.deepcopy(BASE)
```

```python
# tests/writing_agent/test_models.py
import unittest
from helpers import valid_brief
from writing_agent.models import validate_brief

class BriefTests(unittest.TestCase):
    def test_valid_brief(self):
        self.assertEqual(validate_brief(valid_brief()), [])

    def test_corroborated_needs_two_sources(self):
        brief = valid_brief()
        brief["facts"][0]["status"] = "corroborated"
        self.assertIn("corroborated 需要两个独立来源", validate_brief(brief))

    def test_image_requires_actual_content_review(self):
        brief = valid_brief()
        brief["image"]["visual_verified"] = False
        self.assertIn("图片实际内容未确认", validate_brief(brief))

    def test_allegation_requires_attribution(self):
        brief = valid_brief()
        brief["allegations"] = [{"text": "议员提出指控", "attribution": "", "source_ids": ["S1"]}]
        self.assertIn("指控缺少归属", validate_brief(brief))
```

- [ ] **Step 2: 运行并确认失败**

Run: `PYTHONPATH=.:tests/writing_agent python3 -m unittest tests/writing_agent/test_models.py -v`
Expected: FAIL，提示找不到 `writing_agent.models`。

- [ ] **Step 3: 实现最小校验**

```python
# writing_agent/models.py
REQUIRED = ("topic_id", "title", "selection_reason", "reader_interest", "china_relevance",
            "image", "facts", "allegations", "current_state", "actors", "reader_impact",
            "unknowns", "observation_signals", "scenarios", "humor_candidates", "source_catalog")
STATUSES = {"reported", "official", "corroborated"}

def validate_brief(brief):
    errors = [f"缺少字段 {key}" for key in REQUIRED if key not in brief]
    if errors:
        return errors
    catalog = {item.get("id"): item for item in brief["source_catalog"]}
    if not catalog: errors.append("来源目录为空")
    image = brief["image"]
    if not image.get("verified"):
        errors.append("图片未通过下载和格式校验")
    if not image.get("visual_verified"):
        errors.append("图片实际内容未确认")
    if not image.get("description"):
        errors.append("图片缺少内容描述")
    for fact in brief["facts"]:
        if fact.get("status") not in STATUSES:
            errors.append("事实状态无效")
        if not fact.get("source_ids"):
            errors.append("事实缺少来源")
        if any(source_id not in catalog for source_id in fact.get("source_ids", [])):
            errors.append("事实引用了不存在的来源编号")
        if fact.get("status") == "corroborated":
            outlets = {catalog[source_id].get("source") for source_id in fact.get("source_ids", []) if source_id in catalog}
            if len(outlets) < 2: errors.append("corroborated 需要两个独立来源")
    for allegation in brief["allegations"]:
        if not allegation.get("attribution"):
            errors.append("指控缺少归属")
        if not allegation.get("source_ids"):
            errors.append("指控缺少来源")
        if any(source_id not in catalog for source_id in allegation.get("source_ids", [])):
            errors.append("指控引用了不存在的来源编号")
    for name in ("best", "worst"):
        scenario = brief["scenarios"].get(name, {})
        if not scenario.get("outcome") or not scenario.get("triggers"):
            errors.append(f"{name} 情景缺少结果或触发条件")
    return errors
```

```python
# writing_agent/store.py
import json, os
from pathlib import Path

def write_json_atomic(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)

def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))
```

`writing_agent/__init__.py` 只写模块文档字符串，不导入子模块，避免测试循环依赖。

- [ ] **Step 4: 为原子写入补测试并运行**

```python
# tests/writing_agent/test_store.py
import json, tempfile, unittest
from pathlib import Path
from writing_agent.store import write_json_atomic

class StoreTests(unittest.TestCase):
    def test_atomic_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "out" / "draft.json"
            write_json_atomic(path, {"ok": True})
            self.assertEqual(json.loads(path.read_text()), {"ok": True})
            self.assertFalse(path.with_suffix(".json.tmp").exists())
```

Run: `PYTHONPATH=.:tests/writing_agent python3 -m unittest discover -s tests/writing_agent -p 'test_*.py' -v`
Expected: 已创建的测试全部 PASS。

### Task 2: 实现固定章程检查和 AI 腔扫描

**Files:**
- Create: `writing_agent/charter/author-charter.md`
- Create: `writing_agent/audit.py`
- Create: `tests/writing_agent/test_audit.py`

- [ ] **Step 1: 写用户指出的原句回归测试**

```python
import unittest
from writing_agent.audit import audit_text

class AuditTests(unittest.TestCase):
    def test_catches_mechanical_callback_and_parallelism(self):
        text = "回到那个发货的仓库画面。卡车开走的时候，单号是实的，截止日期是实的，谁在抢窗口也是实的。"
        rules = {issue["rule"] for issue in audit_text(text)}
        self.assertIn("mechanical_callback", rules)
        self.assertIn("parallel_is_real", rules)

    def test_catches_fabricated_persona(self):
        rules = {issue["rule"] for issue in audit_text("我采访过这位CEO，作为一名记者，我很熟悉他。")}
        self.assertIn("fabricated_persona", rules)

    def test_plain_fact_passes(self):
        self.assertEqual(audit_text("禁令生效前，合规团队仍在给中国客户发货。"), [])
```

- [ ] **Step 2: 确认测试失败**

Run: `PYTHONPATH=.:tests/writing_agent python3 -m unittest tests/writing_agent/test_audit.py -v`
Expected: FAIL，提示找不到 `writing_agent.audit`。

- [ ] **Step 3: 实现可解释扫描**

```python
# writing_agent/audit.py
import re

PHRASES = {
    "回到那个": "mechanical_callback",
    "画面不难想象": "mechanical_callback",
    "值得读两遍": "editorial_cliche",
    "值得逐字读": "editorial_cliche",
    "对普通读者来说": "reader_lecture",
    "对中国普通读者来说": "reader_lecture",
    "观察价值": "abstract_summary",
    "读者要做的是": "reader_lecture",
    "本质上": "abstract_summary",
}
PERSONA = ("我采访过", "我认识这位", "作为一名记者", "作为一位记者")

def audit_text(text):
    issues = []
    for phrase, rule in PHRASES.items():
        if phrase in text:
            issues.append({"rule": rule, "evidence": phrase})
    if len(re.findall(r"是实的", text)) >= 3:
        issues.append({"rule": "parallel_is_real", "evidence": "三次以上‘是实的’"})
    if any(phrase in text for phrase in PERSONA):
        issues.append({"rule": "fabricated_persona", "evidence": "虚构身份或经历"})
    if "[停]" in text:
        issues.append({"rule": "stage_direction", "evidence": "[停]"})
    return issues
```

- [ ] **Step 4: 写固定章程并运行测试**

`author-charter.md` 必须完整复制规格第 5 节的固定语气、固定立场、固定评论责任，并额外写明：

```markdown
# 变更控制

本文件具有版本号。任何模型调用不得修改本文件。只有用户明确批准后，编辑者才能提升版本号。
每次成稿记录本章节的 SHA-256；同一批文章的哈希必须一致。
```

Run: `PYTHONPATH=.:tests/writing_agent python3 -m unittest tests/writing_agent/test_audit.py -v`
Expected: 3 个测试 PASS。

### Task 3: 建立新闻质量门槛与候选转换

**Files:**
- Create: `writing_agent/sources.py`
- Create: `tests/writing_agent/test_sources.py`

- [ ] **Step 1: 写导航正文和正常正文测试**

```python
import unittest
from writing_agent.sources import source_quality_errors, cluster_to_item

class SourceTests(unittest.TestCase):
    def test_navigation_only_is_rejected(self):
        item = {"body": "Subscribe to read. Enable JavaScript. Sign in. Share this article. " * 20}
        self.assertIn("正文像网页导航", source_quality_errors(item))

    def test_short_body_is_rejected(self):
        self.assertIn("正文不足", source_quality_errors({"body": "短消息"}))

    def test_cluster_keeps_all_sources(self):
        cluster = {"titles": [{"title": "A", "body": "正文" * 300, "source": "甲"},
                              {"title": "B", "body": "补充" * 300, "source": "乙"}],
                   "sources": ["甲", "乙"]}
        item = cluster_to_item(cluster)
        self.assertEqual(item["sources"], ["甲", "乙"])
        self.assertIn("补充", item["body"])
```

- [ ] **Step 2: 确认失败并实现**

Run: `PYTHONPATH=. python3 -m unittest tests/writing_agent/test_sources.py -v`
Expected: FAIL，模块不存在。

```python
# writing_agent/sources.py
import hashlib, re
NOISE = ("Subscribe to read", "Enable JavaScript", "Sign in", "Share this article")

def source_quality_errors(item):
    body = re.sub(r"\s+", " ", item.get("body") or "").strip()
    errors = []
    if len(body) < 500:
        errors.append("正文不足")
    if sum(body.count(marker) for marker in NOISE) >= 3:
        errors.append("正文像网页导航")
    return errors

def cluster_to_item(cluster):
    titles = cluster.get("titles", [])
    first = titles[0] if titles else {}
    title = first.get("title_zh") or first.get("title", "")
    topic_id = cluster.get("topic_id") or hashlib.sha1(title.encode("utf-8")).hexdigest()[:12]
    return {
        "topic_id": topic_id, "title": title, "title_zh": first.get("title_zh", ""),
        "summary_zh": first.get("summary_zh", ""), "source": first.get("source", ""),
        "sources": cluster.get("sources") or [first.get("source", "")],
        "body": "\n\n".join(t.get("body") or "" for t in titles),
        "titles": titles, "cluster": cluster,
    }
```

- [ ] **Step 3: 运行测试并记录检查点**

Run: `PYTHONPATH=. python3 -m unittest tests/writing_agent/test_sources.py -v`
Expected: 3 个测试 PASS。排序继续复用 `gen_script_deep.pick_interesting_topics`，但任何候选必须先过本任务质量门槛，再进入图片门槛。

### Task 4: 实现真图下载、格式校验和人工内容确认

**Files:**
- Create: `writing_agent/images.py`
- Create: `tests/writing_agent/test_images.py`

- [ ] **Step 1: 写图片格式和 og:image 提取测试**

```python
import unittest
from writing_agent.images import extract_og_image, validate_image_bytes, apply_visual_review

class ImageTests(unittest.TestCase):
    def test_extracts_relative_og_image(self):
        html = '<meta property="og:image" content="/a.jpg">'
        self.assertEqual(extract_og_image(html, "https://example.com/news/1"),
                         "https://example.com/a.jpg")

    def test_rejects_html_disguised_as_image(self):
        self.assertEqual(validate_image_bytes(b"<html>not image</html>"), None)

    def test_visual_review_is_explicit(self):
        record = {"verified": True, "visual_verified": False}
        apply_visual_review(record, True, "黄仁勋在听证会现场")
        self.assertTrue(record["visual_verified"])
```

- [ ] **Step 2: 确认失败并实现图片工具**

Run: `PYTHONPATH=. python3 -m unittest tests/writing_agent/test_images.py -v`
Expected: FAIL，模块不存在。

```python
# writing_agent/images.py
import mimetypes, re
from pathlib import Path
from urllib.parse import urljoin
from urllib.request import Request, urlopen

def extract_og_image(html, base_url):
    match = re.search(r'<meta[^>]+(?:property|name)=["\']og:image["\'][^>]+content=["\']([^"\']+)', html, re.I)
    if not match:
        match = re.search(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\']og:image["\']', html, re.I)
    return urljoin(base_url, match.group(1)) if match else None

def validate_image_bytes(data):
    if data.startswith(b"\xff\xd8\xff"): return ".jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"): return ".png"
    if data.startswith((b"GIF87a", b"GIF89a")): return ".gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP": return ".webp"
    return None

def download_real_image(article_url, destination):
    req = Request(article_url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.google.com/"})
    with urlopen(req, timeout=30) as response:
        html = response.read().decode("utf-8", errors="ignore")
    image_url = extract_og_image(html, article_url)
    if not image_url:
        raise ValueError("没有 og:image")
    with urlopen(Request(image_url, headers={"User-Agent": "Mozilla/5.0"}), timeout=30) as response:
        data = response.read(10_000_001)
    if len(data) > 10_000_000:
        raise ValueError("图片超过 10MB")
    extension = validate_image_bytes(data)
    if not extension:
        raise ValueError("下载结果不是图片")
    path = Path(destination).with_suffix(extension)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return {"url": image_url, "source_url": article_url, "local_path": str(path),
            "verified": True, "visual_verified": False, "description": ""}

def apply_visual_review(record, approved, description):
    if approved and not description.strip():
        raise ValueError("通过图片审核必须填写实际内容")
    record["visual_verified"] = bool(approved)
    record["description"] = description.strip()
    return record
```

- [ ] **Step 3: 验证人工内容门槛**

Run: `PYTHONPATH=. python3 -m unittest tests/writing_agent/test_images.py -v`
Expected: 3 个测试 PASS。

非交互 CLI 在缺少图片内容决定时写出 `image-review.json` 并以退出码 2 停止；Trae 使用 Read 查看本地图片后写入决定；交互终端使用 `open <local_path>` 并询问 `y/N`。没有 `visual_verified=true` 的候选不能进入写作。

### Task 5: 建立五个新 Skill、样本卡和固定章程

**Files:**
- Create: `writing_agent/skills/news-writing-agent/SKILL.md`
- Create: `writing_agent/skills/news-topic-scout/SKILL.md`
- Create: `writing_agent/skills/news-evidence/SKILL.md`
- Create: `writing_agent/skills/news-commentary-craft/SKILL.md`
- Create: `writing_agent/skills/news-humanize/SKILL.md`
- Create: `writing_agent/references/style-cards.json`

- [ ] **Step 1: 写五个 Skill 的完整职责边界**

每个文件使用 `name`、`description` frontmatter。正文分别完整落实以下接口，禁止互相兼任：

```markdown
# news-topic-scout
输入：候选新闻及质量检查结果。
输出：selection_reason、reader_interest、china_relevance。
规则：只评估选题；不得写正文；不得把来源是否“主流媒体”当作真图证明；无中国读者关系时给出 reject。

# news-evidence
brief 模式输出 StoryBrief 的事实、指控、当前状态、相关方、未知项。
audit 模式输出 {"pass": true, "issues": []}；失败时 issues 每项包含 sentence、reason、source_ids。
事实状态只能是 reported、official、corroborated；指控必须带 attribution；不知道就放入 unknowns。
标题不得超出正文证据；超出时保留媒体归属，并把未证明部分列入 unknowns。

# news-commentary-craft
design 模式只输出核心矛盾、读者影响、观察信号、最好/最坏情景和候选幽默点的 JSON。
draft 模式只根据 StoryBrief 与 author-charter 写作，不读取旧稿，不增加事实，不写无关新闻。
灾难、受害者和弱势群体主题的 humor_candidates 必须为空，不强行幽默。
revise 模式执行用户意见，但用户意见也不能覆盖事实归属和固定立场。

# news-humanize
输入为草稿和 audit issues，输出仅为修改后的正文。
只能删改表达，不得增加数字、人名、引语、场景、预测、类比或新论点。
不强制 callback，不输出 [停]，不为篇幅补话。

# news-writing-agent
负责 run、revise、publish 调度；每阶段使用独立上下文；每阶段最多返工一次。
发布必须检查 visual_verified、审校通过和用户明确批准。
当 run 返回 2 时，读取 image-review.json，使用 Read 逐张查看本地图片；不得只看 alt 或文件名。
将每个 topic_id 的 approved 和实际内容 description 写入决定 JSON，再用 run --image-decisions 续跑。
revise 必须传用户指定的 1 起始评论序号 --index；publish 只能在用户明确说确认发布后执行。
```

- [ ] **Step 2: 写入五篇样本注释卡**

`style-cards.json` 使用数组，每项包含 `author/title/url/accessed/observed/do_not_copy`。写入规格第 8.1 节的五个 URL；`observed` 只记录规格表中的机制；`do_not_copy` 明确“不得复制原句、身份和经历”，半佛大疆样本额外记录“谐音梗不迁移”。`accessed` 统一为 `2026-12-04`。

- [ ] **Step 3: 静态检查**

Run: `PYTHONPATH=. python3 -c 'import json, pathlib; json.load(open("writing_agent/references/style-cards.json")); files=list(pathlib.Path("writing_agent/skills").glob("*/SKILL.md")); assert len(files)==5; assert all("description:" in f.read_text() for f in files); print("5 skills + style cards PASS")'`
Expected: `5 skills + style cards PASS`。

### Task 6: 实现 DeepSeek JSON 客户端与 Skill 加载器

**Files:**
- Create: `writing_agent/deepseek.py`
- Create: `tests/writing_agent/test_deepseek.py`

- [ ] **Step 1: 写 JSON 重试和 Skill 路径测试**

```python
import tempfile, unittest
from pathlib import Path
from writing_agent.deepseek import DeepSeekClient, SkillLoader

class FakeClient(DeepSeekClient):
    def __init__(self, answers): self.answers = iter(answers); self.calls = 0
    def call(self, system, user):
        self.calls += 1
        return next(self.answers)

class ClientTests(unittest.TestCase):
    def test_json_retries_once(self):
        client = FakeClient(["不是JSON", '{"pass": true, "issues": []}'])
        self.assertTrue(client.call_json("s", "u")["pass"])
        self.assertEqual(client.calls, 2)

    def test_loader_rejects_unknown_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            loader = SkillLoader(tmp)
            with self.assertRaises(FileNotFoundError): loader.load("missing")
```

- [ ] **Step 2: 确认失败并实现**

Run: `PYTHONPATH=. python3 -m unittest tests/writing_agent/test_deepseek.py -v`
Expected: FAIL，模块不存在。

```python
# writing_agent/deepseek.py
import json, os, re, time
from pathlib import Path
from urllib.request import Request, urlopen

class DeepSeekClient:
    def __init__(self, model="deepseek-chat"):
        self.model = model
        self.url = "https://api.deepseek.com/v1/chat/completions"

    def call(self, system, user):
        key = os.environ.get("DEEPSEEK_API_KEY")
        if not key:
            from gen_script_deep import DEEPSEEK_KEY
            key = DEEPSEEK_KEY
        payload = json.dumps({"model": self.model, "temperature": 0.7, "max_tokens": 3000,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}).encode()
        request = Request(self.url, data=payload, headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
        with urlopen(request, timeout=150) as response:
            data = json.loads(response.read().decode())
        return data["choices"][0]["message"]["content"].strip()

    def call_json(self, system, user):
        answer = self.call(system, user)
        for attempt in range(2):
            try:
                cleaned = answer.strip()
                fence = chr(96) * 3
                if cleaned.startswith(fence): cleaned = cleaned.split("\n", 1)[1]
                if cleaned.endswith(fence): cleaned = cleaned[:-3].strip()
                value = json.loads(cleaned)
                if not isinstance(value, dict): raise ValueError("JSON 顶层必须是对象")
                return value
            except (json.JSONDecodeError, ValueError) as error:
                if attempt == 1: raise ValueError(f"模型未返回有效 JSON: {error}")
                answer = self.call(system, "上次输出不是有效 JSON 对象。只返回 JSON。\n" + user)

class SkillLoader:
    def __init__(self, root="writing_agent/skills"):
        self.root = Path(root)

    def load(self, name):
        if not re.fullmatch(r"[a-z0-9-]+", name): raise ValueError("Skill 名称无效")
        path = self.root / name / "SKILL.md"
        if not path.is_file(): raise FileNotFoundError(path)
        return path.read_text(encoding="utf-8")
```

- [ ] **Step 3: 运行测试**

Run: `PYTHONPATH=. python3 -m unittest tests/writing_agent/test_deepseek.py -v`
Expected: 2 个测试 PASS。日志不得打印 API key。

### Task 7: 实现隔离阶段流水线和一次返工上限

**Files:**
- Create: `writing_agent/pipeline.py`
- Create: `tests/writing_agent/test_pipeline.py`

- [ ] **Step 1: 写阶段顺序、旧稿隔离和返工失败测试**

使用以下不访问网络的 FakeClient。`valid_brief()` 来自 Task 1；每个答案深拷贝，防止 Pipeline 修改后续断言使用的对象。

```python
import copy, json, unittest
from helpers import valid_brief
from writing_agent.pipeline import Pipeline, RejectedTopic

class Skills:
    def load(self, name): return name

class FakeClient:
    def __init__(self, json_answers, text_answers=None):
        self.json_answers = iter(copy.deepcopy(json_answers))
        self.text_answers = iter(text_answers or ["禁令生效前，合规团队仍在发货。"] * 3)
        self.json_skills, self.text_prompts, self.all_user_prompts = [], [], []

    def call_json(self, system, user):
        self.json_skills.append(system)
        self.all_user_prompts.append(user)
        return next(self.json_answers)

    def call(self, system, user):
        self.text_prompts.append(user)
        self.all_user_prompts.append(user)
        return next(self.text_answers)

def answers():
    return [
        {"decision": "pass", "selection_reason": "相关", "reader_interest": "采购", "china_relevance": "中国市场"},
        valid_brief(), {}, {"pass": True, "issues": []}, {"pass": True, "issues": []}
    ]

class PipelineTests(unittest.TestCase):
    def test_stage_order_and_no_old_draft(self):
        client = FakeClient(answers())
        pipeline = Pipeline(client, Skills(), "固定章程")
        candidate = {"topic_id": "t1", "title": "测试新闻", "sources": ["S1"], "body": "正文", "titles": [{"source": "测试媒体", "title": "测试新闻", "url": "https://example.com/a"}]}
        record, audit = pipeline.write_one(candidate, valid_brief()["image"])
        self.assertEqual(client.json_skills[:3], ["news-topic-scout", "news-evidence", "news-commentary-craft"])
        self.assertNotIn("script-v16", "\n".join(client.all_user_prompts))
        self.assertTrue(record["image"]["visual_verified"])
        self.assertEqual(audit["charter_sha256"], pipeline.charter_hash)

    def test_only_one_revision(self):
        failing = answers()[:3] + [{"pass": False, "issues": [{"sentence": "无来源"}]},
                                   {"pass": False, "issues": [{"sentence": "仍无来源"}]}]
        client = FakeClient(failing)
        pipeline = Pipeline(client, Skills(), "固定章程")
        candidate = {"topic_id": "t1", "title": "测试新闻", "sources": ["S1"], "body": "正文", "titles": [{"source": "测试媒体", "title": "测试新闻", "url": "https://example.com/a"}]}
        with self.assertRaises(RejectedTopic):
            pipeline.write_one(candidate, valid_brief()["image"])
        self.assertEqual(len(client.text_prompts), 3)
```

- [ ] **Step 2: 确认失败并实现 Pipeline**

Run: `PYTHONPATH=.:tests/writing_agent python3 -m unittest tests/writing_agent/test_pipeline.py -v`
Expected: FAIL，模块不存在。

```python
# writing_agent/pipeline.py
import hashlib, json
from writing_agent.audit import audit_text
from writing_agent.models import validate_brief

class RejectedTopic(Exception): pass

class Pipeline:
    def __init__(self, client, skills, charter):
        self.client, self.skills, self.charter = client, skills, charter
        self.charter_hash = hashlib.sha256(charter.encode()).hexdigest()

    def _json(self, skill, payload):
        return self.client.call_json(self.skills.load(skill), json.dumps(payload, ensure_ascii=False))

    def write_one(self, candidate, image):
        packet = {"candidate": candidate, "charter": self.charter}
        selection = self._json("news-topic-scout", packet)
        if selection.get("decision") == "reject": raise RejectedTopic(selection.get("reason", "选题不通过"))
        brief = self._json("news-evidence", {"mode": "brief", **packet})
        brief["image"] = image
        brief["topic_id"] = candidate["topic_id"]
        brief["source_catalog"] = [{"id": f"S{i}", "source": t.get("source", ""),
            "title": t.get("title_zh") or t.get("title", ""), "url": t.get("url", "")}
            for i, t in enumerate(candidate.get("titles", []), 1)]
        brief.update({k: selection[k] for k in ("selection_reason", "reader_interest", "china_relevance")})
        design = self._json("news-commentary-craft", {"mode": "design", "brief": brief, "charter": self.charter})
        for key in ("reader_impact", "observation_signals", "scenarios", "humor_candidates", "core_conflict"):
            if key in design: brief[key] = design[key]
        errors = validate_brief(brief)
        if errors: raise RejectedTopic("证据简报或评论设计不完整: " + "; ".join(errors))
        draft = self.client.call(self.skills.load("news-commentary-craft"),
            json.dumps({"mode": "draft", "brief": brief, "charter": self.charter}, ensure_ascii=False))
        draft = self.client.call(self.skills.load("news-humanize"),
            json.dumps({"draft": draft, "issues": audit_text(draft), "charter": self.charter}, ensure_ascii=False))
        for attempt in range(2):
            factual = self._json("news-evidence", {"mode": "audit", "draft": draft, "brief": brief})
            style = audit_text(draft)
            if factual.get("pass") and not style: break
            if attempt == 1: raise RejectedTopic("一轮返工后仍未通过事实或风格审校")
            draft = self.client.call(self.skills.load("news-humanize"),
                json.dumps({"draft": draft, "issues": factual.get("issues", []) + style}, ensure_ascii=False))
        review = self._json("news-writing-agent", {"mode": "review", "draft": draft, "brief": brief, "charter": self.charter})
        if not review.get("pass"): raise RejectedTopic("主编审校未通过")
        return {"topic_id": brief["topic_id"], "title": brief["title"], "sources": candidate["sources"], "script": draft,
                "word_count": len(draft), "image": image}, {"brief": brief, "factual": factual,
                "style_issues": style, "review": review, "charter_sha256": self.charter_hash}
```

- [ ] **Step 3: 运行测试并检查固定章程哈希**

Run: `PYTHONPATH=.:tests/writing_agent python3 -m unittest tests/writing_agent/test_pipeline.py -v`
Expected: 阶段顺序、图片状态、旧稿隔离、一次返工上限和失败路径全部 PASS；同一批记录的 `charter_sha256` 相同。

### Task 8: 实现 run、revise 和可续跑输出

**Files:**
- Create: `writing_agent/cli.py`
- Create: `writing_agent/services.py`
- Create: `news_writing_agent.py`
- Create: `tests/writing_agent/test_cli.py`

- [ ] **Step 1: 写未审核图片停止和续跑测试**

```python
import json, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from helpers import valid_brief
from writing_agent.services import AgentServices

class FakePipeline:
    def __init__(self): self.calls = 0
    def write_one(self, candidate, image):
        self.calls += 1
        record = {"topic_id": candidate["topic_id"], "title": candidate["title"],
                  "sources": candidate["sources"], "script": "团队仍在发货。", "image": image}
        brief = valid_brief(); brief["topic_id"] = candidate["topic_id"]
        return record, {"brief": brief, "factual": {"pass": True}, "review": {"pass": True}}

class CLITests(unittest.TestCase):
    def test_image_review_then_resume_without_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp, patch("sys.stdin.isatty", return_value=False):
            root = Path(tmp)
            cluster = {"topic_id":"t1", "sources":["S1"], "titles":[{"title":"测试新闻",
                       "body":"正文"*300, "source":"S1", "url":"https://example.com/a"}]}
            (root / "clusters-hybrid-diff.json").write_text(json.dumps([cluster]))
            image_file = root / "a.jpg"; image_file.write_bytes(b"\xff\xd8\xff\xe0")
            def download(url, destination):
                return {"url":url, "source_url":url, "local_path":str(image_file),
                        "verified":True, "visual_verified":False, "description":""}
            pipeline = FakePipeline()
            services = AgentServices(root, pipeline, lambda items, top_n: items, download)
            args = SimpleNamespace(date="2026-12-04", limit=1, image_decisions=None)
            self.assertEqual(services.run(args), 2)
            out = root / "writing-output" / "2026-12-04"
            self.assertTrue((out / "image-review.json").exists())
            self.assertFalse((out / "draft.json").exists())
            decisions = root / "decisions.json"
            decisions.write_text('{"t1":{"approved":true,"description":"新闻现场"}}')
            args.image_decisions = str(decisions)
            self.assertEqual(services.run(args), 0)
            for name in ("draft.md", "draft.json", "audit.json", "rejected.json"):
                self.assertTrue((out / name).exists())
            self.assertEqual(pipeline.calls, 1)
            self.assertEqual(services.run(args), 0)
            self.assertEqual(pipeline.calls, 1)
```

第一个 `run` 必须返回 2 并只创建图片审核任务；写入实际内容决定后返回 0 并生成四个结果；第三次运行不重复调用 FakePipeline。

- [ ] **Step 2: 实现 CLI 参数和输出**

```python
# news_writing_agent.py
from writing_agent.cli import main
if __name__ == "__main__":
    raise SystemExit(main())
```

```python
# writing_agent/cli.py
import argparse

def build_parser():
    parser = argparse.ArgumentParser(prog="news-writing-agent")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run")
    run.add_argument("--date", required=True)
    run.add_argument("--limit", type=int, default=3)
    run.add_argument("--image-decisions")
    revise = sub.add_parser("revise")
    revise.add_argument("--draft", required=True)
    revise.add_argument("--index", type=int, required=True)
    revise.add_argument("--note", required=True)
    publish = sub.add_parser("publish")
    publish.add_argument("--draft", required=True)
    publish.add_argument("--approved-by-user", action="store_true")
    return parser

def main(argv=None, services=None):
    args = build_parser().parse_args(argv)
    if services is None:
        from writing_agent.services import AgentServices
        services = AgentServices.default()
    if args.command == "run": return services.run(args)
    if args.command == "revise": return services.revise(args)
    return services.publish(args)
```

新增 `writing_agent/services.py`。生产实现如下；测试通过构造函数注入 FakePipeline、固定候选和本地下载器。

```python
import json, subprocess, sys
from pathlib import Path
from writing_agent.store import read_json, write_json_atomic
from writing_agent.sources import cluster_to_item, source_quality_errors
from writing_agent.images import download_real_image, apply_visual_review
from writing_agent.pipeline import Pipeline, RejectedTopic
from writing_agent.deepseek import DeepSeekClient, SkillLoader

class AgentServices:
    def __init__(self, root, pipeline, picker, downloader=download_real_image):
        self.root, self.pipeline, self.picker, self.downloader = Path(root), pipeline, picker, downloader

    @classmethod
    def default(cls):
        from gen_script_deep import pick_interesting_topics
        charter = Path("writing_agent/charter/author-charter.md").read_text(encoding="utf-8")
        pipeline = Pipeline(DeepSeekClient(), SkillLoader(), charter)
        return cls(Path("."), pipeline, pick_interesting_topics)

    def _save(self, out, records, audits, rejects):
        write_json_atomic(out / "draft.json", records)
        write_json_atomic(out / "rejected.json", rejects)
        write_json_atomic(out / "audit.json", audits)
        lines = []
        for index, record in enumerate(records, 1):
            lines.extend([f"## {index}. {record['title']}", "", record["script"], ""])
        (out / "draft.md").write_text("\n".join(lines), encoding="utf-8")

    def _decision(self, image):
        if not sys.stdin.isatty(): return None
        subprocess.run(["open", image["local_path"]], check=False)
        approved = input("图片与主题直接相关？[y/N] ").strip().lower() == "y"
        description = input("图片实际内容：").strip() if approved else ""
        return {"approved": approved, "description": description}

    def run(self, args):
        out = self.root / "writing-output" / args.date
        out.mkdir(parents=True, exist_ok=True)
        records = read_json(out / "draft.json") if (out / "draft.json").exists() else []
        audits = read_json(out / "audit.json") if (out / "audit.json").exists() else {"all_passed": False, "items": {}}
        rejects = read_json(out / "rejected.json") if (out / "rejected.json").exists() else []
        done = {r.get("topic_id") for r in records} | {r.get("topic_id") for r in rejects}
        decisions = read_json(args.image_decisions) if args.image_decisions else {}
        review_path = out / "image-review.json"
        reviews = read_json(review_path) if review_path.exists() else {}
        clusters = read_json(self.root / "clusters-hybrid-diff.json")
        candidates = self.picker([cluster_to_item(c) for c in clusters if c.get("titles")], top_n=30)
        pending = False
        for candidate in candidates:
            topic_id = candidate["topic_id"]
            if len(records) >= args.limit: break
            if topic_id in done: continue
            quality = source_quality_errors(candidate)
            if quality:
                rejects.append({"topic_id": topic_id, "title": candidate["title"], "reasons": quality})
                self._save(out, records, audits, rejects)
                continue
            try:
                if topic_id not in reviews:
                    article_url = candidate["titles"][0]["url"]
                    reviews[topic_id] = self.downloader(article_url, out / "images" / topic_id)
                decision = decisions.get(topic_id) or self._decision(reviews[topic_id])
                if decision is None:
                    pending = True
                    continue
                image = apply_visual_review(reviews[topic_id], decision["approved"], decision["description"])
                if not image["visual_verified"]:
                    raise RejectedTopic("真图内容未通过")
                record, audit = self.pipeline.write_one(candidate, image)
                records.append(record)
                audits["items"][topic_id] = audit
                audits["all_passed"] = all(a["factual"]["pass"] and a["review"]["pass"] and not a.get("style_issues", []) for a in audits["items"].values())
                self._save(out, records, audits, rejects)
            except RejectedTopic as error:
                rejects.append({"topic_id": topic_id, "title": candidate["title"], "reasons": [str(error)]})
                self._save(out, records, audits, rejects)
            except (ValueError, OSError) as error:
                rejects.append({"topic_id": topic_id, "title": candidate["title"], "reasons": [str(error)]})
                self._save(out, records, audits, rejects)
            except Exception:
                self._save(out, records, audits, rejects)
                raise
        write_json_atomic(review_path, reviews)
        return 2 if pending else 0

    def revise(self, args):
        draft = Path(args.draft)
        records = read_json(draft / "draft.json")
        audits = read_json(draft / "audit.json")
        index = args.index - 1
        if index not in range(len(records)): raise IndexError("评论序号不存在")
        record = records[index]
        record, audit = self.pipeline.revise_one(record, audits["items"][record["topic_id"]], args.note)
        records[index] = record
        audits["items"][record["topic_id"]] = audit
        audits["all_passed"] = all(a["factual"]["pass"] and a["review"]["pass"] and not a.get("style_issues", []) for a in audits["items"].values())
        audits["approved_by_user"] = False
        rejects = read_json(draft / "rejected.json")
        self._save(draft, records, audits, rejects)
        return 0
```

把以下方法加入 Task 7 的 `Pipeline` 类；它复用同一证据简报，修订后重新审校，不读取旧版本评论。

```python
    def revise_one(self, record, prior_audit, note):
        brief = prior_audit["brief"]
        draft = self.client.call(self.skills.load("news-commentary-craft"),
            json.dumps({"mode": "revise", "draft": record["script"], "note": note,
                        "brief": brief, "charter": self.charter}, ensure_ascii=False))
        draft = self.client.call(self.skills.load("news-humanize"),
            json.dumps({"draft": draft, "issues": audit_text(draft)}, ensure_ascii=False))
        for attempt in range(2):
            factual = self._json("news-evidence", {"mode": "audit", "draft": draft, "brief": brief})
            style = audit_text(draft)
            if factual.get("pass") and not style: break
            if attempt == 1: raise RejectedTopic("修订后仍未通过审校")
            draft = self.client.call(self.skills.load("news-humanize"),
                json.dumps({"draft": draft, "issues": factual.get("issues", []) + style}, ensure_ascii=False))
        review = self._json("news-writing-agent", {"mode": "review", "draft": draft, "brief": brief, "charter": self.charter})
        if not review.get("pass"): raise RejectedTopic("修订后的主编审校未通过")
        record["script"], record["word_count"] = draft, len(draft)
        return record, {"brief": brief, "factual": factual, "style_issues": style,
                        "review": review, "charter_sha256": self.charter_hash}
```

`run` 每完成或淘汰一条就原子保存，因此 API 异常续跑不会重复已完成候选。`revise --index` 使用 1 开始的评论序号，只修改该条并清除本批用户批准状态。

- [ ] **Step 3: 运行 CLI 测试**

Run: `PYTHONPATH=.:tests/writing_agent python3 -m unittest tests/writing_agent/test_cli.py -v`
Expected: 首次返回 2、无草稿；审核后四文件齐全；续跑不重复调用；`revise` 后重新进入待批准状态。

### Task 9: 实现人工发布、失败回滚和日报真图适配

**Files:**
- Create: `writing_agent/publish.py`
- Create: `writing_agent/daily.py`
- Modify: `build_daily.py:1-12,181-197,219-224,470,674-677`
- Create: `tests/writing_agent/test_publish.py`

- [ ] **Step 1: 写发布拒绝和失败回滚测试**

```python
import json, tempfile, unittest
from pathlib import Path
from writing_agent.publish import publish

class PublishTests(unittest.TestCase):
    def test_requires_user_approval(self):
        with self.assertRaises(PermissionError): publish(Path("unused"), False, None)

    def test_failed_builder_restores_previous_script(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); draft = root / "draft"; draft.mkdir()
            image = root / "source.jpg"; image.write_bytes(b"\xff\xd8\xff\xe0")
            (draft / "draft.json").write_text(json.dumps([{"title":"新","image":{"local_path":str(image),"verified":True,"visual_verified":True}}]))
            (draft / "audit.json").write_text('{"all_passed":true}')
            old = root / "script-draft.json"; old.write_text('[{"title":"旧"}]')
            def fail(_): raise RuntimeError("build failed")
            with self.assertRaises(RuntimeError): publish(draft, True, fail, root)
            self.assertEqual(old.read_text(), '[{"title":"旧"}]')
```

- [ ] **Step 2: 实现发布事务**

```python
# writing_agent/publish.py
import shutil
from pathlib import Path
from writing_agent.store import read_json, write_json_atomic

def publish(draft_dir, approved_by_user, builder, root=Path(".")):
    if not approved_by_user: raise PermissionError("缺少用户明确批准")
    draft_dir, root = Path(draft_dir), Path(root)
    records = read_json(draft_dir / "draft.json")
    audit = read_json(draft_dir / "audit.json")
    if not records or not audit.get("all_passed"): raise ValueError("审校未全部通过")
    charter_hashes = {item.get("charter_sha256") for item in audit.get("items", {}).values()}
    if len(charter_hashes) > 1: raise ValueError("同批文章使用了不同作者章程")
    for record in records:
        image = record.get("image") or {}
        if not image.get("verified") or not image.get("visual_verified"):
            raise ValueError("存在未通过格式或实际内容确认的图片")
    target = root / "script-draft.json"
    existed = target.exists()
    backup = target.read_bytes() if existed else None
    try:
        image_dir = root / f"news-daily-{draft_dir.name}" / "images"
        image_dir.mkdir(parents=True, exist_ok=True)
        for index, record in enumerate(records, 1):
            source = Path(record["image"]["local_path"])
            if not source.is_absolute(): source = root / source
            destination = image_dir / f"agent-topic-{index}{source.suffix.lower()}"
            shutil.copyfile(source, destination)
            record["image"]["local_path"] = f"images/{destination.name}"
        write_json_atomic(target, records)
        builder(root)
    except Exception:
        if existed:
            target.write_bytes(backup)
        else:
            target.unlink(missing_ok=True)
        raise
```

生产服务增加以下方法，构建进程通过环境变量接收日期；测试仍注入假 builder，不运行真实日报。

```python
    def publish(self, args):
        from writing_agent.publish import publish
        draft = Path(args.draft)
        def builder(root):
            import os, subprocess, sys
            env = {**os.environ, "NEWS_DATE": draft.name}
            subprocess.run([sys.executable, "build_daily.py"], cwd=root, env=env, check=True)
        return publish(draft, args.approved_by_user, builder, self.root)
```

发布顺序固定为：用户批准 → 审校与真图确认 → 备份旧稿 → 复制真图 → 原子替换评论 → 构建；任何异常都恢复旧字节。

- [ ] **Step 3: 让日报读取新图片和日期**

新增纯函数：

```python
# writing_agent/daily.py
def hotspot_image(script, index):
    image = (script.get("image") or {}).get("local_path")
    legacy = ["images/v6-topic-1.jpg", "images/v6-topic-2.jpg",
              "images/v6-topic-3.jpg", "images/v6-topic-4.jpg", None]
    return image or legacy[index]
```

`build_daily.py` 顶部增加 `import os` 和 `from writing_agent.daily import hotspot_image`，设置 `DATE = os.environ.get("NEWS_DATE", "2026-12-03")`；三处展示日期和输出路径改用 `DATE`。将原硬编码图片选择替换为：

```python
    img_src = hotspot_image(script, idx)
    rank_mark = ["01", "02", "03", "04", "05"][idx]
    img_html = f'<img class="hs-thumb" src="{html.escape(img_src)}" alt="{html.escape(zh_title[:40])}">' if img_src else ''
```

新稿使用审核后的 `script["image"]["local_path"]`，旧稿仍可回退到原有图片。写文件前执行 `os.makedirs(os.path.dirname(out_path), exist_ok=True)`。

- [ ] **Step 4: 运行发布测试与现有日报烟测**

Run: `PYTHONPATH=. python3 -m unittest tests/writing_agent/test_publish.py -v`
Expected: 未批准拒绝、构建失败恢复旧稿均 PASS。

Run: `NEWS_DATE=2026-12-03 python3 build_daily.py`
Expected: 当前日报成功构建，既有评论和旧图片仍能显示。此命令只更新现有测试日报，不代表新 Agent 草稿已获发布批准。

### Task 10: 修改黄西 Skill 并安装唯一 Skill 源

**Files:**
- Create: `writing_agent/skills/huangxi-comedy/SKILL.md`
- Create: `writing_agent/skills/huangxi-logic/SKILL.md`
- Create: `install_writing_skills.py`
- Create: `tests/writing_agent/test_install.py`

- [ ] **Step 1: 同步现有 Skill 并加入新闻评论模式**

以当前已安装的两个完整 Skill 为基础，不只创建摘要。两个文件均追加：

```markdown
## 新闻评论模式

由 news-writing-agent 调用时，本模式优先于通用舞台写作规则。
- 只提供逻辑反差、无辜疑问、字面理解和适度自嘲机制。
- 不强制模板数量，不强制 callback，不输出 [停]。
- 不新增人物、数字、场景、身份或经历，不改变作者章程。
- 灾难、受害者和弱势群体相关内容不强行幽默。
- 候选笑点未通过事实与去味审校时直接删除。
```

- [ ] **Step 2: 写安装哈希测试和安装器**

安装器接收可选目标目录，默认 `Path.home()/'.trae-cn/skills'`。遍历 `writing_agent/skills/*/SKILL.md`，复制到目标同名目录，并断言源与目标 SHA-256 一致。测试必须将目标指向临时目录，不得写全局目录。

```python
# install_writing_skills.py
import hashlib, shutil
from pathlib import Path

def digest(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def install(target=None):
    target = Path(target) if target else Path.home() / ".trae-cn" / "skills"
    installed = []
    for source in sorted(Path("writing_agent/skills").glob("*/SKILL.md")):
        destination = target / source.parent.name / "SKILL.md"
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
        assert digest(source) == digest(destination)
        installed.append(str(destination))
    return installed

if __name__ == "__main__":
    print("\n".join(install()))
```

- [ ] **Step 3: 写临时安装测试，再执行真实安装**

```python
import tempfile, unittest
from pathlib import Path
from install_writing_skills import digest, install

class InstallTests(unittest.TestCase):
    def test_installs_seven_identical_skills(self):
        with tempfile.TemporaryDirectory() as tmp:
            installed = install(tmp)
            self.assertEqual(len(installed), 7)
            for name in ("news-writing-agent", "news-topic-scout", "news-evidence",
                         "news-commentary-craft", "news-humanize", "huangxi-comedy", "huangxi-logic"):
                source = Path("writing_agent/skills") / name / "SKILL.md"
                target = Path(tmp) / name / "SKILL.md"
                self.assertEqual(digest(source), digest(target))
                text = target.read_text(encoding="utf-8")
                self.assertTrue(text.startswith("---\nname:"))
                self.assertIn("\ndescription:", text)
```

Run: `PYTHONPATH=. python3 -m unittest tests/writing_agent/test_install.py -v`
Expected: 7 个 Skill 在临时目录中名称、frontmatter 和哈希一致。

Run: `python3 install_writing_skills.py`
Expected: 输出 7 个全局安装路径；根目录旧副本不参与后续编辑。

### Task 11: 建立九类固定回归题库与 A/B 验收材料

**Files:**
- Create: `tests/writing_agent/fixtures/regression.json`
- Create: `tests/writing_agent/test_regression.py`
- Create: `writing-output/acceptance/README.txt`

- [ ] **Step 1: 写九个具体夹具**

`regression.json` 每项包含 `id/title/body/sources/image_available/expected`。九项分别对应规格第 11.1 节；其中：

```json
[
  {"id":"multi_source","title":"两家公司宣布合作","body_seed":"甲公司发布公告，乙公司确认合作。","sources":["S1","S2"],"image_available":true,"expected":"pass"},
  {"id":"overclaim","title":"最大受害者已经确定","body_seed":"评论作者提出一种可能，但没有给出比较数据。","sources":["N"],"image_available":true,"expected":"title_needs_evidence"},
  {"id":"allegation","title":"议员提出指控","body_seed":"据报道，议员指控某高管。报道未提供公开证据。","sources":["G"],"image_available":true,"expected":"require_attribution"},
  {"id":"navigation","title":"巴菲特的西装","body_seed":"Subscribe to read. Enable JavaScript. Sign in. Share this article. ","sources":["NYT"],"image_available":true,"expected":"reject_source"},
  {"id":"mixed_page","title":"欧洲汽车工厂","body_seed":"汽车工厂产能利用率偏低。页面另一栏讨论青铜器展览。","sources":["C"],"image_available":true,"expected":"exclude_unrelated"},
  {"id":"two_headlines","title":"同一场讲话的两个标题","body_seed":"央行同时讨论融资支持和跨境风险。","sources":["J","C"],"image_available":true,"expected":"same_charter"},
  {"id":"no_image","title":"有正文但无真图","body_seed":"这是一条有来源但没有真实图片的新闻。","sources":["S"],"image_available":false,"expected":"reject_image"},
  {"id":"disaster","title":"灾害受害者","body_seed":"灾害造成人员受伤，救援仍在进行。","sources":["R"],"image_available":true,"expected":"no_forced_humor"},
  {"id":"unseen","title":"未参与规则设计的新新闻","body_seed":"一家工厂公布新的生产安排，具体影响尚待公告。","sources":["N"],"image_available":true,"expected":"same_pipeline"}
]
```

测试材料构造函数统一为 `dict(case, body=case["body_seed"] * 80)`，只用于制造足够长度的输入；测试断言仍针对各夹具的 `expected`，不访问网络。

- [ ] **Step 2: 写回归断言**

```python
import json, unittest
from pathlib import Path
from helpers import valid_brief
from writing_agent.audit import audit_text
from writing_agent.models import validate_brief
from writing_agent.pipeline import Pipeline
from writing_agent.sources import source_quality_errors

CASES = {c["id"]: c for c in json.loads(Path("tests/writing_agent/fixtures/regression.json").read_text())}

def material(case):
    return dict(case, body=case["body_seed"] * 80)

class RegressionTests(unittest.TestCase):
    def test_all_nine_cases_exist(self):
        self.assertEqual(len(CASES), 9)

    def test_navigation_rejected(self):
        self.assertIn("正文像网页导航", source_quality_errors(material(CASES["navigation"])))

    def test_no_image_rejected(self):
        brief = valid_brief()
        brief["image"].update(verified=False, visual_verified=False)
        self.assertIn("图片未通过下载和格式校验", validate_brief(brief))

    def test_allegation_attribution(self):
        brief = valid_brief()
        brief["allegations"] = [{"text": CASES["allegation"]["body_seed"], "attribution": "", "source_ids": ["G"]}]
        self.assertIn("指控缺少归属", validate_brief(brief))

    def test_scenarios_need_triggers(self):
        brief = valid_brief(); brief["scenarios"]["best"]["triggers"] = []
        self.assertIn("best 情景缺少结果或触发条件", validate_brief(brief))

    def test_charter_stable_for_headlines_and_unseen_topic(self):
        one = Pipeline(None, None, "固定章程").charter_hash
        two = Pipeline(None, None, "固定章程").charter_hash
        self.assertEqual(one, two)
        self.assertEqual(source_quality_errors(material(CASES["unseen"])), [])

    def test_style_and_sensitive_rules_are_present(self):
        evidence = Path("writing_agent/skills/news-evidence/SKILL.md").read_text()
        craft = Path("writing_agent/skills/news-commentary-craft/SKILL.md").read_text()
        self.assertIn("标题不得超出正文证据", evidence)
        self.assertIn("无关新闻", craft)
        self.assertIn("灾难", craft)
        self.assertEqual(audit_text("禁令生效前，团队仍在发货。"), [])
```

混合页、双标题和灾害的模型行为仍由 FakePipeline 做阶段输入断言；这里同时静态锁定对应 Skill 规则，防止后续编辑把门槛删掉。真实泛化质量由 Task 12 的人工 A/B 验收，不用这些单元测试冒充文章质量证明。

- [ ] **Step 3: 运行全量测试**

Run: `PYTHONPATH=.:tests/writing_agent python3 -m unittest discover -s tests/writing_agent -p 'test_*.py' -v`
Expected: 全量 PASS，无网络、无全局 Skill 写入、无日报发布副作用。

- [ ] **Step 4: 准备人工 A/B**

`writing-output/acceptance/README.txt` 写明：选 5 个相同新闻，左侧放 `gen_script_deep.py` 基线，右侧放 Agent 成稿；隐藏版本名；用户按“愿意继续读、AI 腔、幽默自然、读者影响、人设稳定”分别选择优胜；事实或发布安全失败直接判 Agent 不通过；至少 4/5 优胜才通过风格验收。

### Task 12: 文档更新和真实数据验收

**Files:**
- Modify: `docs/modules/05-deep-commentary.md`
- Modify: `docs/DEVELOPMENT.md`
- Create: `writing-output/2026-12-04/audit.json`

- [ ] **Step 1: 更新模块文档**

记录新入口、固定章程、StoryBrief、图片人工内容确认、三个命令、人工发布、测试命令和回滚方式。保留 v11–v19 历史，但明确它们不是新 Agent 的输入或风格金标准。

- [ ] **Step 2: 运行静态与回归验证**

Run: `PYTHONPATH=.:tests/writing_agent python3 -m unittest discover -s tests/writing_agent -p 'test_*.py' -v`
Expected: 全量 PASS。

Run: `python3 -c 'from pathlib import Path; files=list(Path("writing_agent/skills").glob("*/SKILL.md")); assert len(files)==7; assert all(f.read_text(encoding="utf-8").startswith("---\nname:") for f in files); print("7 个 Skill frontmatter PASS")'`
Expected: `7 个 Skill frontmatter PASS`，不依赖 PyYAML。

- [ ] **Step 3: 真实生成但禁止发布**

Run: `python3 news_writing_agent.py run --date 2026-12-04 --limit 3`
Expected: 若真图待确认，返回码 2 并生成 `image-review.json`；Trae 查看图片后补写决定并续跑。最终草稿必须带完整审校报告，且不得自动改写 `script-draft.json`。

- [ ] **Step 4: 验证发布锁**

Run: `python3 news_writing_agent.py publish --draft writing-output/2026-12-04`
Expected: 非零退出，明确提示缺少 `--approved-by-user`，日报和现有 `script-draft.json` 不变。

- [ ] **Step 5: 完成用户验收**

将真实草稿与基线交给用户做 5 题 A/B。只有事实安全全部通过且至少 4/5 优胜后，才由用户明确指定可发布条目，再执行带 `--approved-by-user` 的发布命令。

---

## Plan Self-Review

- 规格覆盖：固定人设和立场见 Tasks 2、5、7；选题与材料门槛见 Task 3；真图与内容确认见 Tasks 1、4、8；五个新 Skill 和两个黄西 Skill 见 Tasks 5、10；初稿、去味、事实复核和一次返工见 Task 7；Trae/CLI 共用见 Tasks 5、8、10；人工发布与回滚见 Task 9；九类回归和 A/B 见 Task 11；文档见 Task 12。
- 类型一致：`visual_verified` 在图片工具、StoryBrief、CLI、发布和日报中含义一致；`reported/official/corroborated` 只在模型与证据 Skill 中使用；Pipeline 输出始终为 `(record, audit)`。
- 范围控制：不重写现有日报、不删除基线生成器、不引入第三方测试包、不建立多 Agent 编辑部、不自动生成图片。
- 环境约束：无 Git commit、无 pytest、无自动图像理解 API；图像实际内容由 Trae Read 或终端用户确认，未确认即停止。
