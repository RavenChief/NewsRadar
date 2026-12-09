# NewsRadar 项目协作约定

> 建立于 2026-12-09。目的：防止 WorkBuddy / Codex / Trae 三工具分散开发造成副本分叉。

## 一、单一真源（最高优先级）

- **唯一工作目录**：`/Users/ericzhang/Documents/Codex/2026-12-08/hao-2/newsradar`
- **唯一代码真源**：本目录的 git 仓库（remote: `https://github.com/RavenChief/NewsRadar.git`，分支 `master`）
- **禁止**在其他工具的工作区里复制本项目副本。需要换工具时，**打开同一个目录**，不要另存。

历史教训：`WorkBuddy/Claw/newsreader-miniapp` 是 12-07 的旧副本，代码已与主线分叉
（`app.wxss`、`news.js`、`content.json`、`DESIGN.md` 均不同），仅作归档参考，不得回写主线。

## 二、每次开工 / 收工动作

```
开工：git status → git pull（如与他人协作）
收工：git status → git add -A → git commit -m "说明"
```

- 本地 commit 可自由做；**push 到 GitHub 前需用户确认**。
- 提交身份沿用历史作者：张元浩 <ericzhang@zhangyuanhaodeMacBook-Pro.local>。

## 三、文档归属

| 类型 | 位置 | 说明 |
|---|---|---|
| 需求 / 设计 / 评审文档 | `miniapp/docs/` | 唯一存放处，不在工具会话目录里另存 |
| 开发评审 HTML | `miniapp/review/` | 按日期命名 |
| 采集 / 聚类 / 运行日志 | `logs/`（gitignore） | 生成物，不提交 |
| 内容真源 | `miniapp/studio/content.json` | 唯一可编辑输入；`data/*.js` 是派生物，禁止手改 |

## 四、工具切换规则

- **Codex**：直接在仓库根目录工作，遵循本文件。
- **WorkBuddy**：把会话工作目录指向本仓库根目录；不要使用 `WorkBuddy/Claw/newsreader-miniapp`。
- **Trae**：把 workspace 指向本仓库根目录；Trae-CN 下不另建项目副本。
- 三个工具看到的是同一份文件，差异通过 git 历史追踪，不靠手动拷贝。

## 五、安全

- `.env` 含密钥，已在 `.gitignore` 中，**禁止提交、禁止复制到备份**。
- 备份目录 `newsradar-backup-*` 仅作本地快照，不纳入 git。
