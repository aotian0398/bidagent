# -*- coding: utf-8 -*-
"""OpenAI 兼容 Chat Completions 客户端（仅标准库）。

除 API Key 外，还支持自定义请求头与会话 ID：
- 自定义请求头会合并进每次 Chat / Images 请求；
- 会话 ID 通过 ``x-opencode-session`` 发送；
- OpenCode Go 地址在未显式配置会话 ID 时，每个客户端实例自动生成一个稳定会话。
"""
from __future__ import annotations

import base64
import json
import re
import secrets
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Optional

from . import __version__


_HEADER_NAME_RE = re.compile(r"^[!#$%&'*+\-.^_`|~0-9A-Za-z]+$")
_FORBIDDEN_HEADERS = {
    "host", "content-length", "transfer-encoding", "connection",
    "upgrade", "proxy-authorization", "proxy-authenticate", "te", "trailer",
}
_SESSION_HEADER = "x-opencode-session"


def new_session_id() -> str:
    """生成新的 OpenCode 风格会话 ID。"""
    return "ses_" + secrets.token_hex(16)


def is_opencode_go_base_url(base_url: str) -> bool:
    """判断 Base URL 是否为 OpenCode Go 推理网关（含其代理路径）。"""
    try:
        u = urllib.parse.urlparse(str(base_url or "").strip())
    except Exception:
        return False
    host = (u.hostname or "").lower()
    path = (u.path or "").lower()
    return (host == "opencode.ai" or host.endswith(".opencode.ai")) and path.startswith("/inference/go")


def normalize_session_id(value: Any) -> str:
    s = str(value or "").strip()
    if not s:
        return ""
    if len(s) > 256:
        raise ValueError("Session ID 过长（最多 256 个字符）")
    if any(ord(c) < 32 or ord(c) == 127 for c in s):
        raise ValueError("Session ID 不能包含换行或其他控制字符")
    try:
        s.encode("latin-1")
    except UnicodeEncodeError:
        raise ValueError("Session ID 仅支持 ASCII / Latin-1 字符") from None
    return s


def _set_header(headers: dict[str, str], name: str, value: str) -> None:
    """按不区分大小写的头名写入，避免重复头。"""
    for old in list(headers):
        if old.lower() == name.lower():
            del headers[old]
    headers[name] = value


def normalize_custom_headers(value: Any) -> dict[str, str]:
    """规范化自定义请求头。

    支持 ``dict``，或每行一个 ``Name: Value`` 的文本（空行与 # 开头的注释忽略）。
    请求头名称、值会做基本校验，拒绝换行注入、非法名称和会破坏 HTTP 传输的逐跳请求头。
    """
    if value is None or value == "":
        return {}
    pairs: list[tuple[str, str]] = []
    if isinstance(value, Mapping):
        for name, val in value.items():
            pairs.append((str(name), "" if val is None else str(val)))
    elif isinstance(value, str):
        for lineno, line in enumerate(value.splitlines(), 1):
            raw = line.strip()
            if not raw or raw.startswith("#"):
                continue
            if ":" not in raw:
                raise ValueError(f"自定义请求头第 {lineno} 行缺少冒号，格式应为 Name: Value")
            name, val = raw.split(":", 1)
            pairs.append((name.strip(), val.strip()))
    else:
        raise ValueError("自定义请求头必须为键值对象，或每行 Name: Value 的文本")

    out: dict[str, str] = {}
    for raw_name, raw_val in pairs:
        name = str(raw_name).strip()
        val = str(raw_val).strip()
        if not name or not _HEADER_NAME_RE.match(name):
            raise ValueError(f"非法请求头名称：{name!r}")
        if name.lower() in _FORBIDDEN_HEADERS:
            raise ValueError(f"不允许自定义请求头：{name}")
        if any(ord(c) < 32 or ord(c) == 127 for c in val):
            raise ValueError(f"请求头 {name} 的值不能包含换行或控制字符")
        try:
            val.encode("latin-1")
        except UnicodeEncodeError:
            raise ValueError(f"请求头 {name} 的值仅支持 ASCII / Latin-1 字符") from None
        _set_header(out, name, val)
    return out


def format_custom_headers(value: Any) -> str:
    """把自定义请求头格式化为配置界面可编辑的文本。"""
    return "\n".join(f"{k}: {v}" for k, v in normalize_custom_headers(value).items())


