#!/usr/bin/env bash
# 一键启动 GUI（macOS / Linux）
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -d ".venv" ]; then
  echo "首次运行：创建虚拟环境并安装依赖…"
  python3 -m venv .venv
  .venv/bin/pip install -r requirements.txt
fi

echo "启动图形界面…"
exec .venv/bin/python -m moma_billing "$@"
