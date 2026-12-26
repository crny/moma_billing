#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

pyinstaller --noconfirm --clean build/moma_billing.spec

DIST="dist/模型费用分摊工具"
if [ -d "$DIST" ]; then
  (cd dist && zip -qry "模型费用分摊工具_macos_$(uname -m).zip" "模型费用分摊工具")
  echo "构建完成：dist/模型费用分摊工具_macos_$(uname -m).zip"
fi
