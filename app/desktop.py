#!/usr/bin/env python3
"""傲慢 AOMAN 桌面客户端：内嵌本地服务 + Qt WebEngine 界面。"""
from __future__ import annotations

import hashlib
import html
import os
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
from pathlib import Path


def _boot_log(message: str) -> None:
    target = None if getattr(sys, "frozen", False) else os.environ.get("AOMAN_BOOT_LOG")
    if not target:
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("TEMP") or "."
        target = os.path.join(base, "Aoman", "desktop-boot.log")
    try:
        path = Path(target)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {message}\n")
    except Exception:
        pass


def _bootstrap_env() -> Path:
    frozen = bool(getattr(sys, "frozen", False))
    if frozen:
        base = Path(sys._MEIPASS)  # type: ignore[attr-defined]
        app_dir = base
        exe_dir = Path(sys.executable).resolve().parent
        # 安装布局为 <root>/client/<exe>；否则视为未安装的 payload 运行，使用用户目录。
        root = exe_dir.parent if exe_dir.name.lower() == "client" else (
            Path(os.environ.get("LOCALAPPDATA") or str(Path.home())) / "Aoman"
        )
        os.environ["AOMAN_ROOT"] = str(root)
    else:
        app_dir = Path(__file__).resolve().parent
        if not os.environ.get("AOMAN_ROOT"):
            candidates = []
            candidates.append(app_dir.parent)
            candidates.append(app_dir.parent.parent)
            candidates.append(Path(os.environ.get("LOCALAPPDATA") or str(Path.home())) / "Aoman")
            for cand in candidates:
                try:
                    if any((cand / n).exists() for n in ("models", "data", "tela", "client")):
                        os.environ["AOMAN_ROOT"] = str(cand)
                        break
                except OSError:
                    pass
    os.environ["AOMAN_APP_DIR"] = str(app_dir)
    return app_dir


APP_DIR = _bootstrap_env()
BACKEND_DIR = APP_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

try:
    from PySide6.QtCore import Qt, QTimer, QUrl  # noqa: E402
    from PySide6.QtNetwork import QLocalServer, QLocalSocket  # noqa: E402
    from PySide6.QtGui import QColor, QFont, QIcon  # noqa: E402
    from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings  # noqa: E402
    from PySide6.QtWebEngineWidgets import QWebEngineView  # noqa: E402
    from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox  # noqa: E402

    from version import DISPLAY_NAME as APP_NAME, VERSION  # noqa: E402
    import server as backend  # noqa: E402
    import webengine_policy  # noqa: E402
except Exception:
    _boot_log("startup import failed:\n" + traceback.format_exc())
    if not getattr(sys, "frozen", False):
        raise
    raise SystemExit(1)

DEFAULT_PORT = 17900
PORT_SCAN = range(17900, 17931)
_single_instance_server = None
_BACKEND_REF = None


def _acquire_single_instance() -> bool:
    global _single_instance_server
    key = hashlib.sha1(str(backend.ROOT).lower().encode("utf-8")).hexdigest()[:12]
    name = f"AomanDesktop-{key}"
    probe = QLocalSocket()
    probe.connectToServer(name)
    if probe.waitForConnected(200):
        probe.abort()
        return False
    probe.abort()
    QLocalServer.removeServer(name)
    server = QLocalServer()
    if not server.listen(name):
        # 实例锁失败不阻止用户使用应用，避免残留命名管道造成无法启动
        _boot_log("single-instance listen failed: " + server.errorString())
        return True
    _single_instance_server = server
    return True


def _listen_port() -> tuple[object, object, int, str] | None:
    """直接在端口区间内独占绑定，避免先探测后绑定的 TOCTOU 窗口。"""
    for p in PORT_SCAN:
        try:
            httpd, state = backend.start_server(p)
        except OSError:
            continue
        return httpd, state, p, str(getattr(state, "api_token", ""))
    return None


class AomanPage(QWebEnginePage):
    def __init__(self, parent=None, allowed_port: int | None = None):
        super().__init__(parent)
        self.allowed_port = allowed_port

    def acceptNavigationRequest(self, url: QUrl, nav_type, is_main_frame: bool) -> bool:  # noqa: N802
        if not is_main_frame:
            return super().acceptNavigationRequest(url, nav_type, is_main_frame)
        if url.scheme() in ("http", "https"):
            if (
                self.allowed_port is not None
                and url.host() == "127.0.0.1"
                and url.port() == self.allowed_port
            ):
                return True
            if nav_type == getattr(QWebEnginePage, "NavigationTypeLinkClicked", None):
                import webbrowser

                webbrowser.open(url.toString())
            return False
        return False


