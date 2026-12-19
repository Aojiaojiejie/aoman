#!/usr/bin/env python3
"""傲慢 AOMAN 安装程序：校验安装包、安全覆盖安装、快捷方式与卸载登记。"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import winreg
from datetime import datetime
from pathlib import Path

try:
    from version import VERSION, DISPLAY_NAME as APP_NAME, APP_EXE_NAME, UNINSTALLER_NAME, TELA_VERSION
    import install_seal
except ImportError:
    _cand = Path(__file__).resolve().parent.parent / "app" / "backend"
    if (_cand / "version.py").exists() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))
    from version import VERSION, DISPLAY_NAME as APP_NAME, APP_EXE_NAME, UNINSTALLER_NAME, TELA_VERSION
    import install_seal

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent
    BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", BASE_DIR))
else:
    BASE_DIR = Path(__file__).resolve().parent
    BUNDLE_DIR = BASE_DIR
PAYLOAD = BASE_DIR / "payload"
PAYLOAD_MANIFEST_NAME = "payload_manifest.json"
PAYLOAD_MANIFEST_PATH: Path | None = None
REGISTRY_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\Aoman"


def _is_reparse(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        is_junction = getattr(path, "is_junction", None)
        return bool(is_junction and is_junction())
    except OSError:
        return True


def _has_reparse_ancestor(path: Path) -> bool:
    current = path
    for _ in range(64):
        if _is_reparse(current):
            return True
        if current.parent == current:
            return False
        current = current.parent
    return True


def _is_unsafe_root(resolved: Path) -> bool:
    if len(resolved.parts) <= 1 or resolved == Path(resolved.anchor):
        return True
    text = str(resolved)
    if text.startswith(("\\\\", "//")):
        return True
    if _has_reparse_ancestor(resolved):
        return True
    try:
        home = Path.home().resolve()
        system_root = _windows_dir().resolve()
    except OSError:
        return True
    if resolved == home or resolved == system_root or resolved.is_relative_to(system_root):
        return True
    return False


def _has_install_marker(root: Path) -> bool:
    seal = root / "client" / "install.seal"
    if seal.is_file():
        try:
            data = json.loads(seal.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("root"), str) and isinstance(data.get("seal"), str):
                return True
        except (OSError, ValueError):
            pass
    version_file = root / "client" / "VERSION.txt"
    if not version_file.is_file():
        return False
    try:
        text = version_file.read_text(encoding="utf-8", errors="ignore")[:300].lstrip()
    except OSError:
        return False
    return text.startswith("名称") and "傲慢" in text and "版本" in text


def validate_install_root(root: Path | str) -> Path:
    try:
        resolved = Path(root).resolve()
    except OSError as exc:
        raise RuntimeError(f"无效的安装目录：{root}（{exc}）")
    if _is_unsafe_root(resolved):
        raise RuntimeError(f"拒绝安装到磁盘根目录、用户主目录、系统目录或重解析路径：{root}")
    if not resolved.exists():
        ancestor = resolved.parent
        while not ancestor.exists() and ancestor.parent != ancestor:
            ancestor = ancestor.parent
        if _has_reparse_ancestor(ancestor):
            raise RuntimeError(f"安装目录的上级路径包含重解析点：{root}")
        return resolved
    if not resolved.is_dir():
        raise RuntimeError(f"安装路径不是目录：{root}")
    try:
        entries = list(resolved.iterdir())
    except OSError as exc:
        raise RuntimeError(f"无法读取安装目录：{root}（{exc}）")
    if entries and not _has_install_marker(resolved):
        raise RuntimeError(f"目标目录非空且不是傲慢安装目录，已拒绝写入：{root}")
    return resolved


def read_install_registry() -> dict:
    values: dict = {}
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REGISTRY_KEY) as key:
            for name in ("InstallLocation", "InstallSeal", "InstallToken", "InstallKey", "DisplayVersion"):
                try:
                    values[name], _ = winreg.QueryValueEx(key, name)
                except OSError:
                    continue
    except OSError:
        pass
    return values


def detect_root() -> Path:
    local = Path(os.environ.get("LOCALAPPDATA") or str(Path.home())) / "Aoman"
    registered = read_install_registry().get("InstallLocation")
    if registered:
        try:
            cand = Path(str(registered)).resolve()
            if cand.is_dir() and _has_install_marker(cand):
                return cand
        except OSError:
            pass
    for cand in (Path("D:/Aoman"), local):
        try:
            if cand.exists() and _has_install_marker(cand):
                return cand
        except OSError:
            pass
    return Path("D:/Aoman") if Path("D:/").exists() else local


def _windows_dir() -> Path:
    try:
        buf = ctypes.create_unicode_buffer(260)
        n = ctypes.windll.kernel32.GetWindowsDirectoryW(buf, 260)
        if 0 < n < 260:
            return Path(buf.value)
    except Exception:
        pass
    return Path((os.environ.get("SystemDrive") or "C:") + "\\") / "Windows"


def run_ps(script: str, timeout: int = 120) -> subprocess.CompletedProcess:
    ps = _windows_dir() / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    if not ps.is_file():
        raise RuntimeError("未找到系统 PowerShell，无法执行系统操作")
    return subprocess.run(
        [str(ps), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
        creationflags=CREATE_NO_WINDOW,
    )


def ps_quote(path: Path | str) -> str:
    return "'" + str(path).replace("'", "''") + "'"


def stop_processes(root: Path) -> None:
    client_dir = str(root / "client")
    tela_dir = str(root / "tela")
    script = (
        f"$self = {os.getpid()}; "
        f"$client = [IO.Path]::GetFullPath({ps_quote(client_dir)}); "
        f"$tela = [IO.Path]::GetFullPath({ps_quote(tela_dir)}); "
        "$sep = [IO.Path]::DirectorySeparatorChar; "
        "$targets = @(Get-CimInstance Win32_Process | Where-Object { "
        "  if ($_.ProcessId -eq $self -or -not $_.ExecutablePath) { return $false }; "
        "  try { $path = [IO.Path]::GetFullPath($_.ExecutablePath) } catch { return $false }; "
        "  if ($path.StartsWith($client + $sep, [StringComparison]::OrdinalIgnoreCase)) { return $true }; "
        "  if ($_.Name -eq 'tela.exe' -and $path.StartsWith($tela + $sep, [StringComparison]::OrdinalIgnoreCase)) { return $true }; "
        "  return $false "
        "}); "
        "foreach ($t in $targets) { Stop-Process -Id $t.ProcessId -Force -ErrorAction SilentlyContinue }; "
        "foreach ($t in $targets) { try { Wait-Process -Id $t.ProcessId -Timeout 6 -ErrorAction SilentlyContinue } catch {} }; "
        "Start-Sleep -Milliseconds 400"
    )
    run_ps(script, 60)


def create_shortcuts(root: Path) -> None:
    exe = root / "client" / APP_EXE_NAME
    icon = root / "client" / "icon.ico"
    work = root / "client"
    script = f"""
