# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from bidagent import service
from bidagent.llm_tech import generate_llm_tech
from bidagent.tech_spec import summary as spec_summary

from . import db, drafts, llm_config, security, storage, styles

_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="bidagent-job")


def recover_interrupted() -> None:
    db.execute("UPDATE jobs SET status='failed', error='服务重启，任务被中断，请重新提交', finished_at=? "
               "WHERE status IN ('queued','running')", (db.now(),))


def create_job(user_id: int, project_id: int, job_type: str) -> str:
    job_id = uuid.uuid4().hex
    db.execute(
        "INSERT INTO jobs(id, user_id, project_id, type, status, progress, message, created_at) "
        "VALUES(?,?,?,?,?,?,?,?)",
        (job_id, user_id, project_id, job_type, "queued", 0, "排队中", db.now()),
    )
    _EXECUTOR.submit(_run_job, job_id)
    return job_id


def _update_job(job_id: str, **fields: Any) -> None:
    if not fields:
        return
    sets = []
    args = []
    for k, v in fields.items():
        sets.append(f"{k}=?")
        args.append(v)
    args.append(job_id)
    db.execute(f"UPDATE jobs SET {', '.join(sets)} WHERE id=?", args)


def _progress(job_id: str, value: int, message: str) -> None:
    _update_job(job_id, progress=max(0, min(100, int(value))), message=message[:200])


def _run_job(job_id: str) -> None:
    job = db.fetchone("SELECT * FROM jobs WHERE id=?", (job_id,))
    if not job:
        return
    _update_job(job_id, status="running", started_at=db.now(), message="开始执行", progress=1)
    try:
        user = db.fetchone("SELECT * FROM users WHERE id=?", (job["user_id"],))
        project = db.fetchone("SELECT * FROM projects WHERE id=? AND user_id=?", (job["project_id"], job["user_id"]))
        if not user or not project:
            raise RuntimeError("用户或项目不存在")
        if job["type"] == "parse":
            result = _run_parse(job_id, user, project)
        elif job["type"] == "generate_technical":
            result = _run_generate(job_id, user, project)
        elif job["type"] == "fill_business":
            result = _run_business(job_id, user, project)
        elif job["type"] == "check_bid":
            result = _run_check(job_id, user, project)
        elif job["type"] == "asset_audit":
            result = _run_asset_audit(job_id, user, project)
        else:
            raise RuntimeError(f"未知任务类型：{job['type']}")
        _update_job(job_id, status="completed", progress=100, message="完成",
                    result_json=json.dumps(result, ensure_ascii=False), finished_at=db.now())
    except Exception as e:
        _update_job(job_id, status="failed", message="失败", error=str(e), finished_at=db.now())


def _require_project_files(project: dict[str, Any], *, need_spec: bool = True,
                           need_asset: bool = False) -> None:
    if not project.get("procurement_path") or not os.path.exists(project["procurement_path"]):
        raise RuntimeError("请先上传采购文件")
    if not project.get("package"):
        raise RuntimeError("请先填写分标/包")
    if need_spec and (not project.get("tech_spec_path") or not os.path.exists(project["tech_spec_path"])):
        raise RuntimeError("请先上传技术规范书")
    if need_asset and (not project.get("asset_db_path") or not os.path.exists(project["asset_db_path"])):
        raise RuntimeError("请先上传资产库数据库（assets.db）")


def _project_out_dir(project: dict[str, Any]) -> str:
    return project.get("out_dir") or str(storage.project_out_dir(project["id"]))


def _requirements_fresh(project: dict[str, Any], out_dir: str) -> bool:
    req_path = os.path.join(out_dir, "requirements.json")
    if not os.path.isfile(req_path):
        return False
    req_mtime = os.path.getmtime(req_path)
    for key in ("procurement_path", "announcement_path", "tech_spec_path"):
        p = project.get(key)
        if p and os.path.isfile(p) and os.path.getmtime(p) > req_mtime:
            return False
    return True


