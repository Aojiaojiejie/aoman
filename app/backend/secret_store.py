"""本机机密存储：用 Windows DPAPI 加密 API Key，密文落盘且不回显。"""
from __future__ import annotations

import base64
import ctypes
import os
import secrets
from pathlib import Path

_ENTROPY = b"aoman-ai-key-v1.4"
_UI_FORBIDDEN = 0x1


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _blob(data: bytes) -> tuple[_DataBlob, ctypes.Array]:
    buf = ctypes.create_string_buffer(data, len(data))
    return _DataBlob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf


def _dpapi(protect: bool, data: bytes) -> bytes:
    if os.name != "nt":
        raise OSError("DPAPI 仅在 Windows 可用")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    blob_in, _keep_in = _blob(data)
    entropy, _keep_entropy = _blob(_ENTROPY)
    blob_out = _DataBlob()
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    if protect:
        ok = fn(ctypes.byref(blob_in), "AomanAiKey", ctypes.byref(entropy),
                None, None, _UI_FORBIDDEN, ctypes.byref(blob_out))
    else:
        ok = fn(ctypes.byref(blob_in), None, ctypes.byref(entropy),
                None, None, _UI_FORBIDDEN, ctypes.byref(blob_out))
    if not ok:
        raise OSError(f"DPAPI 调用失败（错误码 {ctypes.GetLastError()}）")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def protect_text(secret: str) -> str:
    return base64.b64encode(_dpapi(True, secret.encode("utf-8"))).decode("ascii")


def unprotect_text(blob: str) -> str | None:
    if not isinstance(blob, str) or not blob:
        return None
    try:
        raw = _dpapi(False, base64.b64decode(blob, validate=True))
        return raw.decode("utf-8")
    except Exception:
        return None


def write_secret(path: Path, secret: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{secrets.token_hex(4)}.tmp")
    tmp.write_text(protect_text(secret), encoding="ascii")
    try:
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def read_secret(path: Path) -> str | None:
    try:
        return unprotect_text(path.read_text(encoding="ascii").strip())
    except (OSError, UnicodeError, ValueError):
        return None


def clear_secret(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass
