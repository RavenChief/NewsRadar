#!/usr/bin/env bash
# 构建 macOS 单文件命令行程序：dist/newsreader
#
# 说明：
#   - 运行时只依赖 Python 标准库；PyInstaller 仅在构建阶段需要。
#   - 首次构建会在 build/.venv 创建构建虚拟环境并安装 PyInstaller。
#   - 内置只读配置位于 src/newsreader/resources/，会打包进可执行文件。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

VENV="${NEWSREADER_BUILD_VENV:-$ROOT/build/.venv}"
if ! "$VENV/bin/python" -c "import PyInstaller" >/dev/null 2>&1; then
  echo "==> 准备构建环境：$VENV"
  python3 -m venv "$VENV"
  "$VENV/bin/python" -m pip install --upgrade pip
  "$VENV/bin/python" -m pip install "pyinstaller>=6.0"
fi

echo "==> 清理旧产物"
rm -rf "$ROOT/build/.pyinstaller" "$ROOT/dist/newsreader"

echo "==> PyInstaller 打包"
export PYINSTALLER_CONFIG_DIR="$ROOT/build/.pyinstaller-cache"
"$VENV/bin/pyinstaller" \
  --noconfirm \
  --clean \
  --onefile \
  --name newsreader \
  --paths "$ROOT/src" \
  --add-data "$ROOT/src/newsreader/resources:newsreader/resources" \
  --add-data "$ROOT/src/writing_agent/charter:writing_agent/charter" \
  --add-data "$ROOT/src/writing_agent/skills:writing_agent/skills" \
  --add-data "$ROOT/src/writing_agent/references:writing_agent/references" \
  --collect-submodules newsreader \
  --collect-submodules writing_agent \
  --hidden-import build_daily \
  --hidden-import gen_script_deep \
  --hidden-import merge_fetch \
  --hidden-import newsradar_core \
  --distpath "$ROOT/dist" \
  --workpath "$ROOT/build/.pyinstaller" \
  --specpath "$ROOT/build" \
  "$ROOT/build/entry.py"

if command -v codesign >/dev/null 2>&1; then
  echo "==> ad-hoc 签名"
  codesign --force --sign - "$ROOT/dist/newsreader"
fi

echo "==> 完成：$ROOT/dist/newsreader"
"$ROOT/dist/newsreader" --version