def _parse_project(job_id: str, project: dict[str, Any], *, force: bool = True,
                   progress: int = 5, message: str = "解析采购文件…") -> tuple[dict[str, Any], str]:
    if not project.get("procurement_path") or not os.path.exists(project["procurement_path"]):
        raise RuntimeError("请先上传采购文件")
    if not project.get("package"):
        raise RuntimeError("请先填写分标/包")
    out_dir = _project_out_dir(project)
    req_path = os.path.join(out_dir, "requirements.json")
    md_path = os.path.join(out_dir, "requirements.md")
    if not force and _requirements_fresh(project, out_dir):
        with open(req_path, "r", encoding="utf-8") as f:
            req = json.load(f)
        return {
            "requirements": req,
            "requirements_json": os.path.abspath(req_path),
            "requirements_md": os.path.abspath(md_path),
            "input_gaps": req.get("input_gaps", []),
        }, out_dir
    _progress(job_id, progress, message)
    r = service.parse_project(
        project["procurement_path"], project["package"],
        announcement=project.get("announcement_path") or None,
        out_dir=out_dir,
        tech_spec=project.get("tech_spec_path") or None,
    )
    return r, out_dir


def _require_asset_db(project: dict[str, Any]) -> str:
    path = project.get("asset_db_path") or ""
    if not path or not os.path.isfile(path):
        raise RuntimeError("请先上传资产库数据库（assets.db）")
    return path


def _run_parse(job_id: str, user: dict[str, Any], project: dict[str, Any]) -> dict[str, Any]:
    r, _out_dir = _parse_project(job_id, project, force=True, progress=5, message="解析采购文件…")
    req = r["requirements"]
    return {
        "kind": "parse",
        "project_name": (req.get("package") or {}).get("project_name", ""),
        "package": f"{(req.get('package') or {}).get('lot_no','')}/{(req.get('package') or {}).get('package_no','')}",
        "requirements_json": r["requirements_json"],
        "requirements_md": r["requirements_md"],
        "input_gaps": req.get("input_gaps", []),
        "technical_spec": spec_summary(req.get("technical_spec")),
    }


def _run_generate(job_id: str, user: dict[str, Any], project: dict[str, Any]) -> dict[str, Any]:
    _require_project_files(project, need_spec=True, need_asset=True)
    config = llm_config.resolve_llm_config(user["id"])
    if not config:
        raise RuntimeError("平台未配置默认模型，且你未设置自有模型")
    # 检查配额（在真正消耗前）
    row = db.fetchone("SELECT quota_generations, used_generations FROM users WHERE id=?", (user["id"],))
    if not row or row["used_generations"] >= row["quota_generations"]:
        raise RuntimeError("本月生成配额已用完")
    out_dir = _project_out_dir(project)
    r, _out_dir = _parse_project(job_id, project, force=True, progress=8,
                                 message="解析采购文件和技术规范书…")
    req_path = r["requirements_json"]
    req = r["requirements"]
    if not req.get("technical_spec"):
        raise RuntimeError("技术规范书未成功解析，无法生成技术应答")
    if not security.consume_generation(user["id"]):
        raise RuntimeError("本月生成配额已用完")
    _progress(job_id, 15, "准备规范与公司资产，调用大模型生成技术应答…")

    def cb(msg: str) -> None:
        if "技术标" in msg:
            _progress(job_id, 30, msg)
        elif "逐条" in msg:
            _progress(job_id, 55, msg)
        elif "评分点" in msg:
            _progress(job_id, 80, msg)
        else:
            _progress(job_id, 50, msg)

    style_profile = styles.get_profile(user["id"])
    llm_content = generate_llm_tech(req, project["asset_db_path"], config,
                                    progress=cb, style_profile=style_profile)
    _progress(job_id, 90, "大模型应答完成，正在组装技术文件…")
    res = service.fill_technical_project(
        req_path, project["asset_db_path"],
        os.path.join(out_dir, "technical"),
        asset_root=project.get("asset_root_path") or None,
        llm_content=llm_content,
    )
    draft_id = drafts.create_from_llm_content(user["id"], project["id"], job_id, llm_content)
    return {
        "kind": "generate_technical",
        "project_name": (req.get("package") or {}).get("project_name", ""),
        "package": f"{(req.get('package') or {}).get('lot_no','')}/{(req.get('package') or {}).get('package_no','')}",
        "output_docx": res["output_docx"],
        "download_name": "技术文件（自动生成）.docx",
        "report_md": res["report_md"],
        "result_json": res.get("result_json", ""),
        "placeholders": res.get("placeholders", []),
        "confirmations": res.get("confirmations", []),
        "warnings": res.get("warnings", []),
        "filled": res.get("filled", {}),
        "technical_spec": spec_summary(req.get("technical_spec")),
        "llm_content": llm_content,
        "llm_validation": res.get("llm_validation", {}),
        "draft_id": draft_id,
        "style_applied": bool(style_profile),
        "style_source": (style_profile or {}).get("source", ""),
    }


