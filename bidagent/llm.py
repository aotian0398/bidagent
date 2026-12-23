# -*- coding: utf-8 -*-
"""OpenAI 兼容 Chat Completions 客户端（仅标准库）。"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Optional


class LLMError(RuntimeError):
    def __init__(self, message: str, status: Optional[int] = None, body: str = ""):
        super().__init__(message)
        self.status = status
        self.body = body


@dataclass
class LLMConfig:
    base_url: str
    api_key: str
    model: str
    temperature: float = 0.2
    max_tokens: int = 4096
    use_tools: bool = True

    def endpoint(self) -> str:
        base = (self.base_url or "").strip().rstrip("/")
        if not base:
            raise LLMError("未配置 API Base URL")
        if base.endswith("/chat/completions"):
            return base
        return base + "/chat/completions"


class OpenAICompatibleClient:
    def __init__(self, cfg: LLMConfig, timeout: int = 120):
        self.cfg = cfg
        self.timeout = timeout

    def _post(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not self.cfg.model:
            raise LLMError("未配置模型名称")
        url = self.cfg.endpoint()
        data = json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json; charset=utf-8", "Accept": "application/json"}
        if self.cfg.api_key:
            headers["Authorization"] = f"Bearer {self.cfg.api_key}"
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                body = resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")
            msg = f"HTTP {e.code}"
            try:
                j = json.loads(body)
                msg += "：" + str(j.get("error", {}).get("message") or j.get("message") or body[:400])
            except Exception:
                msg += "：" + body[:400]
            raise LLMError(msg, e.code, body) from None
        except urllib.error.URLError as e:
            raise LLMError(f"网络请求失败：{e.reason}") from None
        except TimeoutError:
            raise LLMError(f"请求超时（{self.timeout}s）") from None
        try:
            return json.loads(body)
        except Exception:
            raise LLMError("接口返回不是合法 JSON：" + body[:300])

    def chat(self, messages: list[dict[str, Any]], tools: Optional[list[dict[str, Any]]] = None,
             tool_choice: Any = None, max_tokens: Optional[int] = None,
             temperature: Optional[float] = None) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.cfg.model,
            "messages": messages,
            "temperature": self.cfg.temperature if temperature is None else temperature,
            "max_tokens": self.cfg.max_tokens if max_tokens is None else max_tokens,
            "stream": False,
        }
        if tools and self.cfg.use_tools:
            payload["tools"] = tools
            if tool_choice is not None:
                payload["tool_choice"] = tool_choice
        resp = self._post(payload)
        try:
            return resp["choices"][0]["message"]
        except Exception:
            raise LLMError("接口返回缺少 choices[0].message：" + json.dumps(resp, ensure_ascii=False)[:400])

    def test_connection(self) -> str:
        msg = self.chat(
            [{"role": "user", "content": "只回复：OK"}],
            max_tokens=8,
            temperature=0,
        )
        return str(msg.get("content") or "").strip() or "连接成功"
