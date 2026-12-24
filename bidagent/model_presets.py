# -*- coding: utf-8 -*-
"""常见 OpenAI 兼容模型服务商预设（桌面版与平台版共用）。

只预填 Base URL、默认模型和可选图片模型；API Key 由用户自己填写。
模型名称会随厂商更新，界面允许直接修改模型文字。
"""
from __future__ import annotations

from typing import Any, Optional

PROVIDERS: list[dict[str, Any]] = [
    {
        "id": "deepseek",
        "name": "DeepSeek",
        "base_url": "https://api.deepseek.com",
        "models": ["deepseek-flash", "deepseek-v4-pro"],
        "image_models": [],
        "key_url": "https://platform.deepseek.com/api_keys",
        "note": "DeepSeek 官方 OpenAI 兼容接口",
    },
    {
        "id": "kimi",
        "name": "Kimi（月之暗面）",
        "base_url": "https://api.moonshot.cn/v1",
        "models": ["kimi-k3.1-pro", "kimi-k3.1-pro-highspeed", "kimi-k3"],
        "image_models": [],
        "key_url": "https://platform.kimi.com/console/api-keys",
        "note": "Kimi 开放平台",
    },
    {
        "id": "glm",
        "name": "智谱 GLM",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "models": ["glm-5.4", "glm-5.3", "glm-5.3-flash", "glm-5.3-flashx", "glm-5.2", "glm-4.7"],
        "image_models": ["glm-image"],
        "key_url": "https://bigmodel.cn/usercenter/proj-mgmt/apikeys",
        "note": "智谱开放平台",
    },
    {
        "id": "qwen",
        "name": "通义千问（阿里云百炼）",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "models": ["qwen4-max", "qwen3.8-max", "qwen3.7-plus", "qwen3.8-flash"],
        "image_models": [],
        "key_url": "https://bailian.console.aliyun.com/",
        "note": "使用北京地域通用兼容地址；也可换成控制台给出的业务空间专属域名",
    },
    {
        "id": "openai",
        "name": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "models": ["gpt-6.3-astra", "gpt-6.2-astra", "gpt-4.1-mini", "gpt-4.1"],
        "image_models": ["gpt-image-1"],
        "key_url": "https://platform.openai.com/api-keys",
        "note": "可能需要可用的网络环境；模型名以账号实际可用为准",
    },
    {
        "id": "gemini",
        "name": "Google Gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "models": ["gemini-3.1-flash", "gemini-3.1-pro", "gemini-2.5-flash", "gemini-2.5-pro"],
        "image_models": [],
        "key_url": "https://aistudio.google.com/apikey",
        "note": "使用 Gemini 的 OpenAI 兼容接口；可能需要可用的网络环境",
    },
    {
        "id": "openrouter",
        "name": "OpenRouter",
        "base_url": "https://openrouter.ai/api/v1",
        "models": ["openrouter/auto", "openai/gpt-4o-mini", "deepseek/deepseek-chat"],
        "image_models": [],
        "key_url": "https://openrouter.ai/keys",
        "note": "一个 Key 可调用多家模型；模型 ID 可在 OpenRouter 模型页查询",
    },
    {
        "id": "groq",
        "name": "Groq",
        "base_url": "https://api.groq.com/openai/v1",
        "models": ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"],
        "image_models": [],
        "key_url": "https://console.groq.com/keys",
        "note": "低延迟文本调用",
    },
    {
        "id": "ollama",
        "name": "本地 Ollama",
        "base_url": "http://127.0.0.1:11434/v1",
        "models": ["qwen3:8b", "llama3.1:8b"],
        "image_models": [],
        "key_url": "",
        "note": "本机 Ollama 已拉取对应模型；API Key 可留空",
    },
    {
        "id": "opencodego",
        "name": "OpenCode Go",
        "base_url": "https://opencode.ai/inference/go/openai/v1",
        "models": [
            "deepseek-v4.1-flash",
            "glm-5.4",
            "glm-5.3",
            "glm-5.3-flash",
            "kimi-k3.2-flash",
            "kimi-k3.1-pro",
            "kimi-k3",
            "deepseek-v4-pro",
            "minimax-m4",
            "minimax-m3.1-flash",
            "mimo-v2.6-pro",
            "mimo-v2.6-flash",
        ],
        "image_models": [],
        "key_url": "https://opencode.ai/console",
        "note": "OpenCode Go 订阅，使用 Console API Key；请求自动携带 x-opencode-session 会话头",
        "requires_session": True,
        "session_header": "x-opencode-session",
    },
]

CUSTOM_PROVIDER: dict[str, Any] = {
    "id": "custom",
    "name": "自定义（手动填写）",
    "base_url": "",
    "models": [],
    "image_models": [],
    "key_url": "",
    "note": "手动填写 Base URL 和模型名称",
}

PROVIDER_CHOICES: list[dict[str, Any]] = PROVIDERS + [CUSTOM_PROVIDER]
_BY_ID = {p["id"]: p for p in PROVIDER_CHOICES}


def provider_by_id(provider_id: str) -> Optional[dict[str, Any]]:
    return _BY_ID.get(str(provider_id or "").strip())


def _canon(url: str) -> str:
    s = str(url or "").strip().lower().rstrip("/")
    if s.endswith("/chat/completions"):
        s = s[:-len("/chat/completions")].rstrip("/")
    if s.endswith("/v1"):
        s = s[:-3].rstrip("/")
    return s


def infer_provider_id(base_url: str) -> str:
    target = _canon(base_url)
    if not target:
        return "custom"
    for p in PROVIDERS:
        if _canon(p.get("base_url", "")) == target:
            return p["id"]
    return "custom"


def provider_name(provider_id: str) -> str:
    p = provider_by_id(provider_id)
    return p["name"] if p else CUSTOM_PROVIDER["name"]


def provider_models(provider_id: str) -> list[str]:
    p = provider_by_id(provider_id)
    return list(p.get("models") or []) if p else []


def provider_image_models(provider_id: str) -> list[str]:
    p = provider_by_id(provider_id)
    return list(p.get("image_models") or []) if p else []


def provider_key_url(provider_id: str) -> str:
    p = provider_by_id(provider_id)
    return str(p.get("key_url") or "") if p else ""
