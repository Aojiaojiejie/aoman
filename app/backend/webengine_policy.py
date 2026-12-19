"""QtWebEngine 渲染后端选择策略（纯逻辑，供桌面壳与回归测试共用）。"""
from __future__ import annotations

import os
from collections.abc import Mapping, Sequence

MODE_HARDWARE = "hardware"
MODE_FALLBACK_NO_SANDBOX = "fallback-no-sandbox"
MODE_SOFTWARE = "software"

SOFTWARE_ENV = "AOMAN_SOFTWARE_RENDER"

# 仅在降级路径使用 --disable-gpu：默认硬件合成，软件光栅只作为最后兜底。
_MODE_FLAGS = {
    MODE_HARDWARE: "",
    MODE_FALLBACK_NO_SANDBOX: "--no-sandbox",
    MODE_SOFTWARE: "--no-sandbox --disable-gpu",
}
_NEXT_FALLBACK = {
    MODE_HARDWARE: MODE_FALLBACK_NO_SANDBOX,
    MODE_FALLBACK_NO_SANDBOX: MODE_SOFTWARE,
    MODE_SOFTWARE: "",
}


def _env_flag(env: Mapping[str, str], key: str) -> bool:
    return str(env.get(key, "")).strip().lower() in ("1", "true", "yes", "on")


def resolve_mode(args: Sequence[str] = (), env: Mapping[str, str] | None = None) -> str:
    env = os.environ if env is None else env
    if "--webengine-software" in args or _env_flag(env, SOFTWARE_ENV):
        return MODE_SOFTWARE
    if "--webengine-fallback" in args:
        return MODE_FALLBACK_NO_SANDBOX
    return MODE_HARDWARE


def flags_for_mode(mode: str) -> str:
    return _MODE_FLAGS.get(mode, "")


def next_fallback(mode: str) -> str:
    return _NEXT_FALLBACK.get(mode, "")


def restart_marker(mode: str) -> str:
    if mode == MODE_FALLBACK_NO_SANDBOX:
        return "--webengine-fallback"
    if mode == MODE_SOFTWARE:
        return "--webengine-software"
    return ""
