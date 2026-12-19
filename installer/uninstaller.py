#!/usr/bin/env python3
"""傲慢 AOMAN 卸载程序：校验安装凭据，安全移除客户端、引擎与快捷方式。"""
from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
import time
import winreg
from datetime import datetime
from pathlib import Path

try:
    from version import DISPLAY_NAME as APP_NAME, UNINSTALLER_NAME, VERSION
    import install_seal
except ImportError:
    _cand = Path(__file__).resolve().parent.parent / "app" / "backend"
    if (_cand / "version.py").exists() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))
    from version import DISPLAY_NAME as APP_NAME, UNINSTALLER_NAME, VERSION
    import install_seal

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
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


def _windows_dir() -> Path:
    try:
        buf = ctypes.create_unicode_buffer(260)
        n = ctypes.windll.kernel32.GetWindowsDirectoryW(buf, 260)
        if 0 < n < 260:
            return Path(buf.value)
    except Exception:
        pass
    return Path((os.environ.get("SystemDrive") or "C:") + "\\") / "Windows"


def _powershell_exe() -> str:
    ps = _windows_dir() / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    if not ps.is_file():
        raise RuntimeError("未找到系统 PowerShell")
    return str(ps)


def detect_root() -> Path:
    self_dir = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent
    registered = read_install_registry().get("InstallLocation")
    if registered:
        return Path(str(registered))
    candidates = [self_dir.parent if self_dir.name.lower() == "client" else self_dir]
    candidates.extend((Path("D:/Aoman"), Path(os.environ.get("LOCALAPPDATA") or str(Path.home())) / "Aoman"))
    for cand in candidates:
        if (cand / "client" / "install.seal").is_file() or (cand / "client" / "VERSION.txt").is_file():
            return cand
    for cand in (Path("D:/Aoman"), Path(os.environ.get("LOCALAPPDATA") or str(Path.home())) / "Aoman"):
        if cand.exists():
            return cand
    return Path("D:/Aoman")