def _run_business(job_id: str, user: dict[str, Any], project: dict[str, Any]) -> dict[str, Any]:
    _require_project_files(project, need_spec=False, need_asset=True)
    r, out_dir = _parse_project(job_id, project, force=False, progress=5, message="解析采购文件…")
    req = r["requirements"]
    _progress(job_id, 25, "根据资产库生成商务标初稿…")
    res = service.fill_business_project(
        r["requirements_json"], project["asset_db_path"],
        os.path.join(out_dir, "business"),
        asset_root=project.get("asset_root_path") or None,
    )
    _progress(job_id, 95, "商务标初稿已生成")
    return {
        "kind": "fill_business",
        "project_name": (req.get("package") or {}).get("project_name", ""),
        "package": f"{(req.get('package') or {}).get('lot_no','')}/{(req.get('package') or {}).get('package_no','')}",
        "output_docx": res.get("output_docx", ""),
        "download_name": "商务文件（自动生成）.docx",
        "report_md": res.get("report_md", ""),
        "result_json": res.get("result_json", ""),
        "filled": res.get("filled", {}),
        "placeholders": res.get("placeholders", []),
        "confirmations": res.get("confirmations", []),
        "warnings": res.get("warnings", []),
        "inserted_images": [
            {"section": x.get("section", ""), "file": os.path.basename(x.get("file", ""))}
            for x in res.get("inserted_images", [])
        ],
        "asset_root_used": bool(project.get("asset_root_path")),
    }


def _run_check(job_id: str, user: dict[str, Any], project: dict[str, Any]) -> dict[str, Any]:
    biz = project.get("bid_business_path") or ""
    tech = project.get("bid_technical_path") or ""
    if not biz and not tech:
        raise RuntimeError("请先上传要检查的商务投标文件和/或技术投标文件")
    if biz and not os.path.isfile(biz):
        raise RuntimeError("商务投标文件不存在，请重新上传")
    if tech and not os.path.isfile(tech):
        raise RuntimeError("技术投标文件不存在，请重新上传")
    r, out_dir = _parse_project(job_id, project, force=False, progress=5,
                                message="解析采购文件，准备检查基线…")
    asset_db = project.get("asset_db_path") or ""
    if asset_db and not os.path.isfile(asset_db):
        raise RuntimeError("资产库文件不存在，请重新上传或清空")
    _progress(job_id, 30, "运行标书检查规则…")
    res = service.check_project(
        r["requirements_json"], biz or None, tech or None,
        os.path.join(out_dir, "check"),
        assets_db=asset_db or None,
    )
    check = res.get("check") or {}
    _progress(job_id, 95, "标书检查报告已生成")
    return {
        "kind": "check_bid",
        "project_name": (r["requirements"].get("package") or {}).get("project_name", ""),
        "summary": res.get("summary", {}),
        "findings": check.get("findings", []),
        "manual_checks": check.get("manual_checks", []),
        "input_gaps": check.get("input_gaps", []),
        "report_docx": res.get("report_docx", ""),
        "download_name": "标书检查报告.docx",
        "report_md": res.get("report_md", ""),
        "findings_json": res.get("findings_json", ""),
    }


