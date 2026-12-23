# -*- coding: utf-8 -*-
"""大模型技术应答生成。

与旧的“按章节拼固定框架”不同：本模块把技术规范书、技术评分点、公司资产
交给大模型，生成 2.3～2.6 叙事段落、技术规范逐条应答、技术评分点应答，
并在本地校验模型引用的规范章节是否存在。
"""
from __future__ import annotations

import json
import re
from typing import Any, Callable, Optional

from .assetlib import store
from .llm import OpenAICompatibleClient


class LLMTechError(RuntimeError):
    pass


SYSTEM_PROMPT = """你是资深投标文件技术应答撰写专家。
你只能依据用户提供的技术规范书、采购文件评分标准和公司资产信息写作。
不得编造业绩、人员、证书、资质、财务、客户、奖项、日期、数量或承诺；
没有依据的内容必须写“需人工补充”，不得虚构。
输出必须是严格 JSON，不要 Markdown 代码块，不要 JSON 之外的说明。"""


def _asset_context(db_path: str) -> dict[str, Any]:
    entity = store.fetch_entity(db_path)
    licenses = store.fetch_licenses(db_path)
    projects = store.fetch_projects_with_evidence(db_path)
    personnel = store.fetch_personnel(db_path)
    certs = store.fetch_certs(db_path)
    cert_by: dict[str, list[dict[str, Any]]] = {}
    for c in certs:
        cert_by.setdefault(str(c.get("person_name", "")), []).append(c)
    exp_count = len(store.fetch_experiences(db_path))
    return {
        "企业": {
            "名称": entity.get("name", ""),
            "员工总数": entity.get("employee_total", ""),
            "技术人员数": entity.get("technical_count", ""),
            "高级工程师": entity.get("senior_engineer", ""),
            "工程师": entity.get("engineer", ""),
            "助理工程师": entity.get("assistant_engineer", ""),
            "技术员": entity.get("technician", ""),
            "单位概况": entity.get("profile", ""),
        },
        "资质证照": [
            {"名称": l.get("license_name", ""), "状态": l.get("status", "待核"),
             "有效期至": l.get("valid_to", "")}
            for l in licenses
        ],
        "类似业绩": [
            {"项目名称": p.get("name", ""), "客户": p.get("client", ""),
             "项目规模": p.get("amount", ""), "服务内容": p.get("scope", ""),
             "开始": p.get("start_date", ""), "结束": p.get("end_date", ""),
             "履约状态": p.get("progress", ""),
             "合同状态": p.get("contract_status", ""), "发票状态": p.get("invoice_status", ""),
             "验真状态": p.get("verify_status", "")}
            for p in projects[:10]
        ],
        "人员": [
            {"姓名": p.get("name", ""), "职务": p.get("role", ""), "职称": p.get("title", ""),
             "学历": p.get("education", ""), "工作年限": p.get("work_years", ""),
             "证书": [c.get("cert_name", "") for c in cert_by.get(str(p.get("name", "")), [])]}
            for p in personnel[:20]
        ],
        "人员经历条数": exp_count,
    }


def _spec_json(spec: dict[str, Any], sections: Optional[list[dict[str, Any]]] = None) -> str:
    secs = sections if sections is not None else spec.get("sections", [])
    return json.dumps([
        {"number": s.get("number", ""), "title": s.get("title", ""),
         "level": s.get("level", 1), "paragraphs": s.get("paragraphs", [])}
        for s in secs
    ], ensure_ascii=False)


def _project_line(req: dict[str, Any]) -> str:
    p = req.get("project", {})
    pkg = req.get("package", {})
    return (f"采购编号：{p.get('procurement_no','')}；项目名称：{pkg.get('project_name','')}；"
            f"分标/包：{pkg.get('lot_no','')}/{pkg.get('package_no','')}；"
            f"采购人：{p.get('purchaser','')}")


def _scoring_json(req: dict[str, Any]) -> str:
    items = req.get("scoring", {}).get("technical", [])
    return json.dumps([
        {"item": x.get("display") or x.get("item", ""), "criteria": x.get("criteria", ""),
         "evidence_hint": x.get("evidence_hint", ""), "max_points": x.get("max_points", "")}
        for x in items
    ], ensure_ascii=False)


