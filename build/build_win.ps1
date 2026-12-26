# Windows 本地构建脚本：生成 one-folder 产物并打包为 zip
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

if (Test-Path "dist\模型费用分摊工具") { Remove-Item -Recurse -Force "dist\模型费用分摊工具" }
if (Test-Path "build") { Remove-Item -Recurse -Force "build\moma_billing" }

pyinstaller --noconfirm --clean "build\moma_billing.spec"
if ($LASTEXITCODE -ne 0) { throw "PyInstaller 构建失败" }

$Zip = "dist\模型费用分摊工具_windows_x64.zip"
if (Test-Path $Zip) { Remove-Item -Force $Zip }
Compress-Archive -Path "dist\模型费用分摊工具\*" -DestinationPath $Zip
Write-Host "构建完成：$Zip"