class MainWindow(QMainWindow):
    def __init__(self, url: str | None, error_html: str | None = None, allowed_port: int | None = None,
                 fallback_mode: str = "") -> None:
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} · MiniMax H3 Studio")
        icon_path = APP_DIR / "assets" / "icon.ico"
        if not icon_path.exists():
            icon_path = APP_DIR / "assets" / "icon.png"
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))
        self.resize(1460, 930)
        self.setMinimumSize(1180, 720)
        self.setStyleSheet("background:#0a0610;")
        self.view = QWebEngineView(self)
        self.page = AomanPage(self.view, allowed_port=allowed_port)
        self.view.setPage(self.page)
        settings = self.view.settings()
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalStorageEnabled, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.PlaybackRequiresUserGesture, False)
        settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.FullScreenSupportEnabled, True)
        self.setCentralWidget(self.view)
        self._url = url or ""
        self._loaded = False
        self._fallback_mode = fallback_mode
        self._load_failures = 0
        self.view.loadFinished.connect(self._on_load)
        if error_html is not None:
            self.view.setHtml(error_html, QUrl("about:blank"))
        elif url:
            self.view.setUrl(QUrl(url))

    def _on_load(self, ok: bool) -> None:
        if ok:
            self._loaded = True
            self._load_failures = 0
            return
        self._loaded = False
        if not self._url:
            return
        self._load_failures += 1
        # 连续失败两次才降级：硬件+沙箱 -> 硬件无沙箱 -> 软件渲染，避免默认走 CPU 光栅。
        if self._fallback_mode and self._load_failures >= 2:
            self._relaunch_with_fallback(self._fallback_mode)
            return
        QTimer.singleShot(1200, lambda: self.view.setUrl(QUrl(self._url)))

    def _relaunch_with_fallback(self, next_mode: str) -> None:
        global _single_instance_server, _BACKEND_REF
        _boot_log(f"page load failed twice, relaunching webengine mode={next_mode}")
        need_resume = False
        ref = _BACKEND_REF
        if ref is not None:
            httpd, state = ref
            proc = getattr(state.engine, "proc", None)
            need_resume = bool(
                proc is not None and proc.poll() is None and not state.settings.get("autoStartEngine")
            )
            # 先停掉旧后端与引擎，子进程按原状态重新拉起，避免引擎变成孤儿进程。
            try:
                backend.stop_server(httpd, state)
            except Exception:
                _boot_log("fallback stop_server error:\n" + traceback.format_exc())
            _BACKEND_REF = None
        try:
            if _single_instance_server is not None:
                _single_instance_server.close()
        except Exception:
            pass
        key = hashlib.sha1(str(backend.ROOT).lower().encode("utf-8")).hexdigest()[:12]
        QLocalServer.removeServer(f"AomanDesktop-{key}")
        marker = webengine_policy.restart_marker(next_mode)
        extra = ([marker] if marker else []) + (["--resume-engine"] if need_resume else [])
        if getattr(sys, "frozen", False):
            cmd = [sys.executable] + sys.argv[1:] + extra
        else:
            cmd = [sys.executable, str(Path(__file__).resolve())] + sys.argv[1:] + extra
        try:
            creationflags = 0x08000000 if os.name == "nt" else 0
            child_env = None
            if getattr(sys, "frozen", False):
                # 重新解压到独立临时目录，避免旧 bootloader 退出清理共享 _MEI 导致静态资源 404。
                child_env = os.environ.copy()
                for key in (
                    "_MEIPASS2", "_PYI_APPLICATION_HOME_DIR", "_PYI_ARCHIVE_FILE",
                    "_PYI_PARENT_PROCESS_LEVEL", "_PYI_SPLASH_IPC",
                ):
                    child_env.pop(key, None)
                child_env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
            subprocess.Popen(cmd, creationflags=creationflags, close_fds=True, env=child_env)
        except Exception:
            _boot_log("relaunch failed:\n" + traceback.format_exc())
            QTimer.singleShot(1200, lambda: self.view.setUrl(QUrl(self._url)))
            return
        QApplication.instance().quit()

    def is_page_loaded(self) -> bool:
        return self._loaded


def _selftest_capture(window: MainWindow, out_path: str, delay_ms: int) -> None:
    def do_capture() -> None:
        try:
            pix = window.grab()
            if not pix.isNull():
                pix.save(out_path)
                _boot_log(f"selftest saved {out_path} {pix.width()}x{pix.height()}")
                print(f"SELFTEST saved {out_path} {pix.width()}x{pix.height()}")
            else:
                _boot_log("selftest window.grab() returned empty image")
                print("SELFTEST window.grab() returned empty image")
        except Exception as exc:  # pragma: no cover - diagnostics only
            _boot_log("selftest capture failed: " + repr(exc))
            print("SELFTEST capture failed:", exc)
        window.close()
        QApplication.instance().quit()

    waited = [0]

    def wait_and_capture() -> None:
        waited[0] += 400
        ready = window.is_page_loaded() and waited[0] >= delay_ms
        if ready or waited[0] >= delay_ms + 30000:
            do_capture()
        else:
            QTimer.singleShot(400, wait_and_capture)

    # 给引擎加载阶段的首次渲染留出时间，避免冷启动截图落在空白帧上
    QTimer.singleShot(400, wait_and_capture)


