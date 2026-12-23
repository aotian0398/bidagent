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
        else:
            raise RuntimeError(f"未知任务类型：{job['type']}")
        _update_job(job_id, status="completed", progress=100, message="完成",
                    result_json=json.dumps(result, ensure_ascii=False), finished_at=db.now())
    except Exception as e:
        _update_job(job_id, status="failed", message="失败", error=str(e), finished_at=db.now())


def _require_project_files(project: dict[str, Any], *, need_asset: bool = False) -> None:
    if not project.get("procurement_path") or not os.path.exists(project["procurement_path"]):
        raise RuntimeError("请先上传采购文件")
    if not project.get("package"):
        raise RuntimeError("请先填写分标/包")
    if not project.get("tech_spec_path") or not os.path.exists(project["tech_spec_path"]):
        raise RuntimeError("请先上传技术规范书")
    if need_asset and (not project.get("asset_db_path") or not os.path.exists(project["asset_db_path"])):
        raise RuntimeError("请先上传资产库数据库（assets.db）")


def _run_parse(job_id: str, user: dict[str, Any], project: dict[str, Any]) -> dict[str, Any]:
    if not project.get("procurement_path") or not project.get("package"):
        raise RuntimeError("请先上传采购文件并填写分标/包")
    if not project.get("tech_spec_path"):
        raise RuntimeError("请先上传技术规范书")
    _progress(job_id, 5, "解析采购文件和技术规范书…")
    out_dir = project.get("out_dir") or str(storage.project_out_dir(project["id"]))
    r = service.parse_project(
        project["procurement_path"], project["package"],
        announcement=project.get("announcement_path") or None,
        out_dir=out_dir,
        tech_spec=project.get("tech_spec_path") or None,
    )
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
    _require_project_files(project, need_asset=True)
    config = llm_config.resolve_llm_config(user["id"])
    if not config:
        raise RuntimeError("平台未配置默认模型，且你未设置自有模型")
    # 检查配额（在真正消耗前）
    row = db.fetchone("SELECT quota_generations, used_generations FROM users WHERE id=?", (user["id"],))
    if not row or row["used_generations"] >= row["quota_generations"]:
        raise RuntimeError("本月生成配额已用完")
    out_dir = project.get("out_dir") or str(storage.project_out_dir(project["id"]))
    _progress(job_id, 8, "解析采购文件和技术规范书…")
    r = service.parse_project(
        project["procurement_path"], project["package"],
        announcement=project.get("announcement_path") or None,
        out_dir=out_dir,
        tech_spec=project.get("tech_spec_path") or None,
    )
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
        llm_content=llm_content,
    )
    draft_id = drafts.create_from_llm_content(user["id"], project["id"], job_id, llm_content)
    return {
        "kind": "generate_technical",
        "project_name": (req.get("package") or {}).get("project_name", ""),
        "package": f"{(req.get('package') or {}).get('lot_no','')}/{(req.get('package') or {}).get('package_no','')}",
        "output_docx": res["output_docx"],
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


def get_job(job_id: str, user_id: int) -> dict[str, Any] | None:
    return db.fetchone("SELECT * FROM jobs WHERE id=? AND user_id=?", (job_id, user_id))


def list_jobs(user_id: int, project_id: int | None = None) -> list[dict[str, Any]]:
    if project_id is None:
        return db.fetchall("SELECT * FROM jobs WHERE user_id=? ORDER BY created_at DESC LIMIT 50", (user_id,))
    return db.fetchall("SELECT * FROM jobs WHERE user_id=? AND project_id=? ORDER BY created_at DESC LIMIT 50",
                       (user_id, project_id))
