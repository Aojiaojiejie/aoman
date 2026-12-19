"""安装凭据：绑定安装根目录、随机 seal 与 HMAC，供安装器写入、卸载器校验。"""
from __future__ import annotations

import base64
import ctypes
import hashlib
import hmac
import json
import os
import secrets
from pathlib import Path

from version import VERSION

SEAL_REL = Path("client") / "install.seal"
_DPAPI_ENTROPY = b"aoman-install-seal-v1.3"
_CRYPTPROTECT_UI_FORBIDDEN = 0x1


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _blob_in(data: bytes) -> tuple[_DataBlob, ctypes.Array]:
    buf = ctypes.create_string_buffer(data, len(data))
    return _DataBlob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf


def _dpapi(protect: bool, data: bytes) -> bytes:
    if os.name != "nt":
        raise OSError("DPAPI 仅在 Windows 可用")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    blob_in, _keep_in = _blob_in(data)
    entropy, _keep_entropy = _blob_in(_DPAPI_ENTROPY)
    blob_out = _DataBlob()
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    if protect:
        ok = fn(ctypes.byref(blob_in), "AomanInstallKey", ctypes.byref(entropy),
                None, None, _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(blob_out))
    else:
        ok = fn(ctypes.byref(blob_in), None, ctypes.byref(entropy),
                None, None, _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(blob_out))
    if not ok:
        raise OSError(f"DPAPI 调用失败（错误码 {ctypes.GetLastError()}）")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def root_key(root: Path | str) -> str:
    try:
        return str(Path(root).resolve()).casefold()
    except OSError:
        return str(root).casefold()


def seal_path(root: Path | str) -> Path:
    return Path(root) / SEAL_REL


def compute_token(root: Path | str, seal: str, key: bytes) -> str:
    if not isinstance(key, (bytes, bytearray)) or len(key) < 16:
        raise ValueError("invalid install key")
    message = f"{root_key(root)}|{seal}|{VERSION}".encode("utf-8")
    return hmac.new(bytes(key), message, hashlib.sha256).hexdigest()


def _protect_key(key: bytes) -> str:
    return base64.b64encode(_dpapi(True, key)).decode("ascii")


def _unprotect_key(key_blob: str) -> bytes | None:
    if not isinstance(key_blob, str) or not key_blob:
        return None
    try:
        key = _dpapi(False, base64.b64decode(key_blob, validate=True))
    except Exception:
        return None
    return key if len(key) == 32 else None


def create_seal(root: Path | str) -> tuple[str, str, str]:
    """返回 (seal, token, key_blob)；密钥仅以 DPAPI 保护后的形式交给注册表保存。"""
    key = os.urandom(32)
    seal = secrets.token_hex(32)
    token = compute_token(root, seal, key)
    data = {"version": VERSION, "seal": seal, "token": token, "root": root_key(root)}
    target = seal_path(root)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, target)
    return seal, token, _protect_key(key)


def read_seal_file(root: Path | str) -> dict | None:
    try:
        data = json.loads(seal_path(root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _ascii(value: object) -> bytes | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return value.encode("ascii")
    except UnicodeEncodeError:
        return None


def verify_seal(root: Path | str, seal: str, token: str, registry_root: str | None = None,
                key_blob: str | None = None) -> bool:
    seal_b, token_b = _ascii(seal), _ascii(token)
    key = _unprotect_key(key_blob) if key_blob is not None else None
    if not seal_b or not token_b or key is None:
        return False
    if registry_root is not None and root_key(registry_root) != root_key(root):
        return False
    data = read_seal_file(root)
    if not data:
        return False
    if data.get("version") != VERSION or data.get("seal") != seal or data.get("root") != root_key(root):
        return False
    expected = compute_token(root, seal, key).encode("ascii")
    file_token = _ascii(data.get("token"))
    return bool(file_token and hmac.compare_digest(file_token, expected) and hmac.compare_digest(token_b, expected))