def main() -> int:
    args = sys.argv[1:]
    safe_args = [str(a).replace("\r", " ").replace("\n", " ") for a in args]
    _boot_log(f"main start frozen={getattr(sys, 'frozen', False)} app_dir={APP_DIR} args={safe_args}")
    selftest_path = None
    selftest_delay = 6000
    if "--selftest" in args:
        idx = args.index("--selftest")
        if idx + 1 < len(args):
            selftest_path = args[idx + 1]
        for i, arg in enumerate(args):
            if arg == "--selftest-delay" and i + 1 < len(args):
                try:
                    selftest_delay = max(0, int(args[i + 1]))
                except ValueError:
                    selftest_delay = 6000

    QApplication.setApplicationName(APP_NAME)
    QApplication.setApplicationVersion(VERSION)
    # 默认硬件合成（保留沙箱）；仅在加载失败或显式要求时降级，不能把软件光栅当默认。
    webengine_mode = webengine_policy.resolve_mode(args)
    webengine_flags = webengine_policy.flags_for_mode(webengine_mode)
    webengine_fallback = webengine_policy.next_fallback(webengine_mode)
    if webengine_flags:
        os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = webengine_flags
    else:
        os.environ.pop("QTWEBENGINE_CHROMIUM_FLAGS", None)
    _boot_log(
        f"webengine mode={webengine_mode} flags={webengine_flags or '(default)'} "
        f"fallback={webengine_fallback or 'none'} softwareRenderEnv={os.environ.get(webengine_policy.SOFTWARE_ENV, '')!r}"
    )
    app = QApplication(sys.argv)
    app.setFont(QFont("Microsoft YaHei UI", 10))
    _boot_log(f"QApplication ready webengine mode={webengine_mode}")
    if not _acquire_single_instance():
        _boot_log("another instance is already running")
        if selftest_path:
            print("SELFTEST aborted: another instance is already running")
            return 2
        QMessageBox.information(None, APP_NAME, "傲慢已在运行。\n请切换到已打开的窗口。")
        return 0

    backend_ref = None
    backend_state = None
    port = None
    api_token = ""
    bound = _listen_port()
    if bound is not None:
        httpd, state, port, api_token = bound
        backend_ref = (httpd, state)
        backend_state = state
        globals()["_BACKEND_REF"] = backend_ref
    if port is None:
        error_html = f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>{html.escape(APP_NAME)}</title></head>
<body style="margin:0;background:#0a0610;color:#f4e8d6;font-family:'Microsoft YaHei UI',sans-serif;display:flex;align-items:center;justify-content:center;height:100vh">
<div style="max-width:620px;padding:36px;border:1px solid #6b4a2f;border-radius:18px;background:#17101d">
<h1 style="margin:0 0 14px;font-size:24px;color:#f6c27a">无法启动本地服务</h1>
<p style="line-height:1.8;color:#cdbfd4">端口 {PORT_SCAN.start}–{PORT_SCAN.stop - 1} 都被其他程序占用。请关闭占用这些端口的程序后重新打开傲慢。</p>
</div></body></html>"""
        url = None
        allowed_port = None
    else:
        url = f"http://127.0.0.1:{port}/#token={urllib.parse.quote(api_token, safe='')}"
        allowed_port = port
        error_html = None
    _boot_log(f"backend ready port={port}")

    window = MainWindow(url, error_html=error_html, allowed_port=allowed_port,
                        fallback_mode=webengine_fallback)
    window.show()
    window.raise_()
    window.activateWindow()
    _boot_log("window shown")
    if "--resume-engine" in args and backend_state is not None:
        threading.Thread(target=backend_state.engine.start, name="aoman-engine-resume", daemon=True).start()

    if selftest_path:
        _selftest_capture(window, selftest_path, selftest_delay)

    def _shutdown() -> None:
        global _BACKEND_REF
        _boot_log("shutdown requested")
        # aboutToQuit 内的停止流程是同步阻塞的，看门狗必须在进入前启动才能兜底。
        dog = threading.Timer(12.0, lambda: os._exit(0))
        dog.daemon = True
        dog.start()
        ref = _BACKEND_REF
        _BACKEND_REF = None
        if ref is not None:
            httpd, state = ref
            try:
                backend.stop_server(httpd, state)
            except Exception:
                _boot_log("shutdown error:\n" + traceback.format_exc())
        _boot_log("shutdown complete")

    app.aboutToQuit.connect(_shutdown)
    code = app.exec()
    _boot_log(f"event loop exited code={code}")
    try:
        window.close()
    except Exception:
        pass
    return code


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        _boot_log("fatal:\n" + traceback.format_exc())
        if not getattr(sys, "frozen", False):
            raise
        raise SystemExit(1)