$ws = New-Object -ComObject WScript.Shell
$exe = {ps_quote(exe)}
$work = {ps_quote(work)}
$icon = {ps_quote(icon)}
foreach ($dir in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {{
  if ($dir -and (Test-Path -LiteralPath $dir)) {{
    $lnk = Join-Path $dir '傲慢.lnk'
    $sc = $ws.CreateShortcut($lnk)
    $sc.TargetPath = $exe
    $sc.WorkingDirectory = $work
    if (Test-Path -LiteralPath $icon) {{ $sc.IconLocation = "$icon,0" }} else {{ $sc.IconLocation = "$exe,0" }}
    $sc.Description = '傲慢 AOMAN · MiniMax H3 Studio'
    $sc.Save()
  }}
}}
"""
    res = run_ps(script, 60)
    if res.returncode != 0:
        raise RuntimeError(f"创建快捷方式失败：{res.stderr.strip()}")


def remove_shortcuts(root: Path) -> None:
    prefix = str(root / "client") + "\\"
    script = f"""
$ws = New-Object -ComObject WScript.Shell
$prefix = {ps_quote(prefix)}
foreach ($dir in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {{
  if ($dir) {{
    $lnk = Join-Path $dir '傲慢.lnk'
    if (Test-Path -LiteralPath $lnk) {{
      try {{ $target = [IO.Path]::GetFullPath($ws.CreateShortcut($lnk).TargetPath) }} catch {{ $target = '' }}
      if ($target.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) {{
        Remove-Item -LiteralPath $lnk -Force -ErrorAction SilentlyContinue
      }}
    }}
  }}
}}
"""
    run_ps(script, 60)


def register_uninstall(root: Path, seal: str = "", token: str = "", key_blob: str = "") -> None:
    app_dir = root / "client"
    exe = app_dir / APP_EXE_NAME
    uninstaller = root / UNINSTALLER_NAME
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, REGISTRY_KEY) as key:
        winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, "傲慢 AOMAN")
        winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ, VERSION)
        winreg.SetValueEx(key, "Publisher", 0, winreg.REG_SZ, "AOMAN")
        winreg.SetValueEx(key, "InstallLocation", 0, winreg.REG_SZ, str(root))
        if seal and token and key_blob:
            winreg.SetValueEx(key, "InstallSeal", 0, winreg.REG_SZ, seal)
            winreg.SetValueEx(key, "InstallToken", 0, winreg.REG_SZ, token)
            winreg.SetValueEx(key, "InstallKey", 0, winreg.REG_SZ, key_blob)
        winreg.SetValueEx(key, "DisplayIcon", 0, winreg.REG_SZ, str(exe))
        winreg.SetValueEx(key, "UninstallString", 0, winreg.REG_SZ, f'"{uninstaller}"')
        winreg.SetValueEx(key, "QuietUninstallString", 0, winreg.REG_SZ, f'"{uninstaller}" --silent')
        winreg.SetValueEx(key, "NoModify", 0, winreg.REG_DWORD, 1)
        winreg.SetValueEx(key, "NoRepair", 0, winreg.REG_DWORD, 1)


def _assert_target_safe(root: Path, target: Path) -> None:
    """逐级确认待写目标及其安装根之间的每一层都不是符号链接或目录联接。"""
    try:
        root_res = root.resolve()
        cur = Path(target)
    except OSError as exc:
        raise RuntimeError(f"无法校验写入路径：{target}（{exc}）")
    for _ in range(128):
        if _is_reparse(cur):
            raise RuntimeError(f"目标路径包含重解析点，已拒绝写入：{cur}")
        if cur == root_res or cur.parent == cur:
            return
        cur = cur.parent
    raise RuntimeError(f"写入路径层级异常：{target}")


def _assert_tree_safe(path: Path) -> None:
    """删除整棵目录树之前先递归确认不含任何符号链接或目录联接。"""
    if not path.exists() and not _is_reparse(path):
        return
    if _is_reparse(path):
        raise RuntimeError(f"目录包含重解析点，已拒绝处理：{path}")
    if not path.is_dir():
        return
    for dirpath, dirnames, filenames in os.walk(path, followlinks=False):
        for name in list(dirnames) + list(filenames):
            entry = Path(dirpath) / name
            if _is_reparse(entry):
                raise RuntimeError(f"目录内包含重解析点，已拒绝处理：{entry}")


def _copy2_retry(src: Path, dst: Path, attempts: int = 6) -> None:
    # 覆盖安装时旧进程刚被结束，文件句柄可能短暂未释放，重试避免整个安装失败。
    last: OSError | None = None
    for i in range(attempts):
        try:
            shutil.copy2(src, dst)
            return
        except PermissionError as exc:
            last = exc
            time.sleep(0.4 * (i + 1))
    if last is not None:
        raise last


def copy_file(src: Path, dst: Path, root: Path | None = None) -> None:
    _assert_target_safe(root or dst.parent, dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    _assert_target_safe(root or dst.parent, dst)
    _copy2_retry(src, dst)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            block = fh.read(8 * 1024 * 1024)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def load_payload_manifest() -> dict:
    manifest_path = PAYLOAD_MANIFEST_PATH or (BUNDLE_DIR / PAYLOAD_MANIFEST_NAME)
    if not manifest_path.is_file():
        raise RuntimeError("安装包缺少完整性清单 payload_manifest.json，已拒绝安装")
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"安装包完整性清单损坏：{exc}")
    files = data.get("files") if isinstance(data, dict) else None
    if not isinstance(files, dict) or not files:
        raise RuntimeError("安装包完整性清单为空或格式错误")
    return data


def verify_payload() -> None:
    data = load_payload_manifest()
    files = data["files"]
    payload_root = PAYLOAD.resolve()
    if not payload_root.is_dir():
        raise RuntimeError(f"安装包缺少 payload 目录：{payload_root}")
    expected: set[str] = set()
    for rel, meta in files.items():
        if not isinstance(rel, str) or not isinstance(meta, dict):
            raise RuntimeError("安装包清单条目不合法")
        rel_path = Path(rel)
        if rel_path.is_absolute() or ".." in rel_path.parts or "\\" in rel or ":" in rel:
            raise RuntimeError(f"安装包清单包含非法路径：{rel}")
        target = (payload_root / rel_path).resolve()
        if not target.is_relative_to(payload_root):
            raise RuntimeError(f"安装包清单路径越界：{rel}")
        if not target.is_file():
            raise RuntimeError(f"安装包缺少文件：{rel}")
        if target.stat().st_size != int(meta.get("size", -1)):
            raise RuntimeError(f"安装包文件大小不符：{rel}")
        if _sha256_file(target) != str(meta.get("sha256") or ""):
            raise RuntimeError(f"安装包文件校验失败：{rel}")
        expected.add(str(rel_path).replace("\\", "/"))
    actual = {
        str(p.relative_to(payload_root)).replace("\\", "/")
        for p in payload_root.rglob("*")
        if p.is_file()
    }
    extra = actual - expected
    if extra:
        raise RuntimeError(f"安装包包含清单外文件：{sorted(extra)[0]}")


def copy_tree(src: Path, dst: Path, progress, log, root: Path | None = None) -> None:
    guard_root = root or dst
    _assert_target_safe(guard_root, dst)
    files = [p for p in src.rglob("*") if p.is_file()]
    total = len(files) or 1
    for i, src_file in enumerate(files, 1):
        rel = src_file.relative_to(src)
        target = dst / rel
        _assert_target_safe(guard_root, target)
        target.parent.mkdir(parents=True, exist_ok=True)
        # 升级时始终覆盖：仅凭大小与 mtime 判断会漏掉同尺寸同时间戳的篡改文件。
        _copy2_retry(src_file, target)
        if i % 5 == 0 or i == total:
            progress(0.34 + 0.52 * i / total)
    log(f"引擎文件：{total} 个")


def install(root: Path, progress, log, desktop_shortcut: bool = True) -> None:
    root = validate_install_root(root)
    verify_payload()
    log(f"安装位置：{root}")
    log("安装包完整性校验通过")
    exe_src = PAYLOAD / APP_EXE_NAME
    un_src = PAYLOAD / UNINSTALLER_NAME
    ffmpeg_src = PAYLOAD / "ffmpeg.exe"
    ffprobe_src = PAYLOAD / "ffprobe.exe"
    icon_src = PAYLOAD / "icon.ico"
    tela_src = PAYLOAD / "tela" / TELA_VERSION
    for need, label in (
        (exe_src, "主程序"), (un_src, "卸载程序"), (ffmpeg_src, "ffmpeg"),
        (ffprobe_src, "ffprobe"), (tela_src, "tela 引擎"),
    ):
        if not need.exists():
            raise RuntimeError(f"安装包缺少 {label}：{need}")

    progress(0.02)
    stop_processes(root)
    log("已停止运行中的 傲慢 与 tela 进程")

    app_dir = root / "client"
    data_dir = root / "data"
    models_dir = root / "models" / "tela"
    for d in (app_dir, data_dir / "logs", root / "tools" / "ffmpeg", root / "tela", models_dir):
        d.mkdir(parents=True, exist_ok=True)
    for sub in ("diffusion_models", "text_encoders", "vae", "loras"):
        (models_dir / sub).mkdir(parents=True, exist_ok=True)

    copy_file(exe_src, app_dir / APP_EXE_NAME, root)
    # 覆盖升级到新版本后，清掉旧版本主程序，避免 client 目录里留下多个可执行文件
    for old_exe in app_dir.glob("傲慢*.exe"):
        if old_exe.name != APP_EXE_NAME:
            if _is_reparse(old_exe):
                raise RuntimeError(f"旧版本主程序是重解析点，已拒绝清理：{old_exe}")
            try:
                old_exe.unlink()
            except OSError:
                pass
    progress(0.18)
    log("主程序已复制")
    copy_file(un_src, root / UNINSTALLER_NAME, root)
    # 旧版本曾把卸载器放在 client 内，覆盖安装时顺手清理，避免残留旧卸载器
    old_uninstaller = app_dir / UNINSTALLER_NAME
    try:
        if old_uninstaller.exists() and not _is_reparse(old_uninstaller):
            old_uninstaller.unlink()
    except OSError:
        pass
    if icon_src.exists():
        copy_file(icon_src, app_dir / "icon.ico", root)
    progress(0.30)
    log("卸载程序已复制")
    copy_file(ffmpeg_src, root / "tools" / "ffmpeg" / "ffmpeg.exe", root)
    copy_file(ffprobe_src, root / "tools" / "ffmpeg" / "ffprobe.exe", root)
    progress(0.33)
    log("ffmpeg / ffprobe 已就绪")

    copy_tree(tela_src, root / "tela" / TELA_VERSION, progress, log, root)
    tela_root = root / "tela"
    for child in tela_root.iterdir():
        if child.name == TELA_VERSION:
            continue
        if _is_reparse(child):
            raise RuntimeError(f"tela 目录包含重解析点，已拒绝清理：{child}")
        if child.is_dir():
            _assert_tree_safe(child)
            shutil.rmtree(child)
        else:
            child.unlink()
    ffmpeg_in_tela = root / "tela" / TELA_VERSION / "bin" / "ffmpeg.exe"
    copy_file(ffmpeg_src, ffmpeg_in_tela, root)
    copy_file(ffprobe_src, root / "tela" / TELA_VERSION / "bin" / "ffprobe.exe", root)

    version_file = app_dir / "VERSION.txt"
    _assert_target_safe(root, version_file)
    version_file.write_text(
        f"名称：{APP_NAME}\n版本：V{VERSION}\n安装位置：{root}\n安装时间：{datetime.now().isoformat(timespec='seconds')}\n",
        encoding="utf-8",
    )
    _assert_target_safe(root, install_seal.seal_path(root))
    seal, token, key_blob = install_seal.create_seal(root)
    log("安装凭据已生成")
    progress(0.88)
    if desktop_shortcut:
        create_shortcuts(root)
        log("桌面与开始菜单快捷方式已创建")
    else:
        remove_shortcuts(root)
    register_uninstall(root, seal, token, key_blob)
    log("卸载登记已完成")
    progress(1.0)
    log("安装完成")


def launch_app(root: Path) -> None:
    exe = root / "client" / APP_EXE_NAME
    if exe.exists():
        try:
            os.startfile(str(exe))  # type: ignore[attr-defined]
        except AttributeError:
            subprocess.Popen([str(exe)], cwd=str(exe.parent))


def main() -> int:
    args = sys.argv[1:]
    silent = "--silent" in args
    root = detect_root()
    if "--root" in args:
        idx = args.index("--root")
        if idx + 1 < len(args):
            root = Path(args[idx + 1])

    if silent:
        def progress(p: float) -> None:
            print(f"PROGRESS {int(p * 100)}%", flush=True)

        def log(msg: str) -> None:
            print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)

        try:
            install(root, progress, log, desktop_shortcut="--no-shortcut" not in args)
            return 0
        except Exception as exc:
            log(f"安装失败：{exc}")
            return 1

    from PySide6.QtCore import QThread, Qt, Signal
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import (
        QApplication, QCheckBox, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit,
        QProgressBar, QPushButton, QVBoxLayout, QWidget,
    )

    class Worker(QThread):
        progressSig = Signal(int)
        logSig = Signal(str)
        doneSig = Signal(bool, str)

        def __init__(self, root_dir: Path, shortcut: bool) -> None:
            super().__init__()
            self.root_dir = root_dir
            self.shortcut = shortcut

        def run(self) -> None:
            try:
                install(self.root_dir, lambda p: self.progressSig.emit(int(p * 100)), self.logSig.emit, self.shortcut)
                self.doneSig.emit(True, "")
            except Exception as exc:
                self.doneSig.emit(False, str(exc))

    class InstallerWindow(QWidget):
        def __init__(self) -> None:
            super().__init__()
            self.setWindowTitle(f"{APP_NAME} · V{VERSION} 安装程序")
            self.resize(700, 560)
            self.worker = None
            ico = PAYLOAD / "icon.ico"
            if ico.exists():
                self.setWindowIcon(QIcon(str(ico)))
            self.setStyleSheet(
                "QWidget{background:#120b19;color:#f4e9d8;font-family:'Microsoft YaHei UI';font-size:14px;}"
                "QLabel#title{font-size:30px;font-weight:700;color:#f6d79c;}"
                "QLabel#sub{color:#c9b7d9;}"
                "QLabel#path{background:#1d1427;border:1px solid #4a3559;border-radius:8px;padding:10px;color:#f0dfc4;}"
                "QCheckBox{spacing:8px;color:#e9dcf2;}"
                "QPushButton{background:#e9c17a;color:#221308;border:none;border-radius:10px;padding:12px 24px;font-weight:700;font-size:15px;}"
                "QPushButton:disabled{background:#57452d;color:#a79b8c;}"
                "QPushButton#ghost{background:#2a1f36;color:#e6d5bb;border:1px solid #5a466c;}"
                "QProgressBar{border:1px solid #5a466c;border-radius:6px;text-align:center;background:#1a1223;height:22px;}"
                "QProgressBar::chunk{background:#d7a6ff;border-radius:5px;}"
                "QPlainTextEdit{background:#0d0813;border:1px solid #3b2d4a;border-radius:8px;color:#bfaecf;font-size:12px;}"
            )
            layout = QVBoxLayout(self)
            layout.setContentsMargins(34, 30, 34, 26)
            layout.setSpacing(12)
            title = QLabel(f"{APP_NAME}  V{VERSION}")
            title.setObjectName("title")
            layout.addWidget(title)
            sub = QLabel("MiniMax H3 本地创作桌面客户端 · 低显存调优版\n覆盖安装会保留已有作品、设置与模型；首次安装的模型约 49.8 GB，可在应用内「模型」页下载。")
            sub.setObjectName("sub")
            sub.setWordWrap(True)
            layout.addWidget(sub)
            path_label = QLabel(f"安装位置：{root}"
                                 + ("\n检测到已安装版本，本次将执行覆盖安装。" if any((root / "client").glob("傲慢*.exe")) else ""))
            path_label.setObjectName("path")
            path_label.setWordWrap(True)
            layout.addWidget(path_label)
            self.cb_shortcut = QCheckBox("创建桌面与开始菜单快捷方式")
            self.cb_shortcut.setChecked(True)
            self.cb_launch = QCheckBox("安装完成后启动 傲慢")
            self.cb_launch.setChecked(True)
            layout.addWidget(self.cb_shortcut)
            layout.addWidget(self.cb_launch)
            self.bar = QProgressBar()
            self.bar.setRange(0, 100)
            self.bar.setValue(0)
            layout.addWidget(self.bar)
            self.status = QLabel("准备就绪")
            self.status.setObjectName("sub")
            layout.addWidget(self.status)
            self.logbox = QPlainTextEdit()
            self.logbox.setReadOnly(True)
            self.logbox.setMaximumHeight(110)
            layout.addWidget(self.logbox)
            row = QHBoxLayout()
            row.addStretch(1)
            self.btn_install = QPushButton("开始安装")
            self.btn_install.clicked.connect(self.start_install)
            self.btn_exit = QPushButton("退出")
            self.btn_exit.setObjectName("ghost")
            self.btn_exit.clicked.connect(self.close)
            row.addWidget(self.btn_exit)
            row.addWidget(self.btn_install)
            layout.addLayout(row)

        def append_log(self, msg: str) -> None:
            self.logbox.appendPlainText(msg)
            self.status.setText(msg)

        def start_install(self) -> None:
            self.btn_install.setEnabled(False)
            self.btn_exit.setEnabled(False)
            self.cb_shortcut.setEnabled(False)
            self.cb_launch.setEnabled(False)
            self.worker = Worker(root, self.cb_shortcut.isChecked())
            self.worker.progressSig.connect(self.bar.setValue)
            self.worker.logSig.connect(self.append_log)
            self.worker.doneSig.connect(self.finished_install)
            self.worker.start()

        def finished_install(self, ok: bool, err: str) -> None:
            if ok:
                self.status.setText("安装完成")
                self.btn_install.setText("完成")
                self.btn_install.clicked.disconnect()
                self.btn_install.clicked.connect(self.close)
                self.btn_install.setEnabled(True)
                self.btn_exit.setEnabled(True)
                if self.cb_launch.isChecked():
                    launch_app(root)
                QMessageBox.information(self, "安装完成", f"{APP_NAME} V{VERSION} 已安装到：\n{root / 'client'}")
            else:
                self.append_log(f"安装失败：{err}")
                QMessageBox.critical(self, "安装失败", err)
                self.btn_install.setEnabled(True)
                self.btn_exit.setEnabled(True)

        def closeEvent(self, event) -> None:
            if self.worker is not None and self.worker.isRunning():
                QMessageBox.information(self, "正在安装", "安装正在进行，请等待完成后再关闭。")
                event.ignore()
            else:
                event.accept()

    app = QApplication(sys.argv)
    win = InstallerWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
