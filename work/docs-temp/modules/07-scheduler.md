# 定时任务模块

> 模块：`nr_pipeline.sh` / `com.newsradar.daily.plist`
> 最后更新：2026-12-04

---

## 一、模块概述

launchd 每天 07:30 运行 `nr_pipeline.sh`，完成从采集到差异分析的 6 步流水线。

**边界**：定时流水线只产出数据文件，不生成 `summary-zh.json`、不构建日报 HTML、也不运行写作 Agent 的发布命令。概述、写作、审校与发布均为独立的人工步骤。

---

## 二、流水线步骤

实际 `nr_pipeline.sh` 的步骤：

| 步骤 | 命令 | 失败行为 |
|------|------|----------|
| 1. RSS 采集 | `python3 rss_run.py` | 打印警告后继续 |
| 2. 列表页采集 | `python3 list_run.py` | 打印警告后继续 |
| 3. 合并 + 正文 | `python3 merge_fetch.py` | `set -e`，失败即停止 |
| 4. 标题翻译 | `python3 translate.py` | 打印警告后继续 |
| 5. 混合聚类 | `python3 verify_cluster.py` | 失败即停止 |
| 6. 四层差异分析 | `python3 analyze_diff.py` | 失败即停止 |

脚本使用 `set -euo pipefail`，前两步和第 4 步通过 `|| echo` 显式容忍失败；第 3、5、6 步失败会终止流水线。

`fix_reuters.py`、`gen_summary.py`、`build_daily.py` 和写作 Agent 均不在定时流水线内，需要单独执行。

---

## 三、launchd 配置

### 3.1 实际 plist

```text
~/Library/LaunchAgents/com.newsradar.daily.plist
├── Label: com.newsradar.daily
├── ProgramArguments: /bin/bash <项目根>/nr_pipeline.sh
├── WorkingDirectory: <项目根>
├── StartCalendarInterval: Hour=7, Minute=30
├── RunAtLoad: false
├── EnvironmentVariables: HTTP_PROXY / HTTPS_PROXY / NO_PROXY / PATH
├── StandardOutPath: <项目根>/launchd-stdout.log
└── StandardErrorPath: <项目根>/launchd-stderr.log
```

plist 不保存 API key。`DEEPSEEK_API_KEY` 由启动时的项目根 `.env` 补充，或通过 `launchctl setenv` 注入。

### 3.2 加载与重载

```bash
launchctl unload ~/Library/LaunchAgents/com.newsradar.daily.plist
launchctl load ~/Library/LaunchAgents/com.newsradar.daily.plist
```

### 3.3 环境变量

```bash
# 代理（代码内也有默认值，可由 GEPROXY 覆盖）
launchctl setenv HTTP_PROXY http://127.0.0.1:17890
launchctl setenv HTTPS_PROXY http://127.0.0.1:17890
launchctl setenv NO_PROXY 127.0.0.1,localhost

# DeepSeek（二选一：launchctl 或项目根 .env）
launchctl setenv DEEPSEEK_API_KEY your_key_here
```

`.env` 只在变量未设置时补充，不覆盖 launchd/Shell 已有值。

---

## 四、日志

| 日志 | 位置 | 内容 |
|------|------|------|
| 流水线日志 | `run-YYYY-MM-DD_HHMM.log` | `nr_pipeline.sh` 的 `tee` 输出 |
| launchd 标准输出 | `launchd-stdout.log` | 进程 stdout |
| launchd 错误输出 | `launchd-stderr.log` | 进程 stderr |

---

## 五、开发注意事项

1. **修改定时**：编辑 plist 的 `StartCalendarInterval` 后重新加载。
2. **修改流水线**：在 `nr_pipeline.sh` 中增删步骤，并明确该步失败是容忍还是终止。
3. **调试**：手动运行 `bash nr_pipeline.sh`，再单独重跑失败步骤。
4. **禁止自动发布**：不要把 `news_writing_agent.py publish` 加入 launchd 或其他自动任务；发布必须由用户明确批准。
5. **数据依赖**：`nr_pipeline.sh` 的输入来源由 `survey-result.json` 决定，新增来源应先用 `source_survey.py` 探测。

---

## 六、常见问题

| 问题 | 原因 | 解决 |
|---|---|---|
| 定时任务没跑 | plist 未加载或时间不对 | `launchctl list \| grep newsradar`，检查 plist |
| 抓取全失败 | 代理未启动或端口变化 | 检查 GeLink 与 `GEPROXY` |
| 聚类/差异分析中断 | Ollama 未启动或模型缺失 | `ollama list`，预热 `qwen2.5:7b-instruct` 与 `bge-m3` |
| 写作 Agent 报缺少密钥 | `DEEPSEEK_API_KEY` 未设置 | 在项目根 `.env` 配置或 `launchctl setenv` |
| 日报未更新 | 定时流水线不构建 HTML | 手动运行 `gen_summary.py`、写作 Agent 与 `publish` |
