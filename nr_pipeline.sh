#!/bin/bash
# NewsRadar 每日流水线：采集 → 翻译 → 聚类 → 差异分析。
# 边界：只产出数据文件，不生成概述/日报 HTML，不触发写作链与发布。
# 依据：work/docs-temp/modules/07-scheduler.md
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

export PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}"
PY="${PYTHON:-python3}"

mkdir -p "$ROOT/logs"
LOG_FILE="$ROOT/logs/run-$(date '+%Y-%m-%d_%H%M').log"
exec > >(tee -a "$LOG_FILE") 2>&1

echo "=== NewsRadar pipeline $(date '+%Y-%m-%d %H:%M:%S') ==="
echo "workdir=$ROOT"
echo "python=$PY"
echo "log=$LOG_FILE"

# --no-daily 且不加 --with-summary：保持定时链与人工步骤的边界。
"$PY" "$ROOT/build/entry.py" pipeline --workdir "$ROOT" --no-daily

# AI 梳理：采集聚类 → 三类草稿写入草稿层（PRD 上线顺序第 1 步，内部运行无出口）。
# 期次日期按北京时间口径（utc+8），与 daily.py 一致；只写草稿层，不发布不推送。
EDITION_DATE="$(TZ=Asia/Shanghai date '+%Y-%m-%d')"
echo "--- AI 梳理（期次 ${EDITION_DATE}）---"
"$PY" -m newsreader.curate --date "$EDITION_DATE" --engine auto

# 翻译写回检查：只跑 dry-run 报告可补译文的条目，不写 content.json（人工排版真源）。
# 需要补时人工执行：python3 miniapp/studio/sync_translation.py --apply --sync-derived
echo "--- 翻译写回检查（dry-run，不写真源）---"
"$PY" miniapp/studio/sync_translation.py || true

echo "=== 完成 $(date '+%Y-%m-%d %H:%M:%S') ==="