def _audit_markdown(a: dict[str, Any]) -> str:
    counts = a.get("counts") or {}
    lines = ["# 资产库审计报告", "", f"- 审计日期：{a.get('date', '')}", "", "## 记录数", ""]
    if counts:
        for k, v in counts.items():
            lines.append(f"- {k}：{v}")
    else:
        lines.append("- 无记录")
    pe = a.get("project_evidence") or {}
    lines += ["", "## 业绩证据", "",
              f"- 证据齐全：{pe.get('complete', 0)} / {pe.get('total', 0)}",
              f"- 待补：{len(pe.get('missing') or [])} 项"]
    for x in pe.get("missing") or []:
        lines.append(f"  - {x.get('project_id','')} {x.get('name','')}：缺 {'、'.join(x.get('missing') or [])}")
    p = a.get("personnel") or {}
    lines += ["", "## 人员与证书", "",
              f"- 人员：{p.get('total', 0)} 人；有证书记录：{p.get('with_cert', 0)} 人",
              f"- 无证书记录：{len(p.get('missing_cert') or [])} 人"]
    for name in p.get("missing_cert") or []:
        lines.append(f"  - {name}")
    lic = a.get("licenses") or {}
    lines += ["", "## 资质证照", "", f"- 共 {lic.get('total', 0)} 条；需关注/待核 {len(lic.get('attention') or [])} 条"]
    for x in lic.get("attention") or []:
        lines.append(f"  - {x.get('name','')}：{x.get('reason','')}（有效期：{x.get('valid_to','') or '未填'}）")
    cert = a.get("certs") or {}
    lines += ["", "## 人员证书", "", f"- 共 {cert.get('total', 0)} 条；需关注/待核 {len(cert.get('attention') or [])} 条"]
    for x in cert.get("attention") or []:
        lines.append(f"  - {x.get('name','')} / {x.get('cert','')}：{x.get('reason','')}（有效期：{x.get('valid_to','') or '未填'}）")
    orphans = a.get("orphan_evidence") or []
    if orphans:
        lines += ["", "## 孤儿证据", ""]
        for x in orphans:
            lines.append(f"- 证据表指向不存在的项目：{x.get('project_id','') or '空'} {x.get('name','')}")
    lines += ["", "## 说明", "",
              "- 本报告由资产库 SQLite 直接审计生成，不调用大模型。",
              "- 状态、有效期和证据完整性以资产库记录为准，提交前仍应核对原件或官方查询。"]
    return "\n".join(lines) + "\n"


def _run_asset_audit(job_id: str, user: dict[str, Any], project: dict[str, Any]) -> dict[str, Any]:
    asset_db = _require_asset_db(project)
    _progress(job_id, 20, "读取资产库并检查证照、人员、业绩证据…")
    a = service.asset_audit(asset_db)
    out_dir = os.path.join(_project_out_dir(project), "audit")
    os.makedirs(out_dir, exist_ok=True)
    json_path = os.path.join(out_dir, "asset-audit.json")
    md_path = os.path.join(out_dir, "asset-audit-report.md")
    with open(json_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(a, f, ensure_ascii=False, indent=2)
    with open(md_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(_audit_markdown(a))
    _progress(job_id, 95, "资产库审计完成")
    return {
        "kind": "asset_audit",
        "audit": a,
        "download_path": md_path,
        "download_name": "资产库审计报告.md",
        "report_md": md_path,
        "result_json": json_path,
    }


def get_job(job_id: str, user_id: int) -> dict[str, Any] | None:
    return db.fetchone("SELECT * FROM jobs WHERE id=? AND user_id=?", (job_id, user_id))


def list_jobs(user_id: int, project_id: int | None = None) -> list[dict[str, Any]]:
    if project_id is None:
        return db.fetchall("SELECT * FROM jobs WHERE user_id=? ORDER BY created_at DESC LIMIT 50", (user_id,))
    return db.fetchall("SELECT * FROM jobs WHERE user_id=? AND project_id=? ORDER BY created_at DESC LIMIT 50",
                       (user_id, project_id))
