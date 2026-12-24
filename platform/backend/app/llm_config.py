# -*- coding: utf-8 -*-
from __future__ import annotations

import json
from typing import Optional

from bidagent.llm import (
    LLMConfig,
    normalize_custom_headers,
    normalize_session_id,
)
from bidagent.model_presets import infer_provider_id

from . import db, security
from .settings import platform_llm_config
from .schemas import ModelConfigIn


def _row_headers(row: Optional[dict]) -> dict[str, str]:
    if not row or not row.get("custom_headers_json"):
        return {}
    try:
        return normalize_custom_headers(json.loads(row["custom_headers_json"]))
    except Exception:
        return {}


def model_state(user_id: int) -> dict:
    platform = platform_llm_config()
    row = db.fetchone("SELECT * FROM model_configs WHERE user_id=?", (user_id,))
    if row and row.get("source") == "user" and row.get("base_url") and row.get("model"):
        return {
            "source": "user",
            "provider": infer_provider_id(row.get("base_url", "")),
            "base_url": row.get("base_url", ""),
            "model": row.get("model", ""),
            "has_api_key": bool(row.get("api_key_enc")),
            "temperature": row.get("temperature", 0.2),
            "max_tokens": row.get("max_tokens", 6000),
            "use_tools": bool(row.get("use_tools", False)),
            "session_id": row.get("session_id", ""),
            "custom_headers": _row_headers(row),
            "platform_configured": bool(platform),
        }
    if platform:
        return {
            "source": "platform",
            "provider": infer_provider_id(platform.base_url),
            "base_url": platform.base_url,
            "model": platform.model,
            "has_api_key": bool(platform.api_key),
            "temperature": platform.temperature,
            "max_tokens": platform.max_tokens,
            "use_tools": bool(platform.use_tools),
            "session_id": platform.session_id,
            # 平台默认模型的自定义头可能含密钥，不向前端回显。
            "custom_headers": {},
            "has_custom_headers": bool(platform.custom_headers),
            "platform_configured": True,
        }
    return {
        "source": "none",
        "provider": "custom",
        "base_url": "",
        "model": "",
        "has_api_key": False,
        "temperature": 0.2,
        "max_tokens": 6000,
        "use_tools": False,
        "session_id": "",
        "custom_headers": {},
        "has_custom_headers": False,
        "platform_configured": False,
    }


def resolve_llm_config(user_id: int) -> Optional[LLMConfig]:
    row = db.fetchone("SELECT * FROM model_configs WHERE user_id=?", (user_id,))
    if row and row.get("source") == "user" and row.get("base_url") and row.get("model"):
        return LLMConfig(
            base_url=row.get("base_url", ""),
            api_key=security.decrypt_secret(row.get("api_key_enc", "")),
            model=row.get("model", ""),
            temperature=float(row.get("temperature", 0.2)),
            max_tokens=int(row.get("max_tokens", 6000)),
            use_tools=bool(row.get("use_tools", False)),
            session_id=row.get("session_id", ""),
            custom_headers=_row_headers(row),
        )
    return platform_llm_config()


def save_model_config(user_id: int, body: ModelConfigIn) -> dict:
    source = (body.source or "user").strip().lower()
    if source not in ("platform", "user"):
        raise ValueError("source 只能是 platform 或 user")
    if source == "platform":
        db.execute("DELETE FROM model_configs WHERE user_id=?", (user_id,))
        return model_state(user_id)
    base_url = body.base_url.strip().rstrip("/")
    model = body.model.strip()
    if not base_url or not model:
        raise ValueError("使用自有模型时必须填写 Base URL 和模型名称")
    old = db.fetchone("SELECT * FROM model_configs WHERE user_id=?", (user_id,))
    if body.api_key is not None:
        enc = security.encrypt_secret(body.api_key.strip())
    else:
        enc = (old or {}).get("api_key_enc", "")
    if body.custom_headers is not None:
        custom_headers = normalize_custom_headers(body.custom_headers)
    else:
        custom_headers = _row_headers(old)
    if body.session_id is not None:
        session_id = normalize_session_id(body.session_id)
    else:
        session_id = str((old or {}).get("session_id", "") or "")
    temperature = max(0.0, min(2.0, float(body.temperature)))
    max_tokens = max(256, min(32000, int(body.max_tokens)))
    db.execute(
        "INSERT INTO model_configs(user_id, source, base_url, api_key_enc, model, temperature, max_tokens, use_tools, "
        "session_id, custom_headers_json, updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(user_id) DO UPDATE SET source=excluded.source, base_url=excluded.base_url, "
        "api_key_enc=excluded.api_key_enc, model=excluded.model, temperature=excluded.temperature, "
        "max_tokens=excluded.max_tokens, use_tools=excluded.use_tools, session_id=excluded.session_id, "
        "custom_headers_json=excluded.custom_headers_json, updated_at=excluded.updated_at",
        (user_id, "user", base_url, enc, model, temperature, max_tokens, 1 if body.use_tools else 0,
         session_id, json.dumps(custom_headers, ensure_ascii=False), db.now()),
    )
    return model_state(user_id)
