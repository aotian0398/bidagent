# -*- coding: utf-8 -*-
"""桌面标书编辑器的 AI 文本/表格/生图辅助。"""
from __future__ import annotations

import json
import re
from typing import Any, Optional

from .llm import LLMConfig, LLMError, OpenAICompatibleClient, OpenAICompatibleImageClient

SYSTEM_EDIT = (
    "你是投标文件编辑助手。只处理用户选中的片段，输出修改后的片段本身，不要解释，不要 Markdown 代码块。"
    "必须保留原文中的事实、数字、单位、项目名称、引用和承诺边界；不要编造业绩、人员、证书、财务或业主评价。"
    "文风要正式、准确、可执行。"
)

MODE_LABELS = {
    "expand": "扩写",
    "shorten": "缩写",
    "rewrite": "改写",
    "optimize": "优化",
}


def build_text_messages(mode: str, text: str, requirement: str = "") -> list[dict[str, Any]]:
    req = (requirement or "").strip()
    instructions = {
        "expand": "在保持事实不变的前提下扩写，补充合理的说明、步骤或保障细节，长度约为原文的 1.5～2 倍。",
        "shorten": "在保留核心事实、数字和规范引用的前提下缩写，长度约为原文的 55%～70%。",
        "rewrite": "保持原意，改写为更正式、清晰、适合投标文件的表达。",
        "optimize": "优化逻辑、语气、条理和规范性，使表达更专业、更可执行，不改变事实。",
    }
    instruction = instructions.get(mode, "优化以下文字。")
    user = f"【原文】\n{text}\n\n【操作】{instruction}"
    if req:
        user += f"\n\n【额外要求】\n{req}"
    return [
        {"role": "system", "content": SYSTEM_EDIT},
        {"role": "user", "content": user},
    ]


def _content_text(msg: dict[str, Any]) -> str:
    content = msg.get("content")
    if isinstance(content, list):
        return "".join(str(x.get("text", "")) for x in content if isinstance(x, dict))
    return str(content or "")


def transform_text(client: OpenAICompatibleClient, mode: str, text: str,
                   requirement: str = "") -> str:
    if mode not in MODE_LABELS:
        raise ValueError(f"不支持的操作：{mode}")
    msg = client.chat(build_text_messages(mode, text, requirement), max_tokens=4096)
    out = _content_text(msg).strip()
    if out.startswith("```"):
        out = re.sub(r"^```(?:\w+)?\s*", "", out)
        out = re.sub(r"\s*```$", "", out).strip()
    if not out:
        raise LLMError("模型没有返回修改结果")
    return out


def _table_parse_json(s: str):
    s = (s or "").strip()
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*", "", s, flags=re.I)
        s = re.sub(r"\s*```$", "", s)
    try:
        return json.loads(s)
    except Exception:
        pass
    start, end = s.find("{"), s.rfind("}")
    if start >= 0 and end > start:
        try:
            return json.loads(s[start:end + 1])
        except Exception:
            pass
    return None


def _parse_markdown_table(text: str) -> Optional[tuple[list[str], list[list[str]]]]:
    lines = [ln.strip() for ln in str(text or "").splitlines() if "|" in ln]
    if len(lines) < 2:
        return None
    rows: list[list[str]] = []
    for ln in lines:
        ln = ln.strip().strip("|")
        cells = [c.strip() for c in ln.split("|")]
        if all(re.fullmatch(r":?-{2,}:?", c or "") for c in cells):
            continue
        rows.append(cells)
    if not rows:
        return None
    headers = rows[0]
    data = rows[1:] if len(rows) > 1 else [[""] * len(headers)]
    return headers, data


def _normalize_table(headers: list[Any], rows: list[Any]) -> tuple[list[str], list[list[str]]]:
    hs = [str(x).strip() for x in headers]
    data: list[list[str]] = []
    for r in rows or []:
        if isinstance(r, dict):
            data.append([str(r.get(h, "")) for h in hs])
        elif isinstance(r, (list, tuple)):
            data.append([str(x).strip() for x in r])
        else:
            data.append([str(r).strip()])
    if not hs:
        hs = [f"列{i + 1}" for i in range(max((len(r) for r in data), default=0) or 1)]
    ncols = max(len(hs), max((len(r) for r in data), default=0))
    hs += [f"列{i + 1}" for i in range(len(hs), ncols)]
    for r in data:
        r += [""] * (ncols - len(r))
    if not data:
        data = [[""] * len(hs)]
    return hs[:30], data[:100]


def parse_table_response(text: str) -> tuple[list[str], list[list[str]]]:
    data = _table_parse_json(text)
    if isinstance(data, dict):
        headers = data.get("headers") or data.get("columns") or []
        rows = data.get("rows") or data.get("data") or []
        if isinstance(headers, list) and isinstance(rows, list):
            return _normalize_table(headers, rows)
    md = _parse_markdown_table(text)
    if md:
        return _normalize_table(md[0], md[1])
    # 最后兜底：按行、Tab 或 | 切分
    lines = [ln.strip() for ln in str(text or "").splitlines() if ln.strip()]
    if lines:
        rows = []
        for ln in lines[:100]:
            if "\t" in ln:
                rows.append([c.strip() for c in ln.split("\t")])
            elif "|" in ln:
                rows.append([c.strip() for c in ln.strip("|").split("|")])
            else:
                rows.append([ln])
        headers = rows[0] if rows else ["内容"]
        data_rows = rows[1:] if len(rows) > 1 else rows
        return _normalize_table(headers, data_rows)
    raise ValueError("模型没有返回可用表格")


def text_to_table(client: OpenAICompatibleClient, text: str,
                  requirement: str = "") -> tuple[list[str], list[list[str]]]:
    req = (requirement or "").strip()
    user = (
        "请把下面的投标文件片段整理成一张适合放入 Word 的表格。"
        "只输出严格 JSON：{\"headers\":[\"列名\"],\"rows\":[[\"内容\"]]}。"
        "表格列数尽量少，事实必须来自原文，不得编造；每行单元格文字简洁。\n\n"
        f"【原文】\n{text}"
    )
    if req:
        user += f"\n\n【额外要求】\n{req}"
    msg = client.chat([
        {"role": "system", "content": "你是投标文件表格整理助手。只输出严格 JSON，不要 Markdown，不要解释。"},
        {"role": "user", "content": user},
    ], max_tokens=4096)
    return parse_table_response(_content_text(msg))


def build_image_prompt(text: str, requirement: str = "") -> str:
    req = (requirement or "").strip()
    base = (text or "").strip()
    if req and base:
        return f"投标文件配图，要求：{req}\n参考内容：{base}"
    return ("投标文件配图，要求：" + req) if req else (base or "投标文件示意图")


def generate_image_bytes(cfg: dict[str, Any] | LLMConfig, prompt: str) -> bytes:
    if isinstance(cfg, LLMConfig):
        c = cfg
    else:
        from .llm import normalize_custom_headers, normalize_session_id
        c = LLMConfig(
            base_url=str(cfg.get("base_url", "")).strip(),
            api_key=str(cfg.get("api_key", "")),
            model=str(cfg.get("model", "")).strip(),
            image_model=str(cfg.get("image_model", "")).strip(),
            temperature=0.2, max_tokens=1000, use_tools=False,
            session_id=normalize_session_id(cfg.get("session_id") or ""),
            custom_headers=normalize_custom_headers(cfg.get("custom_headers") or {}),
        )
    if not c.base_url or not (c.image_model or c.model):
        raise LLMError("未配置图片模型或 API Base URL")
    client = OpenAICompatibleImageClient(c)
    return client.generate(prompt)
