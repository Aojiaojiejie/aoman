#!/usr/bin/env python3
"""傲慢 AOMAN 本地服务：引擎管理、模型校验/下载、任务队列、片库与网页界面。"""
from __future__ import annotations

import argparse
import ctypes
import hmac
import json
import mimetypes
import os
import platform
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

try:
    from version import (
        APP_NAME, LONG_VIDEO_FRAMES, LONG_VIDEO_WINDOW_BLEND, LONG_VIDEO_WINDOW_FRAMES,
        LONG_VIDEO_WINDOW_OVERLAP, LONG_VIDEO_WINDOW_ROPE, TELA_EXE_SHA256, VERSION,
    )
except ImportError:  # running a vendored single-file copy
    VERSION = "1.5"
    APP_NAME = "傲慢"
    TELA_EXE_SHA256 = ""
    LONG_VIDEO_FRAMES = 362
    LONG_VIDEO_WINDOW_FRAMES = 124
    LONG_VIDEO_WINDOW_OVERLAP = 22
    LONG_VIDEO_WINDOW_BLEND = "pin"
    LONG_VIDEO_WINDOW_ROPE = "local"

try:
    import prompt_ai
    import secret_store
except ImportError:
    prompt_ai = None  # type: ignore[assignment]
    secret_store = None  # type: ignore[assignment]
IS_WIN = os.name == "nt"
CREATE_NO_WINDOW = 0x08000000 if IS_WIN else 0
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self'; "
    "img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; "
    "font-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
)
MAX_CONNECTIONS = 32
HANDLER_TIMEOUT = 15
_RID_RE = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{6}$")
_VERIFY_LOCK = threading.Lock()
if getattr(sys, "frozen", False):
    APP_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
else:
    APP_DIR = Path(os.environ.get("AOMAN_APP_DIR") or Path(__file__).resolve().parent.parent)


def _frozen_root() -> Path:
    exe_dir = Path(sys.executable).resolve().parent
    if exe_dir.name.lower() == "client":
        return exe_dir.parent
    return Path(os.environ.get("LOCALAPPDATA") or str(Path.home())) / "Aoman"


def _resolve_root() -> Path:
    if getattr(sys, "frozen", False):
        return _frozen_root()
    env = os.environ.get("AOMAN_ROOT")
    if env:
        return Path(env)
    for candidate in (APP_DIR.parent, APP_DIR.parent.parent):
        try:
            if any((candidate / name).exists() for name in ("models", "data", "tela")):
                return candidate
        except OSError:
            pass
    local = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(local) / "Aoman"


ROOT = _resolve_root()
DATA_DIR = ROOT / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
OUTPUT_DIR = DATA_DIR / "outputs"
LOG_DIR = DATA_DIR / "logs"
WORK_DIR = DATA_DIR / "tela-work"
WEB_DIR = APP_DIR / "web"
ASSET_DIR = APP_DIR / "assets"
SETTINGS_PATH = DATA_DIR / "settings.json"
LIBRARY_PATH = DATA_DIR / "library.json"
VERIFY_PATH = DATA_DIR / "verify.json"
AI_KEY_PATH = DATA_DIR / "ai_key.dat"
_OPTIMIZE_LOCK = threading.Lock()

MODEL_SPECS = [
    {
        "key": "dit",
        "label": "主模型 · 混合 INT8",
        "note": "b25–49 Ref2VA 融合 FL2VA，保留双模式",
        "rel": "diffusion_models/minimax_h3_hybrid_fl2va_ref2va_b25-49-int8.safetensors",
        "size": 20970379632,
        "sha256": "a629cfea8d89a071b140c6e1935dc9a23e72de6badc18975a2bb9e6d1423d76d",
        "url": "https://www.modelscope.cn/api/v1/models/alex191/minimax_h3_hybrid_fl2va_ref2va_b25-49-int8.safetensors/repo?Revision=master&FilePath=minimax_h3_hybrid_fl2va_ref2va_b25-49-int8.safetensors&download=true",
    },
    {
        "key": "text",
        "label": "文本编码器 · Qwen3-VL 32B INT8",
        "note": "原版配套 INT8 ConvRot 文本编码器",
        "rel": "text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
        "size": 27141342152,
        "sha256": "bc2ced0fbea64757fa9acddccfc0b3f4819d1dcf1da6c124d690d368be283923",
        "url": "https://www.modelscope.cn/api/v1/models/AI25266782/qwen3vl_32b_minimax_h3_int8_convrot.safetensors/repo?Revision=master&FilePath=qwen3vl_32b_minimax_h3_int8_convrot.safetensors&download=true",
    },
    {
        "key": "video_vae",
        "label": "视频 VAE · INT8",
        "note": "视频解码 VAE（INT8 ConvRot）",
        "rel": "vae/minimax_h3_video_vae_int8_convrot.safetensors",
        "size": 2811065184,
        "sha256": "52a2c8c73583c86e4f41cdcce3a6ad0ea562987bc0bf3d60a0cef5f5c8e60c0e",
        "url": "https://www.modelscope.cn/api/v1/models/sunwenkun/MiniMax-H3/repo?Revision=master&FilePath=minimax_h3_video_vae_int8_convrot.safetensors&download=true",
    },
    {
        "key": "audio_vae",
        "label": "音频 VAE · FP32",
        "note": "音画同步生成所需",
        "rel": "vae/minimax_h3_audio_vae_fp32.safetensors",
        "size": 605254808,
        "sha256": "8e505d95dd1561d47abd43d4238fd40d9bb1ae9e147ed0a4cba778d76ae4db48",
        "url": "https://www.modelscope.cn/api/v1/models/sunwenkun/MiniMax-H3/repo?Revision=master&FilePath=minimax_h3_audio_vae_fp32.safetensors&download=true",
    },
    {
        "key": "lora",
        "label": "DMAD 四步加速 LoRA",
        "note": "4 步 / 8 步低显存调优核心，fold 融合加载",
        "rel": "loras/dmad_minimax_h3_4step_full_critic_comfyui.safetensors",
        "size": 1956195976,
        "sha256": "d3ee9f599ef1ac2d76850e90372ce9064fdc2c16e7f3de6a7ba9bc90cb91eb1b",
        "url": "https://www.modelscope.cn/api/v1/models/ZhengmingYu-Community/DMAD/repo?Revision=master&FilePath=minimax_h3%2Fdmad_minimax_h3_4step_full_critic_comfyui.safetensors&download=true",
    },
]

SIZE_PRESETS = ["1344x768", "768x1344", "736x1312", "1280x704"]
FRAME_PRESETS = [73, 124, 209, LONG_VIDEO_FRAMES]
UPLOAD_KINDS = {
    "image": ("images", {".png", ".jpg", ".jpeg", ".webp", ".bmp"}),
    "video": ("videos", {".mp4", ".mov", ".webm", ".mkv"}),
    "audio": ("audios", {".wav", ".mp3", ".flac", ".m4a", ".ogg"}),
}
MAX_UPLOAD_BYTES = 800 * 1024 * 1024
TERMINAL = {"completed", "failed"}


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def fmt_gb(num_bytes: float) -> str:
    return f"{num_bytes / (1024 ** 3):.2f} GB"


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _stderr(text: str) -> None:
    # 冻结窗口模式下 sys.stderr 可能为 None，诊断输出失败不能拖垮错误响应。
    if sys.stderr is not None:
        try:
            sys.stderr.write(text)
        except Exception:
            pass


def _has_control_chars(value: str) -> bool:
    return any(ord(ch) < 32 or ord(ch) == 127 for ch in value)


def find_tela_exe(configured: str) -> Path:
    trusted = _resolve_inside(configured, ROOT / "tela")
    if trusted and trusted.is_file():
        return trusted
    for cand in sorted((ROOT / "tela").rglob("tela.exe")) if (ROOT / "tela").exists() else []:
        if _resolve_inside(str(cand), ROOT / "tela"):
            return cand
    return Path(_default_tela_exe())


def _resolve_inside(value: str, base: Path) -> Path | None:
    """Resolve a local absolute path only when it stays inside the trusted base."""
    try:
        raw = Path(str(value).strip())
        if not raw.is_absolute():
            return None
        text = str(raw)
        if _has_control_chars(text) or text.startswith(("\\\\?\\", "\\\\.\\", "//?/", "//./")):
            return None
        resolved = raw.resolve(strict=False)
        base_resolved = base.resolve(strict=False)
        if resolved == base_resolved or not resolved.is_relative_to(base_resolved):
            return None
        return resolved
    except (OSError, ValueError):
        return None


def _trusted_models_dir(value: str) -> str:
    trusted = _resolve_inside(value, ROOT / "models")
    return str(trusted) if trusted else str(ROOT / "models" / "tela")


def _default_tela_exe() -> str:
    for p in (
        ROOT / "tela" / "v0.5.21-cu134" / "tela.exe",
        ROOT / "tela" / "v0.5.21-cu134" / "bin" / "tela.exe",
        ROOT / "tela" / "tela.exe",
    ):
        if p.is_file():
            return str(p)
    return str(ROOT / "tela" / "v0.5.21-cu134" / "tela.exe")


def default_settings() -> dict:
    return {
        "telaExe": _default_tela_exe(),
        "modelsDir": str(ROOT / "models" / "tela"),
        "checkpoint": "minimax_h3_hybrid_fl2va_ref2va_b25-49-int8.safetensors",
        "lora": "dmad_minimax_h3_4step_full_critic_comfyui.safetensors",
        "loraStrength": 1.0,
        "attnFp4": True,
        "telaPort": 8765,
        "vramBudget": "6gb",
        "ramBudget": "",
        "autoStartEngine": True,
        "defaultSteps": 4,
        "defaultSize": "1344x768",
        "defaultFrames": 124,
        "defaultAudio": "generate",
    }


