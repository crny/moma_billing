# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置：onedir 形态，配置模板随包只读携带，运行期写用户目录。"""
import sys
from pathlib import Path

ROOT = Path(SPECPATH).parent
ASSETS = ROOT / "moma_billing" / "assets"

block_cipher = None

a = Analysis(
    [str(ROOT / "moma_billing" / "__main__.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[(str(ASSETS / "config.yaml"), "moma_billing/assets"),
           (str(ASSETS / "models.yaml"), "moma_billing/assets")],
    hiddenimports=["yaml", "openpyxl", "tkinter", "tkinter.ttk", "tkinter.filedialog", "tkinter.messagebox"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["matplotlib", "numpy", "pandas", "scipy"],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="模型费用分摊工具",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,          # GUI 入口
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

exe_cli = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="moma-billing-cli",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,           # CLI 入口（支持定时任务）
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    exe_cli,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="模型费用分摊工具",
)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="模型费用分摊工具.app",
        icon=None,
        bundle_identifier="com.moma.billing",
        info_plist={"NSHighResolutionCapable": "True", "CFBundleShortVersionString": "1.0.0"},
    )
