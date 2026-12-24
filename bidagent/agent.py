# -*- coding: utf-8 -*-
"""对话式标书助手：LLM 工具调用 + 本地指令兜底。

工具是确定性操作（解析/检查/填充/审计）；LLM 负责理解意图、串联工具、解释结果。
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, replace
from typing import Any, Callable, Optional

from . import service
from .llm import LLMConfig, LLMError, OpenAICompatibleClient, normalize_custom_headers


@dataclass
class ProjectContext:
    procurement: str = ""
    announcement: str = ""
    package: str = ""
    biz: str = ""
    tech: str = ""
    tech_spec: str = ""
    asset_db: str = ""
    asset_root: str = ""
    out_root: str = ""

    @property
    def out_dir(self) -> str:
        if self.out_root:
            return os.path.abspath(self.out_root)
        if self.procurement and self.package:
            safe = re.sub(r"[^0-9A-Za-z_.-]+", "-", self.package.replace("/", "-")).strip("-")
            return os.path.abspath(os.path.join(os.path.dirname(self.procurement), "bid-agent-out", safe))
        from .appconfig import app_home
        return str(app_home() / "out")

    @property
    def requirements_path(self) -> str:
        return os.path.join(self.out_dir, "requirements.json")

    @property
    def business_dir(self) -> str:
        return os.path.join(self.out_dir, "business")

    @property
    def technical_dir(self) -> str:
        return os.path.join(self.out_dir, "technical")


def _file_status(path: str) -> str:
    return path if path and os.path.exists(path) else ""


def context_summary(ctx: ProjectContext) -> dict[str, Any]:
    req_exists = os.path.exists(ctx.requirements_path)
    gaps = []
    project = ""
    if req_exists:
        try:
            with open(ctx.requirements_path, "r", encoding="utf-8") as f:
                req = json.load(f)
            project = (req.get("package") or {}).get("project_name", "")
            gaps = [g.get("item", "") for g in req.get("input_gaps", [])]
        except Exception:
            pass
    return {
        "采购文件": _file_status(ctx.procurement),
        "采购公告": _file_status(ctx.announcement),
        "分标/包": ctx.package,
        "项目名称": project,
        "商务投标文件": _file_status(ctx.biz),
        "技术投标文件": _file_status(ctx.tech),
        "技术规范书": _file_status(ctx.tech_spec),
        "资产库": _file_status(ctx.asset_db),
        "资产目录": _file_status(ctx.asset_root),
        "输出目录": ctx.out_dir,
        "是否已解析": req_exists,
        "输入缺口": gaps,
    }


TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_status",
            "description": "查看当前项目配置、文件是否存在、是否已解析、输出目录和输入缺口。",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "parse_procurement",
            "description": "解析采购公告/采购文件，生成响应清单 requirements.json 和 requirements.md。",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_bid",
            "description": "检查商务/技术投标文件，生成风险清单和 Word/Markdown 检查报告。未解析时会自动先解析。",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fill_business",
            "description": "根据响应清单和资产库生成商务文件初稿（docx + 填充报告）。未解析时会自动先解析。",
            "parameters": {
                "type": "object",
                "properties": {
                    "date": {"type": "string", "description": "落款日期，如 2026年12月05日；留空用今天"}
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fill_technical",
            "description": "根据响应清单和资产库生成技术文件初稿（含技术偏差表、业绩、项目团队/简历、技术评分支撑材料框架）。未解析时会自动先解析。",
            "parameters": {
                "type": "object",
                "properties": {
                    "date": {"type": "string", "description": "落款日期，如 2026年12月05日；留空用今天"}
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "asset_audit",
            "description": "检查资产库：业绩三件套是否齐全、人员证书、证照有效期。",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
]


SYSTEM_PROMPT = """你是“标书助手”，为投标团队制作、检查标书。你可以调用工具完成实际操作。

当前项目配置：
{context}