def _coerce_bool(value, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        low = value.strip().lower()
        if low in ("true", "1", "yes", "on"):
            return True
        if low in ("false", "0", "no", "off"):
            return False
    return default


def normalize_settings(raw: dict) -> dict:
    out = default_settings()
    if isinstance(raw, dict):
        for key in out:
            if key in raw:
                out[key] = raw[key]
    for key in ("telaExe", "modelsDir", "checkpoint", "lora"):
        out[key] = str(out[key] or "").strip()
    try:
        out["telaPort"] = max(1024, min(65535, int(out["telaPort"])))
    except (TypeError, ValueError):
        out["telaPort"] = 8765
    if str(out["vramBudget"]) not in ("", "4gb", "6gb", "8gb"):
        out["vramBudget"] = "6gb"
    if str(out["ramBudget"]) not in ("", "8gb", "12gb", "16gb"):
        out["ramBudget"] = ""
    if out["defaultSteps"] not in (4, 8):
        out["defaultSteps"] = 4
    if out["defaultSize"] not in SIZE_PRESETS:
        out["defaultSize"] = "1344x768"
    if out["defaultFrames"] not in FRAME_PRESETS:
        out["defaultFrames"] = 124
    if out["defaultAudio"] not in ("generate", "none"):
        out["defaultAudio"] = "generate"
    try:
        out["loraStrength"] = max(0.1, min(2.0, float(out["loraStrength"])))
    except (TypeError, ValueError):
        out["loraStrength"] = 1.0
    out["autoStartEngine"] = _coerce_bool(out["autoStartEngine"], True)
    out["attnFp4"] = _coerce_bool(out["attnFp4"], True)
    # 运行时不接受界面传入的任意可执行文件/模型路径，始终约束在安装根目录内。
    tela_exe = _resolve_inside(out["telaExe"], ROOT / "tela")
    out["telaExe"] = str(tela_exe) if tela_exe and tela_exe.is_file() else _default_tela_exe()
    out["modelsDir"] = _trusted_models_dir(out["modelsDir"])
    return out


def load_settings() -> dict:
    raw = None
    if SETTINGS_PATH.exists():
        try:
            raw = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
        except Exception:
            raw = None
    return normalize_settings(raw or {})


def save_settings(settings: dict) -> None:
    atomic_write(SETTINGS_PATH, json.dumps(settings, ensure_ascii=False, indent=2))


def ai_key_configured() -> bool:
    if secret_store is None:
        return False
    return bool(secret_store.read_secret(AI_KEY_PATH))


def save_ai_key(value: str) -> None:
    if prompt_ai is None or secret_store is None:
        raise ApiError(500, "AI 模块不可用")
    try:
        key = prompt_ai.validate_api_key(value)
    except prompt_ai.PromptAiError as exc:
        raise ApiError(400, str(exc))
    try:
        secret_store.write_secret(AI_KEY_PATH, key)
    except OSError:
        raise ApiError(500, "无法在本机保存 API Key")


def clear_ai_key() -> None:
    if secret_store is not None:
        secret_store.clear_secret(AI_KEY_PATH)


def optimize_prompt(body: dict) -> dict:
    if prompt_ai is None or secret_store is None:
        raise ApiError(500, "AI 模块不可用")
    raw_prompt = body.get("prompt")
    if not isinstance(raw_prompt, str) or not raw_prompt.strip():
        raise ApiError(400, "请先写下创意描述，再进行 AI 优化")
    prompt = raw_prompt.strip()
    if len(prompt) > prompt_ai.MAX_PROMPT_CHARS:
        raise ApiError(400, "提示词过长（上限 20000 字）")
    key = secret_store.read_secret(AI_KEY_PATH)
    if not key:
        raise ApiError(400, "尚未配置 DeepSeek API Key，请到设置页「AI 提示词优化」填写")
    context: dict = {}
    size = str(body.get("size") or "").strip()
    if re.fullmatch(r"\d{2,5}x\d{2,5}", size):
        context["size"] = size
    frames = body.get("frames")
    if isinstance(frames, int) and not isinstance(frames, bool) and 17 <= frames <= 500:
        context["frames"] = frames
    steps = body.get("steps")
    if isinstance(steps, int) and not isinstance(steps, bool) and 1 <= steps <= 16:
        context["steps"] = steps
    if body.get("audio") in ("generate", "none"):
        context["audio"] = body["audio"]
    if not _OPTIMIZE_LOCK.acquire(blocking=False):
        raise ApiError(429, "已有提示词优化请求正在进行，请稍候")
    try:
        try:
            text = prompt_ai.request_optimize(key, prompt, context or None, timeout=60.0)
        except prompt_ai.PromptAiError as exc:
            message = str(exc)
            status = 400 if (message == "请先写下你的创意描述" or message.startswith(("提示词过长", "提示词包含无法处理"))) else 502
            raise ApiError(status, message)
        except Exception:
            _stderr("prompt optimize failed:\n" + traceback.format_exc())
            raise ApiError(502, "AI 提示词优化失败，请稍后重试")
        return {"ok": True, "prompt": text, "model": prompt_ai.MODEL_NAME}
    finally:
        _OPTIMIZE_LOCK.release()


def tail_file(path: Path, lines: int = 120) -> list[str]:
    if not path.exists():
        return []
    try:
        with path.open("rb") as f:
            f.seek(0, os.SEEK_END)
            end = f.tell()
            size = min(end, 200_000)
            f.seek(end - size)
            text = f.read().decode("utf-8", "replace")
        return text.splitlines()[-lines:]
    except OSError:
        return []


def _load_verify_cache() -> dict:
    if not VERIFY_PATH.exists():
        return {}
    try:
        loaded = json.loads(VERIFY_PATH.read_text(encoding="utf-8"))
        return loaded if isinstance(loaded, dict) else {}
    except Exception:
        return {}


def model_rows(models_dir: str) -> list[dict]:
    rows = []
    base = Path(models_dir)
    cache = _load_verify_cache()
    for spec in MODEL_SPECS:
        path = base / spec["rel"]
        actual = None
        try:
            if path.is_file():
                actual = path.stat().st_size
        except OSError:
            actual = None
        if actual is None:
            status = "missing"
        elif actual == spec["size"]:
            status = "ok"
        else:
            status = "mismatch"
        row = {
            "key": spec["key"],
            "label": spec["label"],
            "note": spec["note"],
            "rel": spec["rel"],
            "path": str(path),
            "expected": spec["size"],
            "actual": actual,
            "status": status,
            "sha256": spec.get("sha256", ""),
            "url": spec["url"],
            "hashStatus": "unknown",
            "verified": False,
            "actualSha256": "",
        }
        expected_hash = spec.get("sha256", "")
        entry = cache.get(spec["rel"])
        if status == "ok" and expected_hash and isinstance(entry, dict):
            try:
                stat = path.stat()
                if entry.get("size") == stat.st_size and entry.get("mtimeNs") == stat.st_mtime_ns and entry.get("expected") == expected_hash:
                    ok = bool(entry.get("ok"))
                    row["hashStatus"] = "ok" if ok else "mismatch"
                    row["verified"] = ok
                    row["actualSha256"] = str(entry.get("sha256") or "")
                    if not ok:
                        status = "mismatch"
                        row["status"] = status
            except OSError:
                pass
        rows.append(row)
    return rows


def sha256_file(path: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(8 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def verify_models(models_dir: str) -> list[dict]:
    """Size-first check, then cached SHA-256 recomputation when mtime/size changes."""
    with _VERIFY_LOCK:
        return _verify_models_locked(models_dir)


def _verify_models_locked(models_dir: str) -> list[dict]:
    rows = model_rows(models_dir)
    cache = _load_verify_cache()
    changed = False
    for row in rows:
        path = Path(row["path"])
        spec = next(s for s in MODEL_SPECS if s["key"] == row["key"])
        expected = spec.get("sha256", "")
        row["hashStatus"] = row["status"]
        row["verified"] = False
        if row["status"] != "ok":
            continue
        if not expected:
            row["hashStatus"] = "unavailable"
            continue
        try:
            stat = path.stat()
        except OSError:
            row["status"] = "missing"
            row["hashStatus"] = "missing"
            continue
        cached = cache.get(row["rel"]) if isinstance(cache.get(row["rel"]), dict) else None
        if cached and cached.get("size") == stat.st_size and cached.get("mtimeNs") == stat.st_mtime_ns and cached.get("expected") == expected:
            ok = bool(cached.get("ok"))
        else:
            try:
                actual_hash = sha256_file(path)
            except OSError:
                row["status"] = "missing"
                row["hashStatus"] = "missing"
                continue
            ok = actual_hash == expected
            cache[row["rel"]] = {
                "size": stat.st_size, "mtimeNs": stat.st_mtime_ns,
                "expected": expected, "sha256": actual_hash, "ok": ok,
                "checkedAt": now_iso(),
            }
            changed = True
        entry = cache.get(row["rel"])
        row["actualSha256"] = str(entry.get("sha256") or "") if isinstance(entry, dict) else ""
        row["hashStatus"] = "ok" if ok else "mismatch"
        row["verified"] = ok
        if not ok:
            row["status"] = "mismatch"
    if changed:
        atomic_write(VERIFY_PATH, json.dumps(cache, ensure_ascii=False, indent=1))
    return rows


class EngineManager:
    def __init__(self, state: dict):
        self.state = state
        self.lock = threading.RLock()
        self.proc: subprocess.Popen | None = None
        self.status_state = "stopped"
        self.error: str | None = None
        self.external = False
        self.user_stopped = False
        self.started_at: float | None = None
        self.log_path = LOG_DIR / "tela.log"

    def _base(self) -> str:
        return f"http://127.0.0.1:{int(self.state['settings']['telaPort'])}"

    def _get(self, path: str, timeout: float = 1.2):
        req = urllib.request.Request(self._base() + path, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
            return resp.status, (json.loads(raw) if raw.strip() else {})

    def _post(self, path: str, payload=None, timeout: float = 4.0):
        data = b"" if payload is None else json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            self._base() + path,
            data=data,
            method="POST",
            headers={"Content-Type": "application/json", "Content-Length": str(len(data))},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
            return resp.status, (json.loads(raw) if raw.strip() else {})

    def probe(self) -> tuple[bool, bool, dict | None]:
        try:
            _, health = self._get("/health", 1.0)
        except Exception:
            return False, False, None
        ready = bool(health.get("ready")) if isinstance(health, dict) else False
        if not ready:
            try:
                code, _ = self._get("/readyz", 1.0)
                ready = code == 200
            except Exception:
                ready = False
        return True, ready, health

    def _command(self) -> list[str]:
        cfg = self.state["settings"]
        exe = find_tela_exe(cfg["telaExe"])
        args = [
            str(exe), "serve",
            "--models", cfg["modelsDir"],
            "--checkpoint", cfg["checkpoint"],
            "--lora", f"{cfg['lora']}:{cfg['loraStrength']}:fold",
            "--quant", "dit=int8",
            "--quant", "text=int8",
            "--quant", "vae-video-dec=int8",
            "--sampler", "lcm",
            "--shift", "12/2",
            "--cfg", "1.0",
            "--spark-reblock-reuse", "on",
            "--allow-local-paths",
            "--listen", f"127.0.0.1:{int(cfg['telaPort'])}",
            "--work-dir", str(WORK_DIR),
        ]
        # Blackwell (sm_120) FP4 attention gave ~20% faster DiT than FP8 in A/B tests on the 8GB target.
        if cfg.get("attnFp4", True):
            args += ["--quant", "attn=fp4"]
        if cfg["vramBudget"]:
            args += ["--vram-budget", str(cfg["vramBudget"])]
        if cfg["ramBudget"]:
            args += ["--ram-budget", str(cfg["ramBudget"])]
        return args

    def start(self) -> dict:
        with self.lock:
            self.user_stopped = False
            alive, ready, _ = self.probe()
            if alive:
                self.external = not (self.proc and self.proc.poll() is None)
                self.status_state = "running" if ready else "loading"
                self.error = None
                return self.status()
            if self.proc and self.proc.poll() is None:
                return self.status()
            cfg = self.state["settings"]
            exe = find_tela_exe(cfg["telaExe"])
            if not exe.is_file():
                self.status_state = "error"
                self.error = f"未找到 tela 引擎：{exe}"
                return self.status()
            if not _resolve_inside(str(exe), ROOT / "tela"):
                self.status_state = "error"
                self.error = "tela 引擎路径必须位于安装目录内"
                return self.status()
            if not TELA_EXE_SHA256:
                self.status_state = "error"
                self.error = "缺少 tela 引擎哈希基准，已拒绝启动"
                return self.status()
            try:
                engine_sha = sha256_file(exe).lower()
            except OSError:
                self.status_state = "error"
                self.error = "无法读取 tela 引擎文件，已拒绝启动"
                return self.status()
            if engine_sha != TELA_EXE_SHA256:
                self.status_state = "error"
                self.error = "tela 引擎文件校验失败，请重新安装傲慢"
                return self.status()
            models_dir = _resolve_inside(cfg["modelsDir"], ROOT / "models")
            if not models_dir or not models_dir.is_dir():
                self.status_state = "error"
                self.error = f"模型目录不存在：{cfg['modelsDir']}"
                return self.status()
            LOG_DIR.mkdir(parents=True, exist_ok=True)
            WORK_DIR.mkdir(parents=True, exist_ok=True)
            cmd = self._command()
            try:
                if self.log_path.exists() and self.log_path.stat().st_size > 20 * 1024 * 1024:
                    os.replace(self.log_path, self.log_path.with_name("tela.1.log"))
            except OSError:
                pass
            env = os.environ.copy()
            env["TELA_MODELS"] = cfg["modelsDir"]
            cache_dir = ROOT / "cache" / "tela"
            (cache_dir / "spill").mkdir(parents=True, exist_ok=True)
            env["TELA_CACHE"] = str(cache_dir)
            env["TELA_SPILL_DIR"] = str(cache_dir / "spill")
            ffmpeg_candidate = exe.parent / ("ffmpeg.exe" if IS_WIN else "ffmpeg")
            if not ffmpeg_candidate.is_file():
                ffmpeg_candidate = ROOT / "tools" / "ffmpeg" / ("ffmpeg.exe" if IS_WIN else "ffmpeg")
            if ffmpeg_candidate.is_file():
                env["TELA_FFMPEG"] = str(ffmpeg_candidate)
            ffprobe_candidate = exe.parent / ("ffprobe.exe" if IS_WIN else "ffprobe")
            if not ffprobe_candidate.is_file():
                ffprobe_candidate = ROOT / "tools" / "ffmpeg" / ("ffprobe.exe" if IS_WIN else "ffprobe")
            if ffprobe_candidate.is_file():
                env["TELA_FFPROBE"] = str(ffprobe_candidate)
            env.setdefault("PYTHONUTF8", "1")
            logf = None
            try:
                logf = self.log_path.open("a", encoding="utf-8", errors="replace")
                safe_cmd = " ".join(str(part).replace("\r", " ").replace("\n", " ") for part in cmd)
                logf.write(f"\n===== {now_iso()} 启动引擎 =====\n$ {safe_cmd}\n")
                logf.flush()
                popen_kwargs = dict(
                    stdout=logf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                    cwd=str(ROOT), env=env,
                )
                if IS_WIN:
                    popen_kwargs["creationflags"] = CREATE_NO_WINDOW
                self.proc = subprocess.Popen(cmd, **popen_kwargs)
            except Exception as exc:
                self.status_state = "error"
                self.error = f"引擎启动失败：{exc}"
                return self.status()
            finally:
                if logf is not None:
                    try:
                        logf.close()
                    except OSError:
                        pass
            self.status_state = "starting"
            self.error = None
            self.external = False
            self.started_at = time.time()
            proc = self.proc
            threading.Thread(target=self._monitor, args=(proc,), daemon=True).start()
        return self.status()

    def _monitor(self, proc: subprocess.Popen) -> None:
        deadline = time.time() + 900
        while time.time() < deadline:
            if proc.poll() is not None:
                with self.lock:
                    if self.proc is proc and self.status_state != "stopped":
                        self.status_state = "error"
                        self.error = f"引擎进程已退出（退出码 {proc.returncode}），详情见日志"
                return
            try:
                _, health = self._get("/health", 1.2)
                ready = bool(health.get("ready")) if isinstance(health, dict) else False
                if not ready:
                    try:
                        code, _ = self._get("/readyz", 1.2)
                        ready = code == 200
                    except Exception:
                        ready = False
                with self.lock:
                    if self.proc is proc:
                        self.status_state = "running" if ready else "loading"
                if ready:
                    return
            except Exception:
                pass
            time.sleep(1.0)
        with self.lock:
            if self.proc is proc and self.status_state != "running":
                self.status_state = "error"
                self.error = "引擎加载超时（超过 15 分钟），详情见日志"

    def wait_ready(self, timeout: int = 900, stop_event: threading.Event | None = None) -> tuple[bool, str | None]:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if stop_event is not None and stop_event.is_set():
                return False, "任务已取消"
            st = self.status()
            if st["state"] == "running":
                return True, None
            if st["state"] == "error":
                return False, st.get("error") or "引擎启动失败"
            if st["state"] == "stopped":
                return False, "引擎已停止，请先启动引擎"
            time.sleep(1.0)
        return False, "引擎加载超时"

    def stop(self) -> dict:
        with self.lock:
            proc = self.proc
            if proc and proc.poll() is None:
                try:
                    self._post("/free", None, 3.0)
                except Exception:
                    pass
                try:
                    proc.terminate()
                    proc.wait(timeout=8)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                self.proc = None
                self.status_state = "stopped"
                self.error = None
                self.external = False
                self.user_stopped = True
                return self.status()
            self.proc = None
        alive, ready, _ = self.probe()
        if alive:
            raise ApiError(409, "端口上运行着非本应用启动的 tela 引擎，无法由此处停止，请先关闭该进程")
        with self.lock:
            self.status_state = "stopped"
            self.error = None
            self.external = False
            self.user_stopped = True
        return self.status()

    def free(self) -> dict:
        try:
            _, data = self._post("/free", None, 10.0)
            return {"ok": True, "response": data}
        except Exception as exc:
            raise ApiError(502, f"释放引擎失败：{exc}")

    def status(self) -> dict:
        with self.lock:
            proc = self.proc
            state_name = self.status_state
            error = self.error
            external = self.external
            proc_alive = bool(proc and proc.poll() is None)
        alive, ready, health = self.probe()
        if proc is not None and not proc_alive:
            with self.lock:
                if self.proc is proc and self.status_state != "stopped":
                    self.status_state = "error"
                    if not self.error:
                        self.error = f"引擎进程已退出（退出码 {proc.returncode}）"
                    state_name = self.status_state
                    error = self.error
                else:
                    state_name = self.status_state
                    error = self.error
        elif alive:
            state_name = "running" if ready else "loading"
            external = not proc_alive
            error = None
        else:
            with self.lock:
                if self.proc is None and self.status_state not in ("error",):
                    self.status_state = "stopped"
                state_name = self.status_state
                error = self.error
                external = False
        if state_name not in ("running", "loading", "starting", "stopped", "error"):
            state_name = "stopped"
        cfg = self.state["settings"]
        exe = find_tela_exe(cfg["telaExe"])
        return {
            "state": state_name,
            "ready": state_name == "running",
            "error": error,
            "external": bool(external),
            "port": int(cfg["telaPort"]),
            "pid": proc.pid if proc_alive else None,
            "exe": str(exe),
            "exeExists": exe.is_file(),
            "vramBudget": cfg["vramBudget"],
            "ramBudget": cfg["ramBudget"],
            "userStopped": self.user_stopped,
            "logPath": str(self.log_path),
            "logTail": tail_file(self.log_path, 40),
            "health": health if isinstance(health, dict) else None,
        }


class JobStore:
    def __init__(self):
        self.lock = threading.RLock()
        self.records: list[dict] = []
        self._load()

    def _load(self) -> None:
        if LIBRARY_PATH.exists():
            try:
                data = json.loads(LIBRARY_PATH.read_text(encoding="utf-8"))
                if isinstance(data, list):
                    self.records = [r for r in data if isinstance(r, dict)]
            except Exception:
                self.records = []
        changed = False
        for rec in self.records:
            if rec.get("status") not in TERMINAL:
                rec["status"] = "failed"
                rec["error"] = "应用已重启，任务已中断，请重新创作"
                changed = True
        if changed:
            self.save()

    def save(self) -> None:
        with self.lock:
            atomic_write(LIBRARY_PATH, json.dumps(self.records, ensure_ascii=False, indent=1))

    def add(self, rec: dict) -> dict:
        with self.lock:
            self.records.insert(0, rec)
            if len(self.records) > 500:
                del self.records[500:]
            self.save()
            return rec

    def update(self, rid: str, persist: bool = True, **fields) -> dict | None:
        with self.lock:
            for rec in self.records:
                if rec.get("id") == rid:
                    rec.update(fields)
                    if persist:
                        self.save()
                    return rec
            return None

    def get(self, rid: str) -> dict | None:
        with self.lock:
            for rec in self.records:
                if rec.get("id") == rid:
                    return dict(rec)
            return None

    def remove(self, rid: str) -> dict | None:
        with self.lock:
            for idx, rec in enumerate(self.records):
                if rec.get("id") == rid:
                    self.records.pop(idx)
                    self.save()
                    return rec
            return None

    def list(self, limit: int = 100, active: bool = False) -> list[dict]:
        with self.lock:
            items = [dict(r) for r in self.records if (r.get("status") not in TERMINAL if active else True)]
        return items[:limit]

    def library(self) -> list[dict]:
        with self.lock:
            out = []
            for r in self.records:
                if r.get("status") == "completed" and r.get("file"):
                    f = OUTPUT_DIR / str(r["file"])
                    if f.is_file():
                        item = dict(r)
                        item["url"] = "/api/media/output/" + urllib.parse.quote(str(r["file"]))
                        item["fileSize"] = f.stat().st_size
                        out.append(item)
            return out


class DownloadManager:
    CHUNK_SIZE = 64 * 1024 * 1024

    def __init__(self, state: dict):
        self.state = state
        self.lock = threading.RLock()
        self.thread: threading.Thread | None = None
        self.stop_event = threading.Event()
        self.status = {
            "active": False, "finished": False, "error": None, "message": "",
            "currentKey": None, "currentLabel": "", "fileDone": 0, "fileSize": 0,
            "totalBytes": 0, "totalDone": 0, "speed": 0.0, "startedAt": None,
        }
        self._speed_mark_bytes = 0
        self._speed_mark_time = 0.0

    def snapshot(self) -> dict:
        with self.lock:
            return dict(self.status)

    def start(self) -> dict:
        with self.lock:
            if self.thread and self.thread.is_alive():
                return self.snapshot()
            rows = model_rows(self.state["settings"]["modelsDir"])
            missing = [r for r in rows if r["status"] != "ok"]
            if not missing:
                self.status.update(active=False, finished=True, error=None, message="模型已完整，无需下载")
                return self.snapshot()
            self.stop_event.clear()
            total = sum(r["expected"] for r in missing)
            self.status.update(
                active=True, finished=False, error=None, message="开始补齐模型",
                currentKey=None, currentLabel="", fileDone=0, fileSize=0,
                totalBytes=total, totalDone=0, speed=0.0, startedAt=time.time(),
            )
            self._speed_mark_bytes = 0
            self._speed_mark_time = time.time()
            self.thread = threading.Thread(target=self._worker, args=(missing,), daemon=True)
            self.thread.start()
            return self.snapshot()

    def cancel(self) -> dict:
        self.stop_event.set()
        return self.snapshot()

    def _update(self, **fields) -> None:
        with self.lock:
            self.status.update(fields)

    def _bump(self, amount: int) -> None:
        with self.lock:
            self.status["fileDone"] += amount
            self.status["totalDone"] += amount
            now = time.time()
            elapsed = now - self._speed_mark_time
            if elapsed >= 1.0:
                self.status["speed"] = (self.status["totalDone"] - self._speed_mark_bytes) / elapsed
                self._speed_mark_bytes = self.status["totalDone"]
                self._speed_mark_time = now

    def _worker(self, missing: list[dict]) -> None:
        try:
            for row in missing:
                if self.stop_event.is_set():
                    raise RuntimeError("已取消下载")
                self._update(currentKey=row["key"], currentLabel=row["label"], fileDone=0, fileSize=row["expected"], message=f"正在下载 {row['label']}")
                self._download(row)
            with self.lock:
                self.status.update(active=False, finished=True, message="全部模型已就绪", currentLabel="", speed=0.0)
        except Exception as exc:
            with self.lock:
                self.status.update(active=False, finished=False, error=str(exc), message="下载中断", speed=0.0)

    def _download(self, row: dict) -> None:
        expected_hash = str(row.get("sha256") or "").strip().lower()
        if not re.fullmatch(r"[0-9a-f]{64}", expected_hash):
            raise RuntimeError("模型缺少有效的 SHA-256 校验值，拒绝下载")
        source = urllib.parse.urlsplit(str(row.get("url") or ""))
        if source.scheme != "https" and not (source.scheme == "http" and source.hostname in ("127.0.0.1", "localhost", "::1")):
            raise RuntimeError("模型下载地址必须是 HTTPS")
        dest = Path(row["path"])
        dest.parent.mkdir(parents=True, exist_ok=True)
        temp = dest.with_name(dest.name + ".download")
        state_path = temp.with_name(temp.name + ".json")
        expected = int(row["expected"])
        chunk_size = int(self.CHUNK_SIZE)
        ranges = [(start, min(start + chunk_size - 1, expected - 1)) for start in range(0, expected, chunk_size)]
        total_chunks = len(ranges)
        done: set[int] = set()
        state: dict | None = None
        if state_path.exists():
            try:
                loaded = json.loads(state_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict) and loaded.get("size") == expected and loaded.get("chunkSize") == chunk_size:
                    state = loaded
                    done = {int(i) for i in loaded.get("done", []) if isinstance(i, int) and 0 <= i < total_chunks}
            except Exception:
                state = None
                done = set()
        need_init = not (temp.exists() and temp.stat().st_size == expected and state is not None)
        if need_init:
            with temp.open("wb") as fh:
                fh.truncate(expected)
            done = set()
            state = {"size": expected, "chunkSize": chunk_size, "done": []}
            atomic_write(state_path, json.dumps(state))
        resumed = sum(ranges[i][1] - ranges[i][0] + 1 for i in done)
        if resumed:
            self._bump(resumed)
        queue = [i for i in range(total_chunks) if i not in done]
        qlock = threading.Lock()
        slock = threading.Lock()
        errors: list[str] = []

        def mark_done(index: int) -> None:
            with slock:
                done.add(index)
                state["done"] = sorted(done)
                atomic_write(state_path, json.dumps(state))

        def worker() -> None:
            while not self.stop_event.is_set():
                with qlock:
                    if not queue:
                        return
                    index = queue.pop(0)
                start, end = ranges[index]
                offset = start
                for attempt in range(4):
                    if self.stop_event.is_set():
                        return
                    written = 0
                    try:
                        req = urllib.request.Request(row["url"], headers={
                            "Range": f"bytes={start}-{end}",
                            "User-Agent": "Aoman/1.5",
                        })
                        with urllib.request.urlopen(req, timeout=60) as resp:
                            final = urllib.parse.urlsplit(resp.geturl())
                            if final.scheme != "https" and not (
                                final.scheme == "http" and final.hostname in ("127.0.0.1", "localhost", "::1")
                            ):
                                raise RuntimeError("下载被重定向到非 HTTPS 地址")
                            if resp.status not in (200, 206):
                                raise RuntimeError(f"HTTP {resp.status}")
                            if resp.status == 200 and start != 0:
                                raise RuntimeError("服务器不支持分段下载")
                            if resp.status == 206:
                                cr = (resp.headers.get("Content-Range") or "").strip()
                                m = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", cr)
                                if not m or int(m.group(1)) != start or int(m.group(2)) != end or m.group(3) != str(expected):
                                    raise RuntimeError("分段响应不匹配")
                            with temp.open("r+b") as fh:
                                fh.seek(offset)
                                while offset <= end and not self.stop_event.is_set():
                                    piece = resp.read(min(1024 * 1024, end - offset + 1))
                                    if not piece:
                                        break
                                    fh.write(piece)
                                    fh.seek(offset + len(piece))
                                    offset += len(piece)
                                    written += len(piece)
                                    self._bump(len(piece))
                            if offset > end:
                                mark_done(index)
                                return
                            raise RuntimeError("连接中断，数据不完整")
                    except Exception as exc:
                        if written:
                            self._bump(-written)
                        if self.stop_event.is_set():
                            return
                        if attempt == 3:
                            with qlock:
                                errors.append(f"{row['label']}: {exc}")
                            return
                        offset = start
                        time.sleep(1.5 * (attempt + 1))

        if queue:
            threads = [threading.Thread(target=worker, daemon=True) for _ in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        if self.stop_event.is_set():
            raise RuntimeError("已取消下载")
        with qlock:
            err = errors[0] if errors else None
        if err:
            raise RuntimeError(err)
        if temp.stat().st_size != expected:
            raise RuntimeError("模型大小与清单不一致")
        if len(done) != total_chunks:
            raise RuntimeError("下载数据不完整")
        if sha256_file(temp).lower() != expected_hash:
            try:
                temp.unlink()
                state_path.unlink()
            except OSError:
                pass
            raise RuntimeError("模型 SHA-256 校验失败，已删除损坏的下载文件")
        os.replace(temp, dest)
        try:
            state_path.unlink(missing_ok=True)
        except OSError:
            pass


class AppState:
    def __init__(self):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        for d in (UPLOAD_DIR, OUTPUT_DIR, LOG_DIR, WORK_DIR):
            d.mkdir(parents=True, exist_ok=True)
        for folder in (UPLOAD_DIR, OUTPUT_DIR):
            for stale in folder.rglob("*.part"):
                try:
                    if stale.is_file():
                        stale.unlink()
                except OSError:
                    pass
        self.settings = load_settings()
        # 每次进程启动生成新的会话令牌，只通过桌面启动 URL 的 fragment 交给界面。
        self.api_token = secrets.token_urlsafe(32)
        self.settings_lock = threading.RLock()
        self.store = JobStore()
        self.engine = EngineManager({"settings": self.settings})
        self.downloads = DownloadManager({"settings": self.settings})
        self.job_cancels: dict[str, threading.Event] = {}
        self.job_lock = threading.Lock()

    def register_job(self, rid: str, event: threading.Event) -> None:
        with self.job_lock:
            self.job_cancels[rid] = event

    def pop_job_cancel(self, rid: str) -> threading.Event | None:
        with self.job_lock:
            return self.job_cancels.pop(rid, None)

    def cancel_job(self, rid: str) -> bool:
        with self.job_lock:
            event = self.job_cancels.get(rid)
        if event is not None:
            event.set()
            return True
        return False

    def overview(self) -> dict:
        rows = model_rows(self.settings["modelsDir"])
        lib = self.store.library()
        active = self.store.list(limit=50, active=True)
        disk = shutil.disk_usage(str(ROOT if ROOT.exists() else Path.home()))
        gpu = gpu_info()
        ram = ram_info()
        return {
            "app": {"name": APP_NAME, "version": VERSION, "root": str(ROOT), "dataDir": str(DATA_DIR)},
            "hardware": {
                "gpu": gpu, "ram": ram,
                "cpu": {"cores": os.cpu_count() or 0, "name": platform.processor() or "CPU"},
                "disk": {"freeGb": round(disk.free / (1024 ** 3), 1), "totalGb": round(disk.total / (1024 ** 3), 1)},
            },
            "engine": self.engine.status(),
            "models": {
                "rows": rows,
                "present": sum(1 for r in rows if r["status"] == "ok"),
                "total": len(rows),
                "bytesPresent": sum((r["actual"] or 0) for r in rows if r["status"] == "ok"),
                "bytesTotal": sum(r["expected"] for r in rows),
            },
            "libraryCount": len(lib),
            "activeCount": len(active),
            "library": lib[:6],
            "downloads": self.downloads.snapshot(),
            "settingsSummary": {
                "defaultSteps": self.settings["defaultSteps"],
                "defaultSize": self.settings["defaultSize"],
                "defaultFrames": self.settings["defaultFrames"],
                "telaPort": self.settings["telaPort"],
                "vramBudget": self.settings["vramBudget"],
            },
        }


_GPU_CACHE: dict = {"at": 0.0, "value": None}


def _system32_dir() -> Path | None:
    if not IS_WIN:
        return None
    try:
        buf = ctypes.create_unicode_buffer(260)
        n = ctypes.windll.kernel32.GetSystemDirectoryW(buf, 260)
        if n <= 0 or n >= 260:
            return None
        path = Path(buf.value)
        return path if path.is_dir() else None
    except Exception:
        return None


def system32_tool(name: str) -> Path | None:
    """Resolve a Windows system tool from the system directory reported by the OS."""
    base = _system32_dir()
    if base is None or not name or "/" in name or "\\" in name or ".." in name:
        return None
    try:
        resolved = (base / name).resolve()
        if resolved.is_file() and resolved.is_relative_to(base.resolve()):
            return resolved
    except OSError:
        return None
    return None


def gpu_info() -> dict | None:
    if time.time() - _GPU_CACHE["at"] < 12:
        return _GPU_CACHE["value"]
    value = None
    try:
        smi = system32_tool("nvidia-smi.exe")
        if smi is None:
            raise FileNotFoundError("nvidia-smi.exe")
        out = subprocess.run(
            [str(smi), "--query-gpu=name,memory.total,memory.used,memory.free,driver_version", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=3, creationflags=CREATE_NO_WINDOW,
            cwd=str(smi.parent),
        )
        line = (out.stdout or "").strip().splitlines()[0]
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 5:
            value = {
                "name": parts[0], "totalMb": int(parts[1]), "usedMb": int(parts[2]),
                "freeMb": int(parts[3]), "driver": parts[4],
            }
    except Exception:
        value = None
    _GPU_CACHE.update(at=time.time(), value=value)
    return value


def ram_info() -> dict | None:
    if not IS_WIN:
        return None
    try:
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]
        stat = MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))
        return {
            "totalMb": int(stat.ullTotalPhys / 1048576),
            "usedMb": int((stat.ullTotalPhys - stat.ullAvailPhys) / 1048576),
            "percent": int(stat.dwMemoryLoad),
        }
    except Exception:
        return None


STATE: AppState | None = None


def tela_json(method: str, path: str, payload: dict | None = None, timeout: float = 30.0) -> dict:
    cfg = STATE.settings
    url = f"http://127.0.0.1:{int(cfg['telaPort'])}{path}"
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
        headers["Content-Length"] = str(len(data))
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        message = raw[:500]
        try:
            parsed = json.loads(raw)
            message = parsed.get("error", {}).get("message") if isinstance(parsed.get("error"), dict) else parsed.get("error") or parsed.get("message") or message
        except Exception:
            pass
        raise RuntimeError(f"tela 引擎返回 {exc.code}：{message}") from None
    except Exception as exc:
        raise RuntimeError(f"无法连接 tela 引擎：{exc}") from None


def model_label() -> str:
    return "MiniMax H3 · 混合 INT8 · DMAD 4步"


class JobCancelled(Exception):
    pass


def _delete_tela_job(tela_id: str | None) -> None:
    if not isinstance(tela_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", tela_id):
        return
    try:
        tela_json("DELETE", f"/v1/videos/{urllib.parse.quote(tela_id, safe='')}", timeout=10)
    except Exception:
        pass


def _run_job(rec_id: str, payload: dict, cancel_event: threading.Event) -> None:
    store = STATE.store
    engine = STATE.engine
    tela_id = None
    temp_path = None
    ready_path = None
    t_start = time.time()

    def aborted() -> bool:
        return cancel_event.is_set() or store.get(rec_id) is None

    try:
        ok, err = engine.wait_ready(900, cancel_event)
        if aborted():
            return
        if not ok:
            store.update(rec_id, status="failed", error=err or "引擎未就绪", finishedAt=now_iso())
            return
        store.update(rec_id, status="queued", engineReady=True)
        if aborted():
            return
        try:
            res = tela_json("POST", "/v1/videos", payload, timeout=90)
        except Exception as exc:
            if store.get(rec_id) is not None:
                store.update(rec_id, status="failed", error=str(exc), finishedAt=now_iso())
            return
        tela_id = res.get("id")
        if not tela_id:
            if not aborted():
                store.update(rec_id, status="failed", error="引擎未返回任务 ID", finishedAt=now_iso())
            return
        if aborted():
            return
        store.update(rec_id, telaId=tela_id, status="queued", startedAt=now_iso())
        deadline = time.time() + 4 * 3600
        bad_polls = 0
        last_progress = -1.0
        while time.time() < deadline:
            if cancel_event.wait(0.8) or aborted():
                raise JobCancelled()
            try:
                info = tela_json("GET", f"/v1/videos/{tela_id}", timeout=15)
                bad_polls = 0
            except Exception as exc:
                bad_polls += 1
                if bad_polls >= 30:
                    raise RuntimeError(f"查询引擎状态失败：{exc}") from None
                continue
            status = str(info.get("status") or "queued")
            progress = info.get("progress")
            try:
                progress_val = float(progress) if progress is not None else None
            except (TypeError, ValueError):
                progress_val = None
            if status == "failed":
                raise RuntimeError(str(info.get("error") or "引擎生成失败"))
            if status == "completed":
                out_name = f"{rec_id}.mp4"
                temp_path = OUTPUT_DIR / (out_name + ".part")
                ready_path = OUTPUT_DIR / out_name
                url = f"http://127.0.0.1:{int(STATE.settings['telaPort'])}/v1/videos/{tela_id}/content"
                req = urllib.request.Request(url, method="GET")
                with urllib.request.urlopen(req, timeout=180) as resp, temp_path.open("wb") as fh:
                    while True:
                        if cancel_event.is_set() or store.get(rec_id) is None:
                            raise JobCancelled()
                        block = resp.read(1024 * 1024)
                        if not block:
                            break
                        fh.write(block)
                if temp_path.stat().st_size < 1024:
                    raise RuntimeError("引擎返回的视频为空")
                if aborted():
                    raise JobCancelled()
                os.replace(temp_path, ready_path)
                temp_path = None
                _delete_tela_job(tela_id)
                tela_id = None
                updated = store.update(
                    rec_id, status="completed", progress=100.0, file=out_name,
                    url="/api/media/output/" + urllib.parse.quote(out_name),
                    finishedAt=now_iso(), durationS=round(time.time() - t_start, 1),
                )
                if updated is None:
                    try:
                        ready_path.unlink(missing_ok=True)
                    except OSError:
                        pass
                return
            new_status = "running" if status == "in_progress" else "queued"
            fields = {}
            rec = store.get(rec_id) or {}
            if rec.get("status") != new_status:
                fields["status"] = new_status
            if progress_val is not None and abs(progress_val - last_progress) >= 0.5:
                fields["progress"] = progress_val
                last_progress = progress_val
            if fields:
                store.update(rec_id, persist=("status" in fields), **fields)
        raise RuntimeError("生成任务超时")
    except JobCancelled:
        if store.get(rec_id) is not None:
            store.update(rec_id, status="failed", error="任务已取消", finishedAt=now_iso(),
                         durationS=round(time.time() - t_start, 1))
        return
    except Exception as exc:
        if store.get(rec_id) is not None:
            store.update(
                rec_id, status="failed", error=str(exc)[:800], finishedAt=now_iso(),
                durationS=round(time.time() - t_start, 1),
            )
    finally:
        _delete_tela_job(tela_id)
        if temp_path is not None:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass
        with STATE.job_lock:
            if STATE.job_cancels.get(rec_id) is cancel_event:
                STATE.job_cancels.pop(rec_id, None)


def _output_file(name: object) -> Path | None:
    if not isinstance(name, str) or not name or _has_control_chars(name):
        return None
    if "/" in name or "\\" in name or ":" in name or ".." in name:
        return None
    try:
        root = OUTPUT_DIR.resolve()
        candidate = (OUTPUT_DIR / name).resolve()
    except (OSError, ValueError):
        return None
    return candidate if candidate.is_relative_to(root) else None


def _unlink_retry(path: Path, attempts: int = 6) -> bool:
    """Windows 下播放器/扫描器可能短暂占用文件：重试删除，仍失败则如实返回。"""
    for i in range(attempts):
        try:
            path.unlink(missing_ok=True)
            return True
        except OSError:
            if i < attempts - 1:
                time.sleep(0.2)
    return not path.exists()


def delete_record(rid: str) -> dict | None:
    if not isinstance(rid, str) or not _RID_RE.fullmatch(rid):
        return None
    store = STATE.store
    rec = store.get(rid)
    if not rec:
        return None
    STATE.cancel_job(rid)
    event = STATE.pop_job_cancel(rid)
    if event is not None:
        event.set()
    _delete_tela_job(rec.get("telaId"))
    targets: list[Path] = []
    for name in (rec.get("file"), f"{rid}.mp4", f"{rid}.mp4.part"):
        target = _output_file(name)
        if target is not None and target not in targets:
            targets.append(target)
    for target in targets:
        if not _unlink_retry(target):
            raise ApiError(409, f"视频文件正被占用，无法删除：{target.name}。请先停止播放或等待任务结束后重试")
    removed = store.remove(rid) or rec
    return removed


def _strict_int(value, label: str) -> int:
    if isinstance(value, bool):
        raise ApiError(400, f"{label}必须是整数")
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if value.is_integer():
            return int(value)
    elif isinstance(value, str) and re.fullmatch(r"-?\d+", value.strip()):
        return int(value.strip())
    raise ApiError(400, f"{label}必须是整数")


def _safe_upload_path(stored: str, expected_subdir: str | None = None) -> Path:
    stored = str(stored or "").replace("\\", "/")
    if not stored or stored.startswith("/") or ":" in stored or ".." in stored.split("/") or _has_control_chars(stored):
        raise ApiError(400, "无效的文件标识")
    if expected_subdir is not None:
        parts = stored.split("/")
        if len(parts) != 2 or parts[0] != expected_subdir:
            raise ApiError(400, "无效的文件标识")
    try:
        root = UPLOAD_DIR.resolve()
        candidate = (UPLOAD_DIR / stored).resolve()
    except (OSError, ValueError):
        raise ApiError(400, "无效的文件标识")
    if not candidate.is_relative_to(root) or not candidate.is_file():
        raise ApiError(400, f"上传文件不存在：{stored}")
    return candidate


def validate_generate(body: dict) -> dict:
    settings = STATE.settings
    prompt = str(body.get("prompt") or "").strip()
    if not prompt:
        raise ApiError(400, "请先写下你的创意描述")
    if len(prompt) > 20000:
        raise ApiError(400, "提示词过长（上限 20000 字）")
    size = str(body.get("size") or settings["defaultSize"]).strip()
    m = re.fullmatch(r"(\d{2,5})x(\d{2,5})", size)
    if not m:
        raise ApiError(400, "分辨率格式应为 宽x高")
    width, height = int(m.group(1)), int(m.group(2))
    if width < 256 or height < 256 or width > 2048 or height > 2048 or width % 32 or height % 32:
        raise ApiError(400, "分辨率需在 256–2048 之间且为 32 的倍数")
    raw_frames = body.get("frames")
    frames = settings["defaultFrames"] if raw_frames in (None, "") else _strict_int(raw_frames, "帧数")
    if frames < 17 or frames > 500 or (frames - 5) % 17 != 0:
        raise ApiError(400, "帧数需满足 17n+5（如 73 / 124 / 209 / 362）")
    if frames > 209 and frames != LONG_VIDEO_FRAMES:
        raise ApiError(400, "长视频仅支持 362 帧（约 15 秒）")
    long_video = frames == LONG_VIDEO_FRAMES
    if long_video and str(settings.get("vramBudget") or "") != "8gb":
        raise ApiError(409, "15 秒长视频需要 8 GB 显存预算：请到设置页把显存预算改为 8 GB 并重启引擎")
    raw_steps = body.get("steps")
    steps = settings["defaultSteps"] if raw_steps in (None, "") else _strict_int(raw_steps, "步数")
    if steps not in (4, 8):
        raise ApiError(400, "步数仅支持 4 或 8")
    raw_seed = body.get("seed")
    seed = -1 if raw_seed in (None, "") else _strict_int(raw_seed, "种子")
    if seed != -1 and not (0 <= seed <= 2147483647):
        raise ApiError(400, "种子需为 -1 或 0–2147483647")
    audio = str(body.get("audio") or settings["defaultAudio"])
    if audio not in ("generate", "none"):
        raise ApiError(400, "音频选项无效")
    refs = body.get("refs") or []
    if not isinstance(refs, list):
        raise ApiError(400, "参考素材格式无效")
    if len(refs) > 9:
        raise ApiError(400, "参考素材最多 9 个")
    ref_paths: list[str] = []
    ref_meta: list[dict] = []
    counts = {"image": 0, "video": 0, "audio": 0}
    for item in refs:
        if not isinstance(item, dict) or item.get("kind") not in ("image", "video", "audio"):
            raise ApiError(400, "参考素材条目无效")
        counts[item["kind"]] += 1
        if counts[item["kind"]] > 3:
            raise ApiError(400, "图片、视频、音频各最多 3 个参考素材")
        p = _safe_upload_path(item.get("stored"), UPLOAD_KINDS[item["kind"]][0])
        ref_paths.append(str(p))
        ref_meta.append({"kind": item["kind"], "name": str(item.get("name") or p.name), "stored": str(item.get("stored"))})
    frame_keys = {}
    for field in ("first_frame", "last_frame"):
        obj = body.get(field)
        if obj:
            if not isinstance(obj, dict):
                raise ApiError(400, "首尾帧格式无效")
            p = _safe_upload_path(obj.get("stored"), "images")
            frame_keys[field] = str(p)
    payload = {
        "prompt": prompt,
        "width": width,
        "height": height,
        "size": size,
        "frames": frames,
        "seed": seed,
        "audio": audio,
        "steps": steps,
        "sampler": "lcm",
        "cfg": 1.0,
    }
    if long_video:
        payload["options"] = [
            f"window-frames={LONG_VIDEO_WINDOW_FRAMES}",
            f"window-overlap={LONG_VIDEO_WINDOW_OVERLAP}",
            f"window-blend={LONG_VIDEO_WINDOW_BLEND}",
            f"window-rope={LONG_VIDEO_WINDOW_ROPE}",
            "spark-reblock-reuse=off",
        ]
    if ref_paths:
        payload["refs"] = ref_paths
    payload.update(frame_keys)
    return {
        "payload": payload,
        "meta": {
            "size": size, "width": width, "height": height, "frames": frames, "steps": steps,
            "seed": seed, "audio": audio, "refs": ref_meta, "longVideo": long_video,
            "first_frame": bool(frame_keys.get("first_frame")),
            "last_frame": bool(frame_keys.get("last_frame")),
        },
    }


def queue_generation(body: dict) -> dict:
    validated = validate_generate(body)
    rid = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
    prompt = validated["payload"]["prompt"]
    flat_prompt = " ".join(prompt.split())
    fallback_title = flat_prompt[:26] + ("…" if len(flat_prompt) > 26 else "")
    raw_title = body.get("title")
    if raw_title is None:
        title = fallback_title
    else:
        if not isinstance(raw_title, str):
            raise ApiError(400, "标题格式无效")
        title = " ".join(raw_title.split())
        if not title:
            title = fallback_title
        if len(title) > 80:
            raise ApiError(400, "标题过长（上限 80 字）")
    est = STATE.engine.status()
    if est["state"] == "stopped":
        if STATE.settings.get("autoStartEngine") and not STATE.engine.user_stopped:
            STATE.engine.start()
        else:
            raise ApiError(409, "引擎已停止，请先启动引擎")
    elif est["state"] == "error":
        raise ApiError(409, est.get("error") or "引擎异常，请重启引擎")
    rec = {
        "id": rid,
        "title": title,
        "prompt": prompt,
        "status": "preparing",
        "progress": 0.0,
        "error": None,
        "file": None,
        "telaId": None,
        "createdAt": now_iso(),
        "startedAt": None,
        "finishedAt": None,
        "durationS": None,
        "params": validated["meta"],
    }
    STATE.store.add(rec)
    event = threading.Event()
    STATE.register_job(rid, event)
    threading.Thread(target=_run_job, args=(rid, validated["payload"], event), daemon=True).start()
    return dict(rec)


class Handler(BaseHTTPRequestHandler):
    server_version = f"Aoman/{VERSION}"
    protocol_version = "HTTP/1.1"
    timeout = HANDLER_TIMEOUT

    def log_message(self, fmt: str, *args) -> None:
        if os.environ.get("AOMAN_HTTP_LOG"):
            line = re.sub(r"(?i)(token=)[^&\s\"']+", r"\1***", fmt % args)
            _stderr("%s - %s\n" % (self.address_string(), line))

    def _guard_request(self) -> None:
        host = (self.headers.get("Host") or "").strip().lower()
        port = int(self.server.server_address[1])
        allowed = {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}
        if host not in allowed:
            raise ApiError(403, "请求来源被拒绝")
        for header in ("Origin", "Referer"):
            value = self.headers.get(header)
            if not value:
                continue
            try:
                parsed = urllib.parse.urlsplit(value)
                origin_port = parsed.port
            except ValueError:
                raise ApiError(403, "请求来源被拒绝")
            if (
                parsed.scheme not in ("http", "https")
                or parsed.hostname not in ("127.0.0.1", "localhost", "::1")
                or origin_port != port
            ):
                raise ApiError(403, "请求来源被拒绝")

    def _check_auth(self, allow_query: bool = False) -> None:
        state = STATE
        token = state.api_token if state is not None else ""
        supplied = (self.headers.get("X-Aoman-Token") or "").strip()
        if not supplied and allow_query:
            qs = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            supplied = (qs.get("token") or [""])[0].strip()
        ok = False
        if token and supplied:
            try:
                ok = hmac.compare_digest(supplied.encode("utf-8"), token.encode("utf-8"))
            except Exception:
                ok = False
        if not ok:
            raise ApiError(401, "未授权访问")

    def _send_json(self, data, status: int = 200) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy", CONTENT_SECURITY_POLICY)
        if getattr(self, "close_connection", False):
            self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(raw)

    def _error(self, status: int, message: str) -> None:
        self.close_connection = True
        # Windows 下关闭仍有未读请求体的连接会触发 RST，客户端读不到 4xx 响应；
        # 对小块请求体先排空，再发送错误响应。
        if getattr(self, "_body_pending", False):
            self._body_pending = False
            remaining = getattr(self, "_body_length", 0)
            if 0 < remaining <= 65536:
                deadline = time.monotonic() + 0.25
                try:
                    while remaining > 0:
                        left = deadline - time.monotonic()
                        if left <= 0:
                            break
                        self.connection.settimeout(left)
                        chunk = self.rfile.read(min(remaining, 8192))
                        if not chunk:
                            break
                        remaining -= len(chunk)
                except Exception:
                    pass
                finally:
                    try:
                        self.connection.settimeout(HANDLER_TIMEOUT)
                    except OSError:
                        pass
        self._send_json({"ok": False, "error": message}, status)

    def _read_json(self, max_bytes: int = 2 * 1024 * 1024) -> dict:
        if (self.headers.get("Transfer-Encoding") or "").strip():
            self.close_connection = True
            raise ApiError(400, "不支持分块传输编码")
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype != "application/json":
            raise ApiError(415, "Content-Type 必须是 application/json")
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise ApiError(400, "Content-Length 无效")
        if length <= 0:
            return {}
        if length > max_bytes:
            self.close_connection = True
            raise ApiError(413, "请求体过大")
        raw = self.rfile.read(length)
        self._body_pending = False
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            raise ApiError(400, "JSON 格式错误")
        if not isinstance(data, dict):
            raise ApiError(400, "请求体必须是 JSON 对象")
        return data

    def _serve_file(self, path: Path, attachment: bool = False) -> None:
        if not path.is_file():
            raise ApiError(404, "文件不存在")
        size = path.stat().st_size
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if path.suffix.lower() == ".mp4":
            ctype = "video/mp4"
        elif path.suffix.lower() == ".css":
            ctype = "text/css; charset=utf-8"
        elif path.suffix.lower() == ".js":
            ctype = "application/javascript; charset=utf-8"
        elif path.suffix.lower() == ".html":
            ctype = "text/html; charset=utf-8"
        start, end, status = 0, size - 1, 200
        rng = self.headers.get("Range")
        if rng and rng.startswith("bytes=") and size > 0:
            spec = rng[6:].split(",")[0].strip()
            m = re.fullmatch(r"(\d*)-(\d*)", spec)
            if m:
                a, b = m.group(1), m.group(2)
                if a == "" and b:
                    start = max(0, size - int(b))
                elif a:
                    start = int(a)
                    if b:
                        end = min(size - 1, int(b))
                if start >= size or start > end:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.send_header("X-Frame-Options", "DENY")
                    self.send_header("Referrer-Policy", "no-referrer")
                    self.send_header("Cross-Origin-Resource-Policy", "same-origin")
                    self.send_header("Content-Security-Policy", CONTENT_SECURITY_POLICY)
                    self.end_headers()
                    return
                status = 206
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(max(0, end - start + 1)))
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        if attachment:
            safe_name = path.name.replace('"', "").replace("\r", "").replace("\n", "")
            self.send_header("Content-Disposition", f'attachment; filename="{safe_name}"')
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy", CONTENT_SECURITY_POLICY)
        self.end_headers()
        if self.command == "HEAD":
            return
        try:
            with path.open("rb") as fh:
                fh.seek(start)
                remaining = end - start + 1
                while remaining > 0:
                    block = fh.read(min(1024 * 1024, remaining))
                    if not block:
                        break
                    self.wfile.write(block)
                    remaining -= len(block)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _static(self) -> None:
        path = urllib.parse.urlsplit(self.path).path
        if path == "/":
            path = "/index.html"
        if path == "/icon.png":
            return self._serve_file(ASSET_DIR / "icon.png")
        rel = urllib.parse.unquote(path.lstrip("/"))
        if not rel or ".." in rel.split("/") or "\\" in rel or _has_control_chars(rel):
            raise ApiError(404, "页面不存在")
        try:
            web_root = WEB_DIR.resolve()
            candidate = (WEB_DIR / rel).resolve()
        except (OSError, ValueError):
            raise ApiError(404, "页面不存在")
        if not candidate.is_relative_to(web_root):
            raise ApiError(404, "页面不存在")
        self._serve_file(candidate)

    def do_GET(self) -> None:
        try:
            self._guard_request()
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)
            if path.startswith("/api/"):
                self._check_auth(allow_query=path.startswith(("/api/media/output/", "/api/media/upload/")))
                self._route_get(path, qs)
            else:
                self._static()
        except ApiError as exc:
            self._error(exc.status, exc.message)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            _stderr("GET 处理异常:\n" + traceback.format_exc())
            self._error(500, "服务器内部错误")

    def do_HEAD(self) -> None:
        self.do_GET()

    def _route_get(self, path: str, qs: dict) -> None:
        if path == "/api/overview":
            return self._send_json(STATE.overview())
        if path == "/api/engine/status":
            return self._send_json(STATE.engine.status())
        if path == "/api/engine/logs":
            try:
                lines = max(20, min(500, int((qs.get("lines") or ["160"])[0])))
            except ValueError:
                lines = 160
            return self._send_json({"ok": True, "path": str(LOG_DIR / "tela.log"), "lines": tail_file(LOG_DIR / "tela.log", lines)})
        if path == "/api/models":
            rows = model_rows(STATE.settings["modelsDir"])
            return self._send_json({"ok": True, "rows": rows, "modelsDir": STATE.settings["modelsDir"]})
        if path == "/api/downloads":
            return self._send_json({"ok": True, **(STATE.downloads.snapshot())})
        if path == "/api/jobs":
            active = (qs.get("active") or ["0"])[0] == "1"
            return self._send_json({"ok": True, "jobs": STATE.store.list(limit=80, active=active)})
        if path.startswith("/api/jobs/"):
            rec = STATE.store.get(path.split("/", 3)[3])
            if not rec:
                raise ApiError(404, "任务不存在")
            return self._send_json({"ok": True, "job": rec})
        if path == "/api/library":
            return self._send_json({"ok": True, "items": STATE.store.library()})
        if path == "/api/settings":
            view = dict(STATE.settings)
            view["aiConfigured"] = ai_key_configured()
            return self._send_json({"ok": True, "settings": view, "engineStatus": STATE.engine.status()})
        if path.startswith("/api/media/upload/"):
            stored = urllib.parse.unquote(path[len("/api/media/upload/"):])
            file_path = _safe_upload_path(stored)
            return self._serve_file(file_path, attachment=(qs.get("download") or ["0"])[0] == "1")
        if path.startswith("/api/media/output/"):
            name = urllib.parse.unquote(path[len("/api/media/output/"):])
            if not name or "/" in name or "\\" in name or ".." in name or ":" in name or _has_control_chars(name):
                raise ApiError(400, "无效文件名")
            try:
                out_root = OUTPUT_DIR.resolve()
                file_path = (OUTPUT_DIR / name).resolve()
            except (OSError, ValueError):
                raise ApiError(400, "无效文件名")
            if not file_path.is_relative_to(out_root):
                raise ApiError(400, "无效文件名")
            return self._serve_file(file_path, attachment=(qs.get("download") or ["0"])[0] == "1")
        raise ApiError(404, "接口不存在")

    def do_POST(self) -> None:
        self._body_pending = False
        self._body_length = 0
        try:
            self._body_length = max(0, int(self.headers.get("Content-Length") or 0))
        except ValueError:
            self._body_length = 0
        self._body_pending = self._body_length > 0
        try:
            if (self.headers.get("Transfer-Encoding") or "").strip():
                self.close_connection = True
                raise ApiError(400, "不支持分块传输编码")
            self._guard_request()
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)
            if path.startswith("/api/"):
                self._check_auth()
            if path == "/api/upload":
                ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                if ctype != "application/octet-stream":
                    raise ApiError(415, "上传需使用 application/octet-stream")
                return self._route_upload(qs)
            body = self._read_json()
            self._route_post(path, body)
        except ApiError as exc:
            self._error(exc.status, exc.message)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            _stderr("POST 处理异常:\n" + traceback.format_exc())
            self._error(500, "服务器内部错误")

    def _route_upload(self, qs: dict) -> None:
        kind = (qs.get("kind") or ["image"])[0]
        if kind not in UPLOAD_KINDS:
            raise ApiError(400, "不支持的上传类型")
        subdir, allowed = UPLOAD_KINDS[kind]
        original = (qs.get("name") or ["upload"])[0]
        original = Path(str(original).replace("\\", "/")).name[:160] or "upload"
        ext = Path(original).suffix.lower()
        if ext not in allowed:
            raise ApiError(400, f"不支持的文件格式：{ext or '未知'}")
        if (self.headers.get("Transfer-Encoding") or "").strip():
            self.close_connection = True
            raise ApiError(400, "不支持分块传输编码")
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise ApiError(400, "Content-Length 无效")
        if length <= 0:
            raise ApiError(400, "缺少文件内容")
        if length > MAX_UPLOAD_BYTES:
            raise ApiError(413, "文件过大（单个素材上限 800 MB）")
        folder = UPLOAD_DIR / subdir
        folder.mkdir(parents=True, exist_ok=True)
        stored_name = datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:8] + ext
        dest = folder / stored_name
        tmp = dest.with_name(stored_name + ".part")
        remaining = length
        try:
            with tmp.open("wb") as fh:
                while remaining > 0:
                    block = self.rfile.read(min(1024 * 1024, remaining))
                    if not block:
                        raise ApiError(400, "上传中断")
                    fh.write(block)
                    remaining -= len(block)
            self._body_pending = False
            os.replace(tmp, dest)
        except Exception:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        stored = f"{subdir}/{stored_name}"
        self._send_json({
            "ok": True, "stored": stored, "name": original, "kind": kind,
            "size": length, "url": "/api/media/upload/" + urllib.parse.quote(stored),
        })

    def _route_post(self, path: str, body: dict) -> None:
        if path == "/api/engine/start":
            return self._send_json({"ok": True, "engine": STATE.engine.start()})
        if path == "/api/engine/stop":
            return self._send_json({"ok": True, "engine": STATE.engine.stop()})
        if path == "/api/engine/restart":
            STATE.engine.stop()
            return self._send_json({"ok": True, "engine": STATE.engine.start()})
        if path == "/api/engine/free":
            return self._send_json(STATE.engine.free())
        if path == "/api/models/verify":
            rows = verify_models(STATE.settings["modelsDir"])
            return self._send_json({"ok": True, "rows": rows})
        if path == "/api/downloads/start":
            return self._send_json({"ok": True, **STATE.downloads.start()})
        if path == "/api/downloads/cancel":
            return self._send_json({"ok": True, **STATE.downloads.cancel()})
        if path == "/api/generate":
            rec = queue_generation(body)
            return self._send_json({"ok": True, "job": rec}, 201)
        if path == "/api/settings":
            if "telaExe" in body or "modelsDir" in body:
                raise ApiError(400, "tela 引擎与模型目录由安装目录托管，不能在界面修改")
            pending_key = None
            if "aiApiKey" in body:
                raw_key = body.get("aiApiKey")
                if not isinstance(raw_key, str):
                    raise ApiError(400, "设置项 aiApiKey 必须是字符串")
                if raw_key.strip():
                    if prompt_ai is None:
                        raise ApiError(500, "AI 模块不可用")
                    try:
                        pending_key = prompt_ai.validate_api_key(raw_key)
                    except prompt_ai.PromptAiError as exc:
                        raise ApiError(400, str(exc))
            clear_flag = False
            if "clearAiKey" in body:
                if not isinstance(body.get("clearAiKey"), bool):
                    raise ApiError(400, "设置项 clearAiKey 必须是布尔值")
                clear_flag = bool(body.get("clearAiKey"))
            if pending_key is not None and clear_flag:
                raise ApiError(400, "不能同时保存和清除 API Key")
            allowed = {
                "telaPort": int, "vramBudget": str, "ramBudget": str, "autoStartEngine": bool,
                "defaultSteps": int, "defaultSize": str, "defaultFrames": int, "defaultAudio": str,
                "loraStrength": float, "attnFp4": bool,
            }
            with STATE.settings_lock:
                old = STATE.settings
                merged = dict(old)
                for key, typ in allowed.items():
                    if key not in body:
                        continue
                    raw = body[key]
                    if typ is bool:
                        if not isinstance(raw, bool):
                            raise ApiError(400, f"设置项 {key} 必须是布尔值")
                        val = raw
                    elif typ is int:
                        if isinstance(raw, bool) or (isinstance(raw, float) and not raw.is_integer()):
                            raise ApiError(400, f"设置项 {key} 无效")
                        try:
                            val = int(raw)
                        except (TypeError, ValueError):
                            raise ApiError(400, f"设置项 {key} 无效")
                    elif typ is float:
                        if isinstance(raw, bool):
                            raise ApiError(400, f"设置项 {key} 无效")
                        try:
                            val = float(raw)
                        except (TypeError, ValueError):
                            raise ApiError(400, f"设置项 {key} 无效")
                    else:
                        if not isinstance(raw, str):
                            raise ApiError(400, f"设置项 {key} 必须是字符串")
                        val = raw
                    merged[key] = val
                merged = normalize_settings(merged)
                engine_keys = {"telaPort", "vramBudget", "ramBudget", "loraStrength", "attnFp4"}
                restart_needed = any(old.get(k) != merged.get(k) for k in engine_keys)
                try:
                    save_settings(merged)
                    if pending_key is not None:
                        save_ai_key(pending_key)
                    elif clear_flag:
                        clear_ai_key()
                except ApiError:
                    try:
                        save_settings(old)
                    except Exception:
                        pass
                    raise
                except OSError:
                    try:
                        save_settings(old)
                    except Exception:
                        pass
                    raise ApiError(500, "设置保存失败")
                STATE.settings = merged
                STATE.engine.state["settings"] = merged
                STATE.downloads.state["settings"] = merged
            view = dict(STATE.settings)
            view["aiConfigured"] = ai_key_configured()
            return self._send_json({"ok": True, "settings": view, "restartRequired": restart_needed})
        if path == "/api/prompt/optimize":
            return self._send_json(optimize_prompt(body))
        if path == "/api/open-folder":
            which = str(body.get("which") or "")
            targets = {
                "root": ROOT, "data": DATA_DIR, "outputs": OUTPUT_DIR, "uploads": UPLOAD_DIR,
                "models": Path(STATE.settings["modelsDir"]),
            }
            target = targets.get(which)
            if not target:
                raise ApiError(400, "未知目录")
            target.mkdir(parents=True, exist_ok=True)
            try:
                if IS_WIN:
                    os.startfile(str(target))
                else:
                    subprocess.Popen(["xdg-open", str(target)])
            except Exception as exc:
                traceback.print_exc()
                raise ApiError(500, "无法打开目录")
            return self._send_json({"ok": True})
        raise ApiError(404, "接口不存在")

    def do_DELETE(self) -> None:
        try:
            self._guard_request()
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path
            if path.startswith("/api/"):
                self._check_auth()
            if path.startswith("/api/library/"):
                rid = urllib.parse.unquote(path[len("/api/library/"):])
                rec = delete_record(rid)
                if not rec:
                    raise ApiError(404, "作品不存在")
                return self._send_json({"ok": True, "id": rid})
            if path.startswith("/api/jobs/"):
                rid = urllib.parse.unquote(path[len("/api/jobs/"):])
                rec = delete_record(rid)
                if not rec:
                    raise ApiError(404, "任务不存在")
                return self._send_json({"ok": True, "id": rid})
            raise ApiError(404, "接口不存在")
        except ApiError as exc:
            self._error(exc.status, exc.message)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            _stderr("DELETE 处理异常:\n" + traceback.format_exc())
            self._error(500, "服务器内部错误")

    def do_OPTIONS(self) -> None:
        self._error(405, "不支持跨域请求")


