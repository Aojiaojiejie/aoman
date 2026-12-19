"""PyInstaller spec for the AOMAN desktop client (onefile, windowed)."""
import sys
from pathlib import Path

ROOT = Path(SPECPATH).resolve().parent.parent
APP_DIR = ROOT / "app"
sys.path.insert(0, str(APP_DIR / "backend"))

a = Analysis(
    [str(APP_DIR / "desktop.py")],
    pathex=[str(APP_DIR / "backend")],
    binaries=[],
    datas=[
        (str(APP_DIR / "web"), "web"),
        (str(APP_DIR / "assets"), "assets"),
    ],
    hiddenimports=[
        "server", "version", "prompt_ai", "secret_store", "webengine_policy",
        "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name="AomanApp",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    icon=str(APP_DIR / "assets" / "icon.ico"),
)