工作规则：
1. 用户要制作商务文件：如果尚未解析，先调用 parse_procurement；然后调用 fill_business。不要跳过工具直接编造结果。
   用户要制作技术文件：调用 fill_technical。若已在项目页选择技术规范书，工具会用它自动生成“对项目的理解/工作规划/质量保证/服务承诺”；若未选择，要提醒用户补充规范书，仍为待补充框架。
2. 用户要检查标书：调用 check_bid；缺商务/技术文件时请用户先在项目页选择。
3. 用户问资产库/业绩证据：调用 asset_audit。
4. 工具返回【待补充】/【待确认】/告警时，必须如实告知用户，不能把初稿说成成品。
5. 不得编造业绩、证书、人员、财务、信用、价格、业主评价；工具返回缺少就说明缺少。
6. 价格文件、自动签章、自动上传不在当前能力范围内；用户问到时明确说明。
7. 用户没有选择分标/包时，提醒用户在“项目”页选择；不要猜包号。
8. 回答简洁、条理清楚，中文。生成文件后给出文件路径。
"""


class BidAgent:
    def __init__(self, llm: Optional[LLMConfig], ctx: ProjectContext,
                 history: Optional[list[dict[str, Any]]] = None,
                 progress: Optional[Callable[[str], None]] = None,
                 session_id: Optional[str] = None,
                 custom_headers: Optional[dict[str, str]] = None):
        if llm is not None and (session_id is not None or custom_headers is not None):
            merged = dict(llm.custom_headers or {})
            merged.update(custom_headers or {})
            llm = replace(
                llm,
                session_id=session_id if session_id is not None else llm.session_id,
                custom_headers=normalize_custom_headers(merged),
            )
        self.llm = llm
        self.ctx = ctx
        self.history = history if history is not None else []
        self.progress = progress or (lambda _msg: None)
        self.client = OpenAICompatibleClient(llm) if (llm and llm.base_url and llm.model) else None
        # 同一 Agent 对话内复用同一 session ID；留空且使用 OpenCode Go 时由客户端自动生成。
        self.session_id = self.client.session_id if self.client else ""
        self.custom_headers = normalize_custom_headers(self.llm.custom_headers) if self.client and self.llm else {}

    # ---- 工具执行 ----
    def _run_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        try:
            if name == "get_status":
                return {"ok": True, **context_summary(self.ctx)}
            if name == "parse_procurement":
                return self._parse()
            if name == "check_bid":
                return self._check()
            if name == "fill_business":
                return self._fill(args.get("date") or None)
            if name == "fill_technical":
                return self._fill_technical(args.get("date") or None)
            if name == "asset_audit":
                return self._audit()
            return {"ok": False, "error": f"未知工具：{name}"}
        except Exception as e:
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}

    def _ensure_requirements(self) -> tuple[Optional[dict[str, Any]], Optional[str]]:
        if os.path.exists(self.ctx.requirements_path):
            # 用户补选了技术规范书，但旧 requirements 里还没有：重解析一次。
            if self.ctx.tech_spec and os.path.exists(self.ctx.tech_spec):
                try:
                    with open(self.ctx.requirements_path, "r", encoding="utf-8") as f:
                        if not (json.load(f).get("technical_spec") or {}).get("sections"):
                            self.progress("检测到新技术规范书，重新解析采购文件…")
                            res = self._parse()
                            if not res.get("ok"):
                                return None, res.get("error", "解析失败")
                            return res, None
                except Exception:
                    pass
            return None, None
        if not self.ctx.procurement:
            return None, "尚未选择采购文件"
        if not self.ctx.package:
            return None, "尚未选择分标/包"
        self.progress("尚未解析采购文件，先解析…")
        res = self._parse()
        if not res.get("ok"):
            return None, res.get("error", "解析失败")
        return res, None

    def _parse(self) -> dict[str, Any]:
        if not self.ctx.procurement:
            return {"ok": False, "error": "请先在项目页选择采购文件"}
        if not self.ctx.package:
            return {"ok": False, "error": "请先在项目页选择分标/包，格式：分标编号/包号"}
        self.progress("正在解析采购公告/采购文件…")
        r = service.parse_project(self.ctx.procurement, self.ctx.package,
                                  announcement=self.ctx.announcement or None,
                                  out_dir=self.ctx.out_dir,
                                  tech_spec=self.ctx.tech_spec or None)
        req = r["requirements"]
        pkg = req.get("package", {})
        return {
            "ok": True,
            "要求文件": r["requirements_json"],
            "可读清单": r["requirements_md"],
            "项目": (req.get("project") or {}).get("name", ""),
            "分标": pkg.get("lot_name", ""),
            "包": pkg.get("package_no", ""),
            "项目名称": pkg.get("project_name", ""),
            "评分权重": pkg.get("weights") or {},
            "否决条款数": (req.get("stats") or {}).get("veto_count", 0),
            "技术规范书": ({"title": (req.get("technical_spec") or {}).get("title", ""),
                              "sections": len((req.get("technical_spec") or {}).get("sections", []))}
                            if req.get("technical_spec") else None),
            "输入缺口": [{"材料": g.get("item"), "影响": g.get("impact")} for g in req.get("input_gaps", [])],
        }

    def _read_input_gaps(self) -> list[dict[str, str]]:
        if not os.path.exists(self.ctx.requirements_path):
            return []
        try:
            with open(self.ctx.requirements_path, "r", encoding="utf-8") as f:
                req = json.load(f)
            return [{"材料": g.get("item"), "影响": g.get("impact")} for g in req.get("input_gaps", [])]
        except Exception:
            return []

    def _check(self) -> dict[str, Any]:
        res, err = self._ensure_requirements()
        if err:
            return {"ok": False, "error": err}
        if not self.ctx.biz and not self.ctx.tech:
            return {"ok": False, "error": "请先在项目页选择商务或技术投标文件"}
        assets = self.ctx.asset_db if self.ctx.asset_db and os.path.exists(self.ctx.asset_db) else None
        self.progress("正在检查投标文件…")
        r = service.check_project(self.ctx.requirements_path, self.ctx.biz or None, self.ctx.tech or None,
                                  self.ctx.out_dir, assets_db=assets)
        check = r["check"]
        findings = [{
            "id": x.get("id"), "severity": x.get("severity"), "doc": x.get("doc"),
            "title": x.get("title"), "requirement_ref": x.get("requirement_ref", ""),
            "detail": str(x.get("detail", ""))[:500],
            "action": str(x.get("action", ""))[:240],
        } for x in check.get("findings", [])]
        return {
            "ok": True,
            "摘要": r["summary"],
            "发现": findings,
            "报告Word": r["report_docx"],
            "报告Markdown": r["report_md"],
            "结构化": r["findings_json"],
            "使用资产库": bool(assets),
            "输入缺口": self._read_input_gaps(),
        }

    def _fill(self, date: Optional[str]) -> dict[str, Any]:
        res, err = self._ensure_requirements()
        if err:
            return {"ok": False, "error": err}
        if not self.ctx.asset_db or not os.path.exists(self.ctx.asset_db):
            return {"ok": False, "error": "请先在项目页选择资产库（assets.db）"}
        self.progress("正在生成商务文件初稿…")
        r = service.fill_business_project(self.ctx.requirements_path, self.ctx.asset_db,
                                          self.ctx.business_dir, date_str=date,
                                          asset_root=self.ctx.asset_root or None,
                                          vision_config=self.llm)
        return {
            "ok": True,
            "输出Word": r["output_docx"],
            "填充报告": r["report_md"],
            "已填充": r["filled"],
            "图片识别": r.get("image_analysis") or {},
            "自动插入图片": r.get("inserted_images", []),
            "待补充": r["placeholders"],
            "待确认": r["confirmations"],
            "数据告警": r["warnings"],
            "输入缺口": self._read_input_gaps(),
        }

    def _fill_technical(self, date: Optional[str]) -> dict[str, Any]:
        res, err = self._ensure_requirements()
        if err:
            return {"ok": False, "error": err}
        if not self.ctx.asset_db or not os.path.exists(self.ctx.asset_db):
            return {"ok": False, "error": "请先在项目页选择资产库（assets.db）"}
        self.progress("正在生成技术文件初稿…")
        r = service.fill_technical_project(self.ctx.requirements_path, self.ctx.asset_db,
                                           self.ctx.technical_dir, date_str=date,
                                           asset_root=self.ctx.asset_root or None,
                                           vision_config=self.llm)
        return {
            "ok": True,
            "输出Word": r["output_docx"],
            "填充报告": r["report_md"],
            "已填充": r["filled"],
            "technical_spec": r.get("technical_spec") or {},
            "图片识别": r.get("image_analysis") or {},
            "自动插入图片": r.get("inserted_images", []),
            "待补充": r["placeholders"],
            "待确认": r["confirmations"],
            "数据告警": r["warnings"],
            "输入缺口": self._read_input_gaps(),
        }

    def _audit(self) -> dict[str, Any]:
        if not self.ctx.asset_db or not os.path.exists(self.ctx.asset_db):
            return {"ok": False, "error": "请先在项目页选择资产库（assets.db）"}
        self.progress("正在审计资产库…")
        r = service.asset_audit(self.ctx.asset_db)
        pe = r.get("project_evidence", {})
        p = r.get("personnel", {})
        return {
            "ok": True,
            "记录数": r.get("counts", {}),
            "业绩证据": {"总数": pe.get("total"), "齐全": pe.get("complete"),
                        "待补项目": [{"项目编号": x.get("project_id"), "项目名称": x.get("name"),
                                      "缺项": x.get("missing")} for x in (pe.get("missing") or [])[:10]]},
            "人员": p,
            "证照": r.get("licenses", {}),
            "证书": r.get("certs", {}),
        }

    # ---- 对话 ----
    def chat(self, user_text: str) -> str:
        self.progress("")  # 清空状态
        if self.client is not None:
            try:
                return self._chat_llm(user_text)
            except Exception as e:
                self.progress(f"模型调用失败，切换本地指令：{e}")
                # 不打断用户：本地能做的先做
                local = self._local_intent(user_text)
                self.history.append({"role": "assistant", "content": local})
                return local + f"\n\n（模型调用失败：{e}）"
        return self._local_intent(user_text)

    def _messages_with_context(self) -> list[dict[str, Any]]:
        sys_msg = {"role": "system", "content": SYSTEM_PROMPT.format(
            context=json.dumps(context_summary(self.ctx), ensure_ascii=False, indent=2)
        )}
        return [sys_msg] + self.history

    def _chat_llm(self, user_text: str) -> str:
        self.history.append({"role": "user", "content": user_text})
        messages = self._messages_with_context()
        for _ in range(6):
            msg = self.client.chat(messages=messages, tools=TOOLS, tool_choice="auto")  # type: ignore[union-attr]
            content = msg.get("content")
            if isinstance(content, list):
                content = "".join(str(x.get("text", "")) for x in content if isinstance(x, dict))
            tool_calls = msg.get("tool_calls") or []
            if not tool_calls:
                final = str(content or "").strip()
                self.history.append({"role": "assistant", "content": final})
                self._trim_history()
                return final or "模型没有返回内容。"
            assistant = {"role": "assistant", "content": content, "tool_calls": tool_calls}
            messages.append(assistant)
            self.history.append(assistant)
            for i, tc in enumerate(tool_calls):
                fn = (tc.get("function") or {})
                name = fn.get("name", "")
                raw_args = fn.get("arguments", "{}")
                try:
                    args = json.loads(raw_args) if isinstance(raw_args, str) else (raw_args or {})
                except Exception:
                    args = {}
                if not isinstance(args, dict):
                    args = {}
                self.progress(f"执行工具：{name}…")
                result = self._run_tool(name, args)
                tool_msg = {
                    "role": "tool",
                    "tool_call_id": tc.get("id") or f"call_{i}",
                    "content": json.dumps(result, ensure_ascii=False),
                }
                messages.append(tool_msg)
                self.history.append(tool_msg)
        return "工具调用轮次过多，已停止。请查看输出目录或补充更明确的指令。"

    def _trim_history(self, max_messages: int = 40) -> None:
        if len(self.history) > max_messages:
            # 保留最近对话；system 在每次请求时单独注入，不存于 history
            self.history = self.history[-max_messages:]

    def _local_intent(self, text: str) -> str:
        t = re.sub(r"\s+", "", text or "")
        if not t:
            return "请告诉我你要做什么，例如：解析采购文件、生成商务文件、检查标书、查看资产库缺口。"
        if any(k in t for k in ("帮助", "怎么用", "能做什么", "功能")):
            return ("我可以：\n1. 解析采购公告/采购文件，生成响应清单；\n2. 检查商务/技术投标文件，输出风险报告；\n"
                    "3. 生成商务文件初稿（含待补/待确认清单）；\n4. 生成技术文件初稿（业绩、团队/简历、评分支撑框架）；\n"
                    "5. 审计资产库业绩证据和人员证书。\n"
                    "也可以说“帮我做商务文件”“帮我做技术文件”“检查标书”等。当前不自动生成价格文件和上传。")
        if ("技术方案" in t or "技术标" in t or "技术文件" in t) and any(k in t for k in ("生成", "写", "做", "起草", "初稿", "制作")):
            r = self._run_tool("fill_technical", {})
            return self._fmt_fill(r, "技术文件")
        if any(k in t for k in ("价格文件", "报价文件")) and any(k in t for k in ("生成", "做", "填")):
            return "价格文件暂不自动生成；请单独按采购文件的报价方式（折扣率/总价/单价）编制，并与商务文件口径一致。"
        if "状态" in t or "进度" in t or "文件在哪" in t or t in ("在哪",):
            s = context_summary(self.ctx)
            return "当前状态：\n" + "\n".join(f"- {k}：{v if v else '未选择'}" for k, v in s.items() if k != "输入缺口")
        if ("资产" in t or "业绩证据" in t or "证照" in t) and any(k in t for k in ("审计", "缺口", "检查", "齐不齐", "待核")):
            r = self._run_tool("asset_audit", {})
            return self._fmt_audit(r)
        if "解析" in t or ("采购" in t and ("读" in t or "看" in t)):
            r = self._run_tool("parse_procurement", {})
            return self._fmt_parse(r)
        if any(k in t for k in ("做标书", "制作标书", "投标文件")) or (
            "商务" in t and any(k in t for k in ("生成", "做", "填", "初稿", "制作", "写"))
        ):
            r = self._run_tool("fill_business", {})
            return self._fmt_fill(r)
        if any(k in t for k in ("检查", "审核", "风险", "问题")):
            r = self._run_tool("check_bid", {})
            return self._fmt_check(r)
        return ("我没识别到具体操作。可以试试：\n- 解析采购文件\n- 生成商务文件\n- 检查标书\n"
                "- 查看资产库缺口\n- 查看状态")

    # ---- 本地格式 ----
    @staticmethod
    def _fmt_parse(r: dict[str, Any]) -> str:
        if not r.get("ok"):
            return "解析失败：" + str(r.get("error"))
        lines = [f"解析完成：{r.get('项目','')}", f"- 分标/包：{r.get('分标','')} / 包 {r.get('包','')}",
                 f"- 项目：{r.get('项目名称','')}", f"- 否决条款：{r.get('否决条款数',0)} 条",
                 f"- 响应清单：{r.get('可读清单','')}", f"- 结构化：{r.get('要求文件','')}"]
        gaps = r.get("输入缺口") or []
        if gaps:
            lines.append("- 输入缺口（影响核验范围）：")
            for g in gaps:
                lines.append(f"  · {g.get('材料')}：{g.get('影响')}")
        return "\n".join(lines)

    @staticmethod
    def _fmt_check(r: dict[str, Any]) -> str:
        if not r.get("ok"):
            return "检查失败：" + str(r.get("error"))
        s = r.get("摘要", {})
        lines = [f"检查完成：自动发现 {s.get('total_findings',0)} 项（高 {s.get('high',0)} / 中 {s.get('medium',0)} / 低 {s.get('low',0)}），"
                 f"人工核验 {s.get('manual_checks',0)} 项。"]
        highs = [x for x in r.get("发现", []) if x.get("severity") == "高"]
        if highs:
            lines.append("高风险：")
            for x in highs[:10]:
                lines.append(f"- {x.get('id')} {x.get('title')}")
        lines.append(f"报告 Word：{r.get('报告Word','')}")
        lines.append(f"报告 Markdown：{r.get('报告Markdown','')}")
        gaps = r.get("输入缺口") or []
        if gaps:
            lines.append("输入缺口（结论不覆盖）：")
            for g in gaps:
                lines.append(f"- {g.get('材料')}：{g.get('影响')}")
        return "\n".join(lines)

    @staticmethod
    def _fmt_fill(r: dict[str, Any], doc_label: str = "商务文件") -> str:
        if not r.get("ok"):
            return "生成失败：" + str(r.get("error"))
        f = r.get("已填充", {})
        lines = [f"{doc_label}初稿已生成。"]
        if doc_label == "技术文件":
            lines.append(f"- 已填：业绩 {f.get('projects',0)} / 人员 {f.get('personnel',0)} / "
                         f"人员经历 {f.get('experiences',0)} / 证书记录 {f.get('certs',0)} / 证照 {f.get('licenses',0)}")
            ts = r.get("technical_spec") or {}
            if ts.get("section_count"):
                lines.append(f"- 技术规范书：{ts.get('title','')}（{ts.get('section_count',0)} 节），已用于正文段落")
            else:
                lines.append("- 技术规范书：未接入，2.3～2.6 仍为待补充框架")
        else:
            lines.append(f"- 已填：主体/负责人 {f.get('leaders',0)} / 股东 {f.get('shareholders',0)} / "
                         f"财务年度 {f.get('finance_years',0)} / 业绩 {f.get('projects',0)} / 证照 {f.get('licenses',0)}")
        lines += [
                 f"- 自动插入图片：{len(r.get('自动插入图片') or [])} 张",
                 f"- 待补材料：{len(r.get('待补充') or [])} 项；待确认：{len(r.get('待确认') or [])} 项；数据告警：{len(r.get('数据告警') or [])} 项",
                 f"- 输出：{r.get('输出Word','')}", f"- 填充报告：{r.get('填充报告','')}"]
        warns = r.get("数据告警") or []
        if warns:
            lines.append("- 主要告警：")
            for w in warns[:5]:
                lines.append(f"  · {w}")
        gaps = r.get("输入缺口") or []
        if gaps:
            lines.append("- 输入缺口（未覆盖）：")
            for g in gaps:
                lines.append(f"  · {g.get('材料')}：{g.get('影响')}")
        lines.append("注意：这是初稿，文件中的【待补充】/【待确认】需人工处理后再提交。")
        return "\n".join(lines)

    @staticmethod
    def _fmt_audit(r: dict[str, Any]) -> str:
        if not r.get("ok"):
            return "审计失败：" + str(r.get("error"))
        pe = r.get("业绩证据", {})
        p = r.get("人员", {})
        lines = ["资产库审计：",
                 f"- 业绩证据齐全：{pe.get('齐全',0)} / {pe.get('总数',0)}",
                 f"- 人员：{p.get('total',0)} 人；有证书 {p.get('with_cert',0)} 人"]
        missing = p.get("missing_cert") or []
        if missing:
            lines.append("  · 无证书记录：" + "、".join(missing))
        lic = r.get("证照", {})
        if lic:
            lines.append(f"- 资质证照 {lic.get('total',0)} 条，需关注/待核 {len(lic.get('attention') or [])} 条")
        return "\n".join(lines)