def _quiet_http_server(addr, handler_cls):
    class Server(ThreadingHTTPServer):
        daemon_threads = True
        allow_reuse_address = False
        max_connections = MAX_CONNECTIONS

        def __init__(self, *args, **kwargs):
            self._active_lock = threading.Lock()
            self._active = 0
            super().__init__(*args, **kwargs)

        def server_bind(self):
            # Windows 上 SO_REUSEADDR 允许他人共绑同一端口；改用独占绑定避免端口劫持。
            if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                try:
                    self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                except OSError:
                    pass
            super().server_bind()

        def process_request(self, request, client_address):
            with self._active_lock:
                if self._active >= self.max_connections:
                    try:
                        request.sendall(
                            b"HTTP/1.1 503 Service Unavailable\r\n"
                            b"Content-Length: 0\r\nConnection: close\r\n"
                            b"X-Content-Type-Options: nosniff\r\n"
                            b"Content-Security-Policy: default-src 'none'\r\n\r\n"
                        )
                    except OSError:
                        pass
                    try:
                        request.close()
                    except OSError:
                        pass
                    return
                self._active += 1
            try:
                super().process_request(request, client_address)
            except Exception:
                with self._active_lock:
                    self._active -= 1
                raise

        def process_request_thread(self, request, client_address):
            try:
                super().process_request_thread(request, client_address)
            finally:
                with self._active_lock:
                    self._active -= 1
    return Server(addr, handler_cls)


