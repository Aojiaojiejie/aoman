"""PyInstaller spec for the AOMAN installer (onefile, windowed; reads sibling payload/)."""
import sys
from pathlib import Path

ROOT = Path(SPECPATH).resolve().parent.parent
APP_DIR = ROOT / "app"
sys.path.insert(0, str(APP_DIR / "backend"))

a = Analysis(
    [str(ROOT / "installer" / "installer.py")],
    pathex=[str(APP_DIR / "backend")],
    binaries=[],
    datas=[
        (str(ROOT / "scripts" / "payload_manifest.json"), "."),
    ],
    hiddenimports=["version", "install_seal", "PySide6.QtCore", "PySide6.QtWidgets"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name="AomanSetup",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    icon=str(APP_DIR / "assets" / "icon.ico"),
)
