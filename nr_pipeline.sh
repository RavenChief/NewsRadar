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

echo "=== 完成 $(date '+%Y-%m-%d %H:%M:%S') ==="