def init_state() -> AppState:
    global STATE
    if STATE is None:
        STATE = AppState()
    return STATE


def start_server(port: int = 17900) -> tuple[ThreadingHTTPServer, AppState]:
    state = init_state()
    httpd = _quiet_http_server(("127.0.0.1", int(port)), Handler)
    threading.Thread(target=httpd.serve_forever, name="aoman-http", daemon=True).start()
    if state.settings.get("autoStartEngine"):
        threading.Thread(target=state.engine.start, name="aoman-engine-autostart", daemon=True).start()
    return httpd, state


def stop_server(httpd: ThreadingHTTPServer, state: AppState) -> None:
    try:
        state.downloads.cancel()
    except Exception:
        pass
    # Only shut down an engine this app started; an external engine belongs to another client.
    try:
        if state.engine.proc and not state.engine.external:
            state.engine.stop()
    except Exception:
        pass
    try:
        httpd.shutdown()
        httpd.server_close()
    except Exception:
        pass


def main() -> None:
    parser = argparse.ArgumentParser(description="傲慢 AOMAN 本地服务")
    default_port = 17900 if getattr(sys, "frozen", False) else int(os.environ.get("AOMAN_PORT", "17900"))
    parser.add_argument("--port", type=int, default=default_port)
    args = parser.parse_args()
    httpd, state = start_server(args.port)
    print(f"傲慢 AOMAN v{VERSION} 本地服务已启动：http://127.0.0.1:{args.port}")
    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        pass
    finally:
        stop_server(httpd, state)


if __name__ == "__main__":
    main()