def _merged_headers(cfg: "LLMConfig", session_id: Optional[str] = None) -> dict[str, str]:
    headers: dict[str, str] = {
        "Content-Type": "application/json; charset=utf-8",
        "Accept": "application/json",
        "User-Agent": f"BidAgent/{__version__}",
    }
    if cfg.api_key:
        headers["Authorization"] = f"Bearer {cfg.api_key}"
    # 自定义请求头最后合并，因此可覆盖默认的 Accept / User-Agent / Authorization。
    for name, val in normalize_custom_headers(getattr(cfg, "custom_headers", None)).items():
        _set_header(headers, name, val)
    if not any(k.lower() == _SESSION_HEADER for k in headers):
        sid = normalize_session_id(session_id if session_id is not None else getattr(cfg, "session_id", ""))
        if sid:
            _set_header(headers, _SESSION_HEADER, sid)
    return headers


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
    image_model: str = ""
    session_id: str = ""
    custom_headers: dict[str, str] = field(default_factory=dict)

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
        custom = normalize_custom_headers(cfg.custom_headers)
        explicit = next((v for k, v in custom.items() if k.lower() == _SESSION_HEADER), "")
        self.session_id = explicit or normalize_session_id(cfg.session_id)
        if not self.session_id and is_opencode_go_base_url(cfg.base_url):
            # OpenCode Go 要求每个请求携带稳定的会话 ID；同一客户端实例的多次调用复用此值。
            self.session_id = new_session_id()
            cfg.session_id = self.session_id

    def request_headers(self) -> dict[str, str]:
        """返回本次请求将发送的 HTTP 头（不含请求体）。"""
        return _merged_headers(self.cfg, self.session_id)

    def _post(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not self.cfg.model:
            raise LLMError("未配置模型名称")
        url = self.cfg.endpoint()
        data = json.dumps(payload).encode("utf-8")
        headers = self.request_headers()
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


class OpenAICompatibleImageClient:
    """OpenAI 兼容 /images/generations 客户端；用于编辑器“文字生图”。"""

    def __init__(self, cfg: LLMConfig, timeout: int = 180):
        self.cfg = cfg
        self.timeout = timeout
        custom = normalize_custom_headers(cfg.custom_headers)
        explicit = next((v for k, v in custom.items() if k.lower() == _SESSION_HEADER), "")
        self.session_id = explicit or normalize_session_id(cfg.session_id)
        if not self.session_id and is_opencode_go_base_url(cfg.base_url):
            self.session_id = new_session_id()
            cfg.session_id = self.session_id

    def request_headers(self) -> dict[str, str]:
        return _merged_headers(self.cfg, self.session_id)

    def endpoint(self) -> str:
        base = (self.cfg.base_url or "").strip().rstrip("/")
        if not base:
            raise LLMError("未配置 API Base URL")
        if base.endswith("/images/generations"):
            return base
        if base.endswith("/chat/completions"):
            base = base[:-len("/chat/completions")]
        return base + "/images/generations"

    def _post(self, payload: dict[str, Any]) -> dict[str, Any]:
        data = json.dumps(payload).encode("utf-8")
        headers = self.request_headers()
        req = urllib.request.Request(self.endpoint(), data=data, headers=headers, method="POST")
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
            raise LLMError("图片接口返回不是合法 JSON：" + body[:300])

    def generate(self, prompt: str, size: str = "1024x1024") -> bytes:
        model = (self.cfg.image_model or self.cfg.model or "").strip()
        if not model:
            raise LLMError("未配置图片模型名称")
        payload: dict[str, Any] = {
            "model": model,
            "prompt": prompt,
            "n": 1,
            "size": size,
            "response_format": "b64_json",
        }
        try:
            resp = self._post(payload)
        except LLMError as e:
            # 部分兼容接口不接受 response_format，去掉后再试一次。
            if e.status in (400, 422):
                payload.pop("response_format", None)
                resp = self._post(payload)
            else:
                raise
        try:
            item = resp["data"][0]
        except Exception:
            raise LLMError("图片接口返回缺少 data[0]：" + json.dumps(resp, ensure_ascii=False)[:300])
        if item.get("b64_json"):
            try:
                return base64.b64decode(item["b64_json"])
            except Exception:
                raise LLMError("图片接口返回的 b64_json 无法解码")
        if item.get("url"):
            try:
                with urllib.request.urlopen(item["url"], timeout=self.timeout) as resp2:
                    return resp2.read()
            except Exception as e:
                raise LLMError(f"下载生成图片失败：{e}") from None
        raise LLMError("图片接口返回中没有 b64_json 或 url")
