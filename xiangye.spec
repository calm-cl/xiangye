# -*- mode: python ; coding: utf-8 -*-
# 向野桌面版打包配置：onedir（运行期不解包到 TEMP），无控制台窗口。
# 背景：onefile 启动时必须在本机 TEMP 下创建 _MEI 目录；该环境下该操作会被拒绝，
# 导致「Could not create temporary directory!」而无法启动。onedir 直接从自身目录加载。
# 构建：pyinstaller --noconfirm xiangye.spec

from PyInstaller.utils.hooks import collect_submodules

hidden = collect_submodules("xiangye")

a = Analysis(
    ["run.py"],
    pathex=["."],
    binaries=[],
    datas=[],
    hiddenimports=hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "PyQt5.QtWebEngineWidgets", "PyQt5.QtQml", "PyQt5.QtQuick"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Xiangye",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="Xiangye",
)
