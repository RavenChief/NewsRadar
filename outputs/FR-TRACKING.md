# NewsRadar FR ↔ 实现追踪表

## 采集链 (Python src/)

| FR/模块 | 实现文件 | 状态 |
|---|---|---|
| RSS 采集 | src/newsreader/fetch_rss.py | ✅ |
| 列表页采集 | src/newsreader/fetch_list.py | ✅ |
| 合并 fetch | src/merge_fetch.py | ✅ |
| Reuters 解码 | src/fix_reuters.py | ✅ |
| 来源探测 | src/source_survey.py | ✅ |
| 翻译 | src/newsreader/translate.py | ✅ |
| 聚类 | src/newsreader/cluster.py + verify_cluster.py | ✅ |
| 差异分析 | src/analyze_diff.py | ✅ |
| 概述生成 | src/gen_summary.py | ✅ |
| 深度评论 Agent | src/news_writing_agent.py + writing_agent/ | ✅ |
| 日报构建 | src/build_daily.py | ✅ |
| 共享核心 | src/newsradar_core.py | ✅ |
| 定时任务 | src/nr_pipeline.sh (temp) + com.newsradar.daily.plist | ⚠️ 需接入 |

## 小程序端 (miniapp/)

| FR | 实现 | 测试 |
|---|---|---|
| 期次机制 | studio/edition.py + content.json meta.editionDate | ✅ D01-D04 |
| 15 页面 | miniapp/pages/ | ✅ P01 15/15 |
| 后台 6 面板 | studio/server.py + index.html | ✅ B01-B09 |
| 选题工作流 20→5→1 | studio/* + writing_agent | ✅ |
| 本地构建链 | studio/apply_content.py + data/*.js | ✅ D10 幂等 |
| 时效标签 | utils/freshness.js | ✅ TC-F04 |

## 模型合规

| 项 | 状态 |
|---|---|
| DeepSeek 直连移除 | ✅ gen_script_deep.py 改用 llm.build_client() |
| .env.example 无 DeepSeek | ✅ |
| llm.py 默认模型 space-bunny | ⚠️ 仍指向 WorkBuddy 积分模型，建议改 free 默认 |
| temp .env deepseek-chat 第 11 项 | ⚠️ 未自动修改（只读源） |

## 测试汇总

- Python 采集链 selftest: 通过 (2.0.0)
- miniapp 无 API: 20/20 通过
- backend B01-B09: 29/29 通过（之前会话验证）
- TC-F04 时效：154 条全部「今天」

## 冗余清理

- 31MB PyInstaller 缓存已删
- 3 个过期 content.json.bak 已删（保留 bak.edition）
- diff-report.html / hot20-preview.html 已删
- __pycache__ / *.pyc 已删
- commit: d7ddd65, 147f90b