def _content_text(msg: dict[str, Any]) -> str:
    content = msg.get("content")
    if isinstance(content, list):
        return "".join(str(x.get("text", "")) for x in content if isinstance(x, dict))
    return str(content or "")


def _extract_json(text: str) -> Any:
    s = (text or "").strip()
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*", "", s, flags=re.I)
        s = re.sub(r"\s*```$", "", s)
    try:
        return json.loads(s)
    except Exception:
        pass
    start = s.find("{")
    end = s.rfind("}")
    if start >= 0 and end > start:
        try:
            return json.loads(s[start:end + 1])
        except Exception:
            pass
    raise LLMTechError("模型返回不是合法 JSON，无法解析技术应答")


def _normalize_section_number(raw: Any) -> str:
    m = re.search(r"\d+(?:\.\d+)*", str(raw or ""))
    return m.group(0) if m else ""


def _normalize_citations(raw: Any) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        raw = re.split(r"[,，、;；\s]+", raw)
    if not isinstance(raw, (list, tuple)):
        raw = [raw]
    out = []
    for x in raw:
        n = _normalize_section_number(x)
        if n and n not in out:
            out.append(n)
    return out


def _validate(responses: list[dict[str, Any]], valid: set[str], key: str = "citations") -> dict[str, Any]:
    invalid: list[dict[str, Any]] = []
    uncited: list[str] = []
    for i, r in enumerate(responses):
        cites = _normalize_citations(r.get(key))
        r[key] = cites
        if not cites:
            uncited.append(str(r.get("item") or r.get("number") or i))
        bad = [c for c in cites if c not in valid]
        if bad:
            invalid.append({"item": r.get("item") or r.get("number") or i, "invalid": bad})
    return {"invalid_citations": invalid, "uncited": uncited}


def _clause_sections(spec: dict[str, Any]) -> list[dict[str, Any]]:
    """覆盖除“概述”外的所有有正文的二级及以下章节；不同规范章节编号不同也能适配。"""
    out = [s for s in spec.get("sections", [])
           if s.get("level", 1) >= 2 and s.get("paragraphs")
           and not str(s.get("number", "")).startswith("1.")]
    if out:
        return out
    # 极端情况：规范只有一级章节或没有1.x，则退化为所有有正文的章节
    return [s for s in spec.get("sections", []) if s.get("paragraphs")]


def _chunks(items: list[Any], size: int) -> list[list[Any]]:
    return [items[i:i + size] for i in range(0, len(items), size)]


