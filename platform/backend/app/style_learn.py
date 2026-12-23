# -*- coding: utf-8 -*-
"""历史技术标书风格提取与风格画像生成。"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Optional

from docx import Document

from bidagent.llm import LLMConfig, OpenAICompatibleClient


SYSTEM_PROMPT = """你是投标文件风格分析专家。只分析写作风格，不评价具体项目事实。
不得罗列或泄露样本里的客户、人员、金额、业绩、证书编号等具体信息，也不得整段复制原文。
输出严格 JSON，不要 Markdown 代码块，不要 JSON 之外文字。"""


def _is_heading(p) -> bool:
    try:
        style = str(p.style.name or "").lower()
    except Exception:
        style = ""
    text = (p.text or "").strip()
    if not text:
        return False
    if style.startswith(("heading", "标题")):
        return True
    return bool(re.match(r"^\d+(?:\.\d+)*[.、]?\s*\S{2,40}$", text))


def extract_style_sample(path: str, title: Optional[str] = None) -> dict[str, Any]:
    doc = Document(path)
    paras = [p for p in doc.paragraphs if (p.text or "").strip()]
    cover = []
    headings = []
    bodies = []
    for p in paras:
        text = (p.text or "").strip()
        try:
            style = str(p.style.name or "")
        except Exception:
            style = ""
        if style.lower().startswith("toc") or style.startswith("目录"):
            continue
        if _is_heading(p):
            if not heading_like_toc(text):
                headings.append(text)
        else:
            if len(text) >= 15:
                bodies.append(text)
        if not headings and len(cover) < 5:
            if len(text) <= 100:
                cover.append(text)
    # 控制样本长度，保留开头和各段落的代表性样本
    sample_paras = bodies[:60]
    text_parts = []
    if title:
        text_parts.append("# 标题\n" + title)
    if headings:
        text_parts.append("# 章节标题\n" + "\n".join(headings[:40]))
    if sample_paras:
        text_parts.append("# 正文样例\n" + "\n\n".join(sample_paras))
    text = "\n\n".join(text_parts)
    if len(text) > 24000:
        text = text[:24000] + "\n…（已截断）"
    return {
        "title": title or (cover[0] if cover else Path(path).stem),
        "headings": headings[:40],
        "paragraphs": sample_paras,
        "text": text,
    }


def heading_like_toc(text: str) -> bool:
    # 常见目录行：标题后跟 Tab 或大量空格和页码
    return bool(re.search(r"(\t|\.{3,})\s*\d+\s*$", text))


def deterministic_profile(samples: list[dict[str, Any]]) -> dict[str, Any]:
    # 本地兜底只给通用结构，不把历史样本中的项目名/客户名带进后续提示词。
    # 真正的历史风格学习由大模型分析完成（learn_style_llm）。
    return {
        "tone": "参考历史技术标的结构化、说明性、稳健表达",
        "structure_preferences": ["技术偏差表", "专项投标文件", "业绩文件", "项目团队情况",
                                  "对项目的理解", "工作规划描述", "履约能力及质量保证措施",
                                  "服务承诺", "技术评分支撑材料"],
        "paragraph_patterns": ["先总述后展开", "按章节/条目分层说明", "使用说明性长句"],
        "common_expressions": [],
        "opening_patterns": [],
        "avoid": ["不要把样本里的具体项目事实直接套用到新项目", "不要编造样本或规范书之外的事实"],
        "style_rules": ["沿用历史技术标的章节组织方式", "使用正式、克制、可执行的表述",
                        "只迁移表达方式，不复制具体项目、客户、人员和数字"],
        "source": "deterministic",
    }


def _extract_json(text: str) -> Any:
    s = (text or "").strip()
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
    raise ValueError("模型返回不是合法 JSON")


def learn_style_llm(samples: list[dict[str, Any]], config: LLMConfig) -> dict[str, Any]:
    combined = "\n\n".join(s.get("text", "") for s in samples)[:40000]
    prompt = f"""请分析以下历史技术标书的写作风格，输出可迁移到新项目的风格指南。

【历史技术标书样本】
{combined}

【输出 JSON 结构】
{{
  "tone": "整体语气与风格，例如正式稳健、说明性、以采购人要求为纲",
  "structure_preferences": ["章节结构/材料组织偏好，可迁移的"],
  "paragraph_patterns": ["段落展开方式，例如先结论后分点、先总述后展开"],
  "common_expressions": ["高频但通用的表达方式，不要包含公司名/人名/项目名/金额"],
  "opening_patterns": ["章节或段落的常见开头方式"],
  "avoid": ["新项目中应避免的写法"],
  "style_rules": ["可直接加入写作提示词的 5～10 条规则"]
}}

要求：
1. 只描述写作风格，不列出具体客户、人员、金额、项目、证书编号等事实；
2. 不要复制原文整段；
3. 不要编造样本中不存在的风格；
4. 输出严格 JSON，不要 Markdown，不要 JSON 之外说明。"""
    client = OpenAICompatibleClient(config)
    msg = client.chat([{"role": "system", "content": SYSTEM_PROMPT},
                       {"role": "user", "content": prompt}])
    content = msg.get("content")
    if isinstance(content, list):
        content = "".join(str(x.get("text", "")) for x in content if isinstance(x, dict))
    data = _extract_json(str(content or ""))
    if not isinstance(data, dict):
        raise ValueError("风格画像返回格式不是对象")
    data["source"] = "llm"
    data["sample_count"] = len(samples)
    return data


def learn_style(samples: list[dict[str, Any]], config: Optional[LLMConfig] = None) -> dict[str, Any]:
    if not samples:
        raise ValueError("没有可用的历史技术标书样本")
    if config is not None and config.base_url and config.model:
        try:
            return learn_style_llm(samples, config)
        except Exception:
            return deterministic_profile(samples)
    return deterministic_profile(samples)
