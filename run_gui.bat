@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv" (
  echo 首次运行：创建虚拟环境并安装依赖...
  python -m venv .venv
  .venv\Scripts\pip install -r requirements.txt
)

echo 启动图形界面...
.venv\Scripts\pythonw.exe -m moma_billing