class LLMTechGenerator:
    def __init__(self, client: OpenAICompatibleClient, req: dict[str, Any], asset_db: str,
                 progress: Optional[Callable[[str], None]] = None,
                 style_profile: Optional[dict[str, Any]] = None):
        self.client = client
        self.req = req
        self.asset_db = asset_db
        self.progress = progress or (lambda _m: None)
        self.style_profile = style_profile or {}
        self.spec = req.get("technical_spec") or None
        self.asset = _asset_context(asset_db)

    def _style_block(self) -> str:
        if not self.style_profile:
            return ""
        keep = ("tone", "structure_preferences", "paragraph_patterns", "common_expressions",
                "opening_patterns", "avoid", "style_rules")
        profile = {k: self.style_profile.get(k) for k in keep if self.style_profile.get(k)}
        if not profile:
            return ""
        return (
            "\n【历史技术标书风格档案（只学写作风格，不照抄具体事实）】\n"
            + json.dumps(profile, ensure_ascii=False)
            + "\n风格应用规则：借鉴其结构安排、段落节奏和表达方式；"
              "不得复用样本中的具体项目、客户、人员、金额、业绩、证书或承诺；"
              "风格与规范书/事实冲突时，以规范书和公司资产为准。\n"
        )

    def _chat_json(self, user_prompt: str) -> Any:
        msg = self.client.chat(
            [{"role": "system", "content": SYSTEM_PROMPT},
             {"role": "user", "content": user_prompt}],
        )
        return _extract_json(_content_text(msg))

    def generate_narrative(self) -> dict[str, list[str]]:
        self.progress("大模型生成技术标 2.3～2.6 段落…")
        prompt = f"""请根据以下材料，撰写技术投标文件的四个正文部分。

【项目】
{_project_line(self.req)}

【技术评分标准】
{_scoring_json(self.req)}

【技术规范书】
{_spec_json(self.spec)}

【公司资产（只能引用其中真实内容，不得补充未给出的事实）】
{json.dumps(self.asset, ensure_ascii=False)}
{self._style_block()}
【写作要求】
1. 输出严格 JSON，结构为：
   {{"2.3": ["段落1", "段落2"], "2.4": ["段落1"], "2.5": ["段落1"], "2.6": ["段落1"]}}
2. 2.3 对项目的理解：说明对项目目标、范围、工作内容、关键要求的理解，不要照抄整份规范书。
3. 2.4 工作规划描述：说明阶段划分、日/周/月例行任务、人员组织、进度与质量控制、风险与应急。
4. 2.5 履约能力及质量保证措施：结合公司资产中的真实资质、人员、业绩，并写出质量保证、人员保障、保密和资料移交措施。
5. 2.6 服务承诺：写出响应时限、成果交付、验收整改、人员稳定、进度、保密等可执行承诺。
6. 每个部分 3～6 段，每段 80～260 字；可写“（一）……”作为段内小标题，但不要使用 Markdown 标题或列表符号。
7. 引用规范书章节时写成“[技术规范书2.1]”这种形式；引用公司资产时写“根据公司资产库”。
8. 没有依据的事实写“需人工补充”，不得编造。
"""
        data = self._chat_json(prompt)
        if not isinstance(data, dict):
            raise LLMTechError("2.3～2.6 段落返回格式不是对象")
        out: dict[str, list[str]] = {}
        for key in ("2.3", "2.4", "2.5", "2.6"):
            val = data.get(key)
            if isinstance(val, str):
                val = [val]
            if not isinstance(val, list):
                val = []
            out[key] = [str(x).strip() for x in val if str(x).strip()]
        return out

    def generate_clause_responses(self) -> list[dict[str, Any]]:
        clauses = _clause_sections(self.spec)
        if not clauses:
            return []
        by_num: dict[str, dict[str, Any]] = {}
        for group in _chunks(clauses, 12):
            self.progress(f"大模型生成技术规范逐条应答（共 {len(by_num)+1} 条已返回，本批 {len(group)} 条）…")
            prompt = f"""请逐条响应以下技术规范章节，输出技术应答。

【项目】
{_project_line(self.req)}

【技术规范章节】
{_spec_json(self.spec, group)}

【公司资产（只能引用真实内容）】
{json.dumps(self.asset, ensure_ascii=False)}
{self._style_block()}
【要求】
1. 输出严格 JSON：{{"responses":[{{"number":"2.1","title":"...","requirement":"...","response":"...","citations":["2.1"]}}]}}
2. 每个输入章节必须恰好对应一条，number 必须与输入一致。
3. requirement 用 1～3 句概括该章节要求；response 用 2～6 句写我方如何响应（组织、措施、交付、时限、质量、人员），要具体可执行。
4. citations 只能填写规范书中存在且实际支撑该应答的章节号。
5. 引用公司资产只能使用上面给出的企业、资质、业绩、人员信息；缺失写“需人工补充”。
6. 不得编造数字、人员、证书、业绩、客户、日期或奖项。不要 Markdown，不要 JSON 之外文字。
"""
            data = self._chat_json(prompt)
            rows = data.get("responses") if isinstance(data, dict) else data
            if not isinstance(rows, list):
                rows = []
            for r in rows:
                if not isinstance(r, dict):
                    continue
                num = _normalize_section_number(r.get("number"))
                if not num:
                    continue
                target = next((c for c in group if str(c.get("number", "")) == num), None)
                if target is None or num in by_num:
                    continue
                by_num[num] = {
                    "number": num,
                    "title": str(r.get("title") or target.get("title", "")),
                    "requirement": str(r.get("requirement", "")).strip(),
                    "response": str(r.get("response", "")).strip(),
                    "citations": _normalize_citations(r.get("citations")),
                }
        return [by_num[str(c.get("number", ""))] for c in clauses
                if str(c.get("number", "")) in by_num]

    def generate_scoring_responses(self) -> list[dict[str, Any]]:
        items = self.req.get("scoring", {}).get("technical", [])
        if not items:
            return []
        by_item: dict[str, dict[str, Any]] = {}
        item_dicts = [{"item": x.get("display") or x.get("item", ""),
                       "criteria": x.get("criteria", ""), "evidence_hint": x.get("evidence_hint", "")}
                      for x in items]
        for group in _chunks(item_dicts, 12):
            self.progress(f"大模型生成技术评分点应答（共 {len(by_item)+1} 条已返回，本批 {len(group)} 条）…")
            prompt = f"""请针对技术评分点撰写应答，输出技术应答。

【项目】
{_project_line(self.req)}

【技术评分点】
{json.dumps(group, ensure_ascii=False)}

【技术规范书】
{_spec_json(self.spec)}

【公司资产（只能引用真实内容）】
{json.dumps(self.asset, ensure_ascii=False)}
{self._style_block()}
【要求】
1. 输出严格 JSON：{{"responses":[{{"item":"评分点原文","response":"...","citations":["2.1"]}}]}}
2. 每个评分点恰好对应一条，item 与输入保持一致。
3. response 用 3～6 句说明我方如何满足该评分点，引用具体规范章节与真实资产；缺少证据时写“需人工补充”，不得编造。
4. citations 只能填写规范书中存在且实际支撑该应答的章节号。
5. 不要 Markdown，不要 JSON 之外文字。
"""
            data = self._chat_json(prompt)
            rows = data.get("responses") if isinstance(data, dict) else data
            if not isinstance(rows, list):
                rows = []
            for r in rows:
                if not isinstance(r, dict):
                    continue
                item = str(r.get("item", "")).strip()
                target = next((t for t in group
                               if item == str(t.get("item", ""))
                               or (item and item in str(t.get("item", "")))
                               or (str(t.get("item", "")) and str(t.get("item", "")) in item)), None)
                if target is None:
                    continue
                key = str(target.get("item", ""))
                if key in by_item:
                    continue
                by_item[key] = {
                    "item": key,
                    "response": str(r.get("response", "")).strip(),
                    "citations": _normalize_citations(r.get("citations")),
                }
        return [by_item[str(x.get("item", ""))] for x in item_dicts
                if str(x.get("item", "")) in by_item]

    def run(self) -> dict[str, Any]:
        if not self.spec:
            raise LLMTechError("需要先接入技术规范书，才能生成技术应答")
        narrative = self.generate_narrative()
        clause_responses = self.generate_clause_responses()
        scoring_responses = self.generate_scoring_responses()
        valid_sections = {str(s.get("number", "")) for s in self.spec.get("sections", [])}
        clause_validation = _validate(clause_responses, valid_sections)
        scoring_validation = _validate(scoring_responses, valid_sections)
        target_clauses = {str(s.get("number", "")) for s in _clause_sections(self.spec)}
        got_clauses = {str(r.get("number", "")) for r in clause_responses}
        clause_validation["missing_sections"] = sorted(target_clauses - got_clauses)
        # 叙事段落里的 [技术规范书x.y] 也做存在性校验
        narrative_refs = []
        narrative_invalid = []
        for sec, paras in narrative.items():
            for para in paras:
                for n in re.findall(r"技术规范书\s*(\d+(?:\.\d+)*)", para):
                    narrative_refs.append(n)
                    if n not in valid_sections:
                        narrative_invalid.append({"section": sec, "invalid": n})
        return {
            "narrative": narrative,
            "clause_responses": clause_responses,
            "scoring_responses": scoring_responses,
            "validation": {
                "spec_sections": len(valid_sections),
                "narrative_invalid_citations": narrative_invalid,
                "clause": clause_validation,
                "scoring": scoring_validation,
                "llm_generated": True,
                "review_required": True,
            },
        }


def generate_llm_tech(req: dict[str, Any], asset_db: str, config,
                      progress: Optional[Callable[[str], None]] = None,
                      style_profile: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    from .llm import LLMConfig, OpenAICompatibleClient

    if not isinstance(config, LLMConfig):
        raise TypeError("config 必须是 LLMConfig")
    client = OpenAICompatibleClient(config)
    return LLMTechGenerator(client, req, asset_db, progress=progress,
                            style_profile=style_profile).run()
