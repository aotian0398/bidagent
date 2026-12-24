# -*- coding: utf-8 -*-
from __future__ import annotations

from typing import Optional

from bidagent.llm import LLMConfig
from bidagent.model_presets import infer_provider_id

from . import db, security
from .settings import platform_llm_config
from .schemas import ModelConfigIn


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
    temperature = max(0.0, min(2.0, float(body.temperature)))
    max_tokens = max(256, min(32000, int(body.max_tokens)))
    db.execute(
        "INSERT INTO model_configs(user_id, source, base_url, api_key_enc, model, temperature, max_tokens, use_tools, updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(user_id) DO UPDATE SET source=excluded.source, base_url=excluded.base_url, "
        "api_key_enc=excluded.api_key_enc, model=excluded.model, temperature=excluded.temperature, "
        "max_tokens=excluded.max_tokens, use_tools=excluded.use_tools, updated_at=excluded.updated_at",
        (user_id, "user", base_url, enc, model, temperature, max_tokens, 1 if body.use_tools else 0, db.now()),
    )
    return model_state(user_id)
