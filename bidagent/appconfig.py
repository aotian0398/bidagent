# -*- coding: utf-8 -*-
"""本地配置：LLM 配置（API Key 用 Windows DPAPI 加密）、上次项目路径。"""
from __future__ import annotations

import base64
import ctypes
import json
import os
import sys
from ctypes import wintypes
from pathlib import Path
from typing import Any

from .llm import normalize_custom_headers, normalize_session_id
from .model_presets import infer_provider_id, provider_by_id


DEFAULT_LLM = {
    "provider": "deepseek",
    "base_url": "https://api.deepseek.com",
    "api_key": "",
    "model": "deepseek-flash",
    "temperature": 0.2,
    "max_tokens": 4096,
    "use_tools": True,
    "image_model": "",
    "session_id": "",
    "custom_headers": {},
}

DEFAULT_PROJECT = {
    "procurement": "",
    "announcement": "",
    "package": "",
    "biz": "",
    "tech": "",
    "tech_spec": "",
    "asset_db": "",
    "asset_excel": "",
    "asset_root": "",
    "out_root": "",
    "rules": "",
}


def app_home() -> Path:
    env = os.environ.get("BID_AGENT_HOME")
    if env:
        p = Path(env)
    elif getattr(sys, "frozen", False):
        p = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "BidAgent"
    else:
        p = Path(__file__).resolve().parent.parent / "config"
    p.mkdir(parents=True, exist_ok=True)
    return p


# ---------------- Windows DPAPI ----------------

class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi(data: bytes, protect: bool) -> bytes:
    if os.name != "nt":
        raise OSError("DPAPI 仅在 Windows 可用")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = _DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = _DATA_BLOB()
    if protect:
        ok = crypt32.CryptProtectData(ctypes.byref(blob_in), None, None, None, None, 0,
                                      ctypes.byref(blob_out))
    else:
        ok = crypt32.CryptUnprotectData(ctypes.byref(blob_in), None, None, None, None, 0,
                                        ctypes.byref(blob_out))
    if not ok:
        raise OSError(f"DPAPI 调用失败：{ctypes.GetLastError()}")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def protect_text(text: str) -> str:
    if not text:
        return ""
    if os.name == "nt":
        try:
            return "dpapi:" + base64.b64encode(_dpapi(text.encode("utf-8"), True)).decode("ascii")
        except Exception:
            pass
    return "plain:" + base64.b64encode(text.encode("utf-8")).decode("ascii")


def unprotect_text(value: str) -> tuple[str, str]:
    """返回 (明文, 错误信息)。"""
    if not value:
        return "", ""
    try:
        if value.startswith("dpapi:"):
            raw = base64.b64decode(value[len("dpapi:"):])
            return _dpapi(raw, False).decode("utf-8"), ""
        if value.startswith("plain:"):
            return base64.b64decode(value[len("plain:"):]).decode("utf-8"), "API Key 当前为未加密存储"
        return value, ""
    except Exception as e:
        return "", f"API Key 解密失败：{e}"


# ---------------- LLM config ----------------

def llm_config_path() -> Path:
    return app_home() / "llm.json"


def load_llm_config() -> dict[str, Any]:
    cfg = dict(DEFAULT_LLM)
    cfg["custom_headers"] = {}
    p = llm_config_path()
    if not p.exists():
        return cfg
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        for k in cfg:
            if k in data:
                cfg[k] = dict(data[k]) if k == "custom_headers" and isinstance(data[k], dict) else data[k]
        key, err = unprotect_text(str(data.get("api_key", "")))
        cfg["api_key"] = key
        if err:
            cfg["_api_key_error"] = err
        try:
            cfg["custom_headers"] = normalize_custom_headers(cfg.get("custom_headers") or {})
        except ValueError as e:
            cfg["_headers_error"] = str(e)
            cfg["custom_headers"] = {}
        try:
            cfg["session_id"] = normalize_session_id(cfg.get("session_id") or "")
        except ValueError as e:
            cfg["_session_error"] = str(e)
            cfg["session_id"] = ""
        pid = str(cfg.get("provider", ""))
        inferred = infer_provider_id(str(cfg.get("base_url", "")))
        if "provider" not in data or not provider_by_id(pid):
            cfg["provider"] = inferred
        elif pid != "custom" and inferred != pid:
            cfg["provider"] = inferred
    except Exception as e:
        cfg["_error"] = f"读取配置失败：{e}"
    return cfg


def save_llm_config(cfg: dict[str, Any]) -> None:
    provider = str(cfg.get("provider", "")).strip()
    if not provider:
        provider = infer_provider_id(str(cfg.get("base_url", "")))
    custom_headers = normalize_custom_headers(cfg.get("custom_headers") or {})
    session_id = normalize_session_id(cfg.get("session_id") or "")
    out = {
        "provider": provider,
        "base_url": str(cfg.get("base_url", "")).strip(),
        "model": str(cfg.get("model", "")).strip(),
        "temperature": float(cfg.get("temperature", 0.2)),
        "max_tokens": int(cfg.get("max_tokens", 4096)),
        "use_tools": bool(cfg.get("use_tools", True)),
        "image_model": str(cfg.get("image_model", "")).strip(),
        "session_id": session_id,
        "custom_headers": custom_headers,
        "api_key": protect_text(str(cfg.get("api_key", ""))),
    }
    p = llm_config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")


# ---------------- project config ----------------

def project_config_path() -> Path:
    return app_home() / "project.json"


def load_project_config() -> dict[str, str]:
    cfg = dict(DEFAULT_PROJECT)
    p = project_config_path()
    if p.exists():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            for k in cfg:
                if k in data:
                    cfg[k] = str(data[k] or "")
        except Exception:
            pass
    return cfg


def save_project_config(cfg: dict[str, str]) -> None:
    out = {k: str(cfg.get(k, "") or "") for k in DEFAULT_PROJECT}
    project_config_path().write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