def run_ps(script: str, timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run(
        [_powershell_exe(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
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


def remove_registry() -> None:
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, REGISTRY_KEY)
    except FileNotFoundError:
        pass
    except OSError:
        pass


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


def validate_root(root: Path) -> Path:
    try:
        resolved = root.resolve()
    except OSError as exc:
        raise ValueError(f"无效的卸载目录：{root}（{exc}）")
    if len(resolved.parts) <= 1 or resolved == Path(resolved.anchor):
        raise ValueError(f"拒绝卸载磁盘根目录：{resolved}")
    if str(resolved).startswith(("\\\\", "//")):
        raise ValueError(f"拒绝卸载网络路径或设备路径：{resolved}")
    if _has_reparse_ancestor(resolved):
        raise ValueError(f"拒绝卸载包含重解析点的路径：{resolved}")
    try:
        home = Path.home().resolve()
        system_root = _windows_dir().resolve()
    except OSError:
        raise ValueError("无法校验目标目录")
    if resolved == home or resolved == system_root or resolved.is_relative_to(system_root):
        raise ValueError(f"拒绝卸载用户主目录或系统目录：{resolved}")
    registry = read_install_registry()
    location = str(registry.get("InstallLocation") or "")
    seal = str(registry.get("InstallSeal") or "")
    token = str(registry.get("InstallToken") or "")
    key_blob = str(registry.get("InstallKey") or "")
    if not location or not seal or not token or not key_blob:
        raise ValueError("缺少有效的卸载登记与安装凭据，已拒绝卸载")
    if install_seal.root_key(location) != install_seal.root_key(resolved):
        raise ValueError("卸载目录与安装登记不一致，已拒绝卸载")
    if not install_seal.verify_seal(resolved, seal, token, location, key_blob):
        raise ValueError("安装凭据校验失败，已拒绝卸载")
    return resolved


def _assert_tree_safe(path: Path) -> None:
    """删除前检查整棵目录树，任何一层出现符号链接或目录联接都拒绝继续。"""
    if not path.exists() and not _is_reparse(path):
        return
    if _is_reparse(path):
        raise RuntimeError(f"目录包含重解析点，已拒绝删除：{path}")
    if not path.is_dir():
        return
    for dirpath, dirnames, filenames in os.walk(path, followlinks=False):
        for name in list(dirnames) + list(filenames):
            entry = Path(dirpath) / name
            if _is_reparse(entry):
                raise RuntimeError(f"目录内包含重解析点，已拒绝删除：{entry}")


def uninstall(root: Path, remove_models: bool, remove_data: bool, progress, log) -> None:
    root = validate_root(root)
    log(f"卸载位置：{root}")
    for rel in ("client", "tela", "tools/ffmpeg", "tools", "cache", "data", "models"):
        _assert_tree_safe(root / rel)
    progress(0.05)
    stop_processes(root)
    log("已停止相关进程")
    progress(0.15)

    client_dir = root / "client"
    if client_dir.exists():
        if _is_reparse(client_dir):
            raise RuntimeError("客户端目录是重解析点，已拒绝删除")
        for _ in range(5):
            shutil.rmtree(client_dir, ignore_errors=True)
            if not client_dir.exists():
                break
            time.sleep(0.5)
        if client_dir.exists():
            raise RuntimeError("客户端文件被占用，未能删除；请关闭 傲慢 后重试")
        log("客户端文件已删除")

    tela_dir = root / "tela"
    if tela_dir.exists():
        if _is_reparse(tela_dir):
            raise RuntimeError("tela 目录是重解析点，已拒绝删除")
        for _ in range(5):
            shutil.rmtree(tela_dir, ignore_errors=True)
            if not tela_dir.exists():
                break
            time.sleep(0.6)
        if tela_dir.exists():
            raise RuntimeError("tela 引擎文件被占用，未能删除；请关闭相关程序后重试")
        log("tela 引擎已删除")
    tools_ff = root / "tools" / "ffmpeg"
    if tools_ff.exists():
        if _is_reparse(tools_ff):
            raise RuntimeError("ffmpeg 目录是重解析点，已拒绝删除")
        shutil.rmtree(tools_ff, ignore_errors=True)
        if tools_ff.exists():
            raise RuntimeError("ffmpeg 文件被占用，未能删除")
    tools_dir = root / "tools"
    if tools_dir.exists():
        try:
            tools_dir.rmdir()
        except OSError:
            pass
    cache_dir = root / "cache"
    if cache_dir.exists():
        if _is_reparse(cache_dir):
            raise RuntimeError("缓存目录是重解析点，已拒绝删除")
        shutil.rmtree(cache_dir, ignore_errors=True)
        if cache_dir.exists():
            raise RuntimeError("缓存目录未能删除")
        log("缓存已清理")
    progress(0.45)

    data_dir = root / "data"
    if remove_data and data_dir.exists():
        if _is_reparse(data_dir):
            raise RuntimeError("数据目录是重解析点，已拒绝删除")
        log("正在删除作品、上传与设置…")
        shutil.rmtree(data_dir, ignore_errors=True)
        if data_dir.exists():
            raise RuntimeError("作品与设置未能完全删除")
        log("作品与设置已删除")
    else:
        log("已保留作品、上传与设置（data）")
    progress(0.7)

    models_dir = root / "models"
    if remove_models and models_dir.exists():
        if _is_reparse(models_dir):
            raise RuntimeError("模型目录是重解析点，已拒绝删除")
        log("正在删除本地模型（约 50GB），请稍候…")
        shutil.rmtree(models_dir, ignore_errors=True)
        if models_dir.exists():
            raise RuntimeError("本地模型未能完全删除")
        log("本地模型已删除")
    else:
        log("已保留本地模型（models）")
    progress(0.95)
    remove_shortcuts(root)
    remove_registry()
    log("快捷方式与卸载登记已清理")
    try:
        root.rmdir()
    except OSError:
        pass
    progress(1.0)
    log("卸载完成")
    # 卸载器自身位于安装根目录，退出后再删除自己（以及空掉的根目录）
    self_exe = Path(sys.executable).resolve() if getattr(sys, "frozen", False) else (root / "卸载傲慢.exe")
    try:
        if self_exe.exists() and (self_exe.parent == root):
            script_self = (
                f"Start-Sleep -Seconds 2; "
                f"$p = Get-Process -Id {os.getpid()} -ErrorAction SilentlyContinue; "
                "if ($p) { try { $p.WaitForExit(180000) | Out-Null } catch {} }; "
                f"Remove-Item -LiteralPath {ps_quote(self_exe)} -Force -ErrorAction SilentlyContinue; "
                f"try {{ [System.IO.Directory]::Delete({ps_quote(root)}, $false) }} catch {{}}"
            )
            subprocess.Popen(
                [_powershell_exe(), "-NoProfile", "-WindowStyle", "Hidden", "-Command", script_self],
                creationflags=CREATE_NO_WINDOW, stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True,
            )
    except Exception:
        pass


def main() -> int:
    args = sys.argv[1:]
    silent = "--silent" in args
    remove_models = "--remove-models" in args
    remove_data = "--remove-data" in args
    root = detect_root()
    if "--root" in args:
        idx = args.index("--root")
        if idx + 1 < len(args):
            root = Path(args[idx + 1])
    try:
        root = validate_root(root)
    except ValueError as exc:
        if silent:
            print(f"[{datetime.now().strftime('%H:%M:%S')}] 卸载失败：{exc}", flush=True)
            return 1
        from PySide6.QtWidgets import QApplication, QMessageBox
        app = QApplication(sys.argv)
        QMessageBox.critical(None, "无法卸载", str(exc))
        return 1

    if silent:
        def progress(p: float) -> None:
            print(f"PROGRESS {int(p * 100)}%", flush=True)

        def log(msg: str) -> None:
            print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)

        try:
            uninstall(root, remove_models, remove_data, progress, log)
            return 0
        except Exception as exc:
            log(f"卸载失败：{exc}")
            return 1

    from PySide6.QtCore import QThread, Signal
    from PySide6.QtWidgets import (
        QApplication, QCheckBox, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit,
        QProgressBar, QPushButton, QVBoxLayout, QWidget,
    )

    class Worker(QThread):
        progressSig = Signal(int)
        logSig = Signal(str)
        doneSig = Signal(bool, str)

        def run(self) -> None:
            try:
                uninstall(root, remove_models, remove_data, lambda p: self.progressSig.emit(int(p * 100)), self.logSig.emit)
                self.doneSig.emit(True, "")
            except Exception as exc:
                self.doneSig.emit(False, str(exc))

    class UninstallerWindow(QWidget):
        def __init__(self) -> None:
            super().__init__()
            self.setWindowTitle(f"卸载 {APP_NAME}")
            self.resize(660, 500)
            self.worker = None
            self.setStyleSheet(
                "QWidget{background:#120b19;color:#f4e9d8;font-family:'Microsoft YaHei UI';font-size:14px;}"
                "QLabel#title{font-size:28px;font-weight:700;color:#f6d79c;}"
                "QLabel#sub{color:#c9b7d9;}"
                "QLabel#warn{color:#ffb4a8;}"
                "QCheckBox{spacing:8px;color:#e9dcf2;}"
                "QPushButton{background:#e9c17a;color:#221308;border:none;border-radius:10px;padding:12px 24px;font-weight:700;font-size:15px;}"
                "QPushButton:disabled{background:#57452d;color:#a79b8c;}"
                "QPushButton#ghost{background:#2a1f36;color:#e6d5bb;border:1px solid #5a466c;}"
                "QProgressBar{border:1px solid #5a466c;border-radius:6px;text-align:center;background:#1a1223;height:22px;}"
                "QProgressBar::chunk{background:#d7a6ff;border-radius:5px;}"
                "QPlainTextEdit{background:#0d0813;border:1px solid #3b2d4a;border-radius:8px;color:#bfaecf;font-size:12px;}"
            )
            layout = QVBoxLayout(self)
            layout.setContentsMargins(34, 28, 34, 24)
            layout.setSpacing(12)
            title = QLabel(f"卸载 {APP_NAME}")
            title.setObjectName("title")
            layout.addWidget(title)
            sub = QLabel(
                f"安装位置：{root}\n\n将移除客户端、tela 引擎、ffmpeg、快捷方式与卸载登记。\n"
                "默认保留本地模型与作品；只有勾选下方选项才会一并删除。"
            )
            sub.setObjectName("sub")
            sub.setWordWrap(True)
            layout.addWidget(sub)
            self.cb_models = QCheckBox("同时删除本地模型（约 50 GB，无法恢复）")
            self.cb_models.toggled.connect(self._update_warn)
            layout.addWidget(self.cb_models)
            self.cb_data = QCheckBox("同时删除作品、上传与设置（无法恢复）")
            self.cb_data.toggled.connect(self._update_warn)
            layout.addWidget(self.cb_data)
            self.warn = QLabel("")
            self.warn.setObjectName("warn")
            self.warn.setWordWrap(True)
            layout.addWidget(self.warn)
            self.bar = QProgressBar()
            self.bar.setRange(0, 100)
            layout.addWidget(self.bar)
            self.logbox = QPlainTextEdit()
            self.logbox.setReadOnly(True)
            self.logbox.setMaximumHeight(100)
            layout.addWidget(self.logbox)
            row = QHBoxLayout()
            row.addStretch(1)
            self.btn_uninstall = QPushButton("确认卸载")
            self.btn_uninstall.clicked.connect(self.confirm)
            self.btn_cancel = QPushButton("取消")
            self.btn_cancel.setObjectName("ghost")
            self.btn_cancel.clicked.connect(self.close)
            row.addWidget(self.btn_cancel)
            row.addWidget(self.btn_uninstall)
            layout.addLayout(row)

        def _update_warn(self) -> None:
            if self.cb_models.isChecked():
                self.warn.setText("注意：勾选后将永久删除约 50 GB 本地模型，需要重新下载才能使用。")
            else:
                self.warn.setText("")

        def confirm(self) -> None:
            extra = ""
            if self.cb_models.isChecked():
                extra += "\n· 删除本地模型（约 50 GB）"
            if self.cb_data.isChecked():
                extra += "\n· 删除作品、上传与设置"
            if not QMessageBox.question(
                self, "确认卸载", f"确定要卸载 {APP_NAME} 吗？{extra}\n\n卸载后无法直接恢复。",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            ) == QMessageBox.Yes:
                return
            self.btn_uninstall.setEnabled(False)
            self.btn_cancel.setEnabled(False)
            self.cb_models.setEnabled(False)
            self.cb_data.setEnabled(False)
            self.worker = Worker()
            self.worker.progressSig.connect(self.bar.setValue)
            self.worker.logSig.connect(self.logbox.appendPlainText)
            self.worker.doneSig.connect(self.finished)
            self.worker.start()

        def finished(self, ok: bool, err: str) -> None:
            if ok:
                QMessageBox.information(self, "卸载完成", f"{APP_NAME} 已卸载。")
                self.close()
            else:
                QMessageBox.critical(self, "卸载失败", err)
                self.btn_uninstall.setEnabled(True)
                self.btn_cancel.setEnabled(True)

        def closeEvent(self, event) -> None:
            if self.worker is not None and self.worker.isRunning():
                QMessageBox.information(self, "正在卸载", "卸载正在进行，请等待完成后再关闭。")
                event.ignore()
            else:
                event.accept()

    app = QApplication(sys.argv)
    win = UninstallerWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
