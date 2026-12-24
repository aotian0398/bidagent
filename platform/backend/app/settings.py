# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

from cryptography.fernet import Fernet

from bidagent.llm import LLMConfig, normalize_custom_headers, normalize_session_id

PLATFORM_DIR = Path(__file__).resolve().parents[2]


def data_dir() -> Path:
    p = Path(os.getenv("BIDAGENT_DATA_DIR", str(PLATFORM_DIR / "data"))).expanduser().resolve()
    p.mkdir(parents=True, exist_ok=True)
    return p


def db_path() -> Path:
    return data_dir() / "platform.db"


def projects_dir() -> Path:
    p = data_dir() / "projects"
    p.mkdir(parents=True, exist_ok=True)
    return p


def secret_key() -> bytes:
    env = os.getenv("BIDAGENT_SECRET_KEY", "").strip()
    if env:
        return env.encode("utf-8")
    path = data_dir() / ".secret"
    if path.exists():
        return path.read_bytes().strip()
    key = Fernet.generate_key()
    path.write_bytes(key)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return key


def platform_llm_config() -> Optional[LLMConfig]:
    base = os.getenv("BIDAGENT_PLATFORM_LLM_BASE_URL", "").strip()
    model = os.getenv("BIDAGENT_PLATFORM_LLM_MODEL", "").strip()
    key = os.getenv("BIDAGENT_PLATFORM_LLM_API_KEY", "").strip()
    if not base or not model:
        return None
    try:
        temperature = float(os.getenv("BIDAGENT_PLATFORM_LLM_TEMPERATURE", "0.2"))
    except ValueError:
        temperature = 0.2
    try:
        max_tokens = int(os.getenv("BIDAGENT_PLATFORM_LLM_MAX_TOKENS", "6000"))
    except ValueError:
        max_tokens = 6000
    raw_headers = os.getenv("BIDAGENT_PLATFORM_LLM_CUSTOM_HEADERS", "").strip()
    if raw_headers:
        try:
            headers_value = json.loads(raw_headers)
        except json.JSONDecodeError as e:
            raise ValueError("BIDAGENT_PLATFORM_LLM_CUSTOM_HEADERS 必须为合法 JSON 对象") from e
        custom_headers = normalize_custom_headers(headers_value)
    else:
        custom_headers = {}
    session_id = normalize_session_id(os.getenv("BIDAGENT_PLATFORM_LLM_SESSION_ID", ""))
    return LLMConfig(base_url=base, api_key=key, model=model,
                     temperature=temperature, max_tokens=max_tokens, use_tools=False,
                     session_id=session_id, custom_headers=custom_headers)


def max_upload_bytes() -> int:
    try:
        return int(os.getenv("BIDAGENT_MAX_UPLOAD_BYTES", str(320 * 1024 * 1024)))
    except ValueError:
        return 320 * 1024 * 1024


def default_quota() -> int:
    try:
        return int(os.getenv("BIDAGENT_DEFAULT_QUOTA", "20"))
    except ValueError:
        return 20


def session_days() -> int:
    try:
        return int(os.getenv("BIDAGENT_SESSION_DAYS", "30"))
    except ValueError:
        return 30


def cors_origins() -> list[str]:
    raw = os.getenv("BIDAGENT_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
    return [x.strip() for x in raw.split(",") if x.strip()]


def web_dist() -> Path:
    return PLATFORM_DIR / "web" / "dist"
