# -*- coding: utf-8 -*-
from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import shutil
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from bidagent import service
from bidagent.model_presets import PROVIDER_CHOICES

from . import db, deps, drafts, jobs, llm_config, schemas, security, settings, storage, style_learn, styles


def _user_public(user: dict[str, Any]) -> dict[str, Any]:
    quota = int(user.get("quota_generations", 0))
    used = int(user.get("used_generations", 0))
    return {
        "id": user["id"],
        "email": user["email"],
        "name": user.get("name", ""),
        "role": user.get("role", "user"),
        "quota_generations": quota,
        "used_generations": used,
        "remaining_generations": max(0, quota - used),
        "active": bool(user.get("active")),
        "created_at": user.get("created_at", ""),
    }


def _project_files(project_id: int) -> dict[str, Any]:
    rows = db.fetchall(
        "SELECT id, kind, original_name, size, created_at FROM files WHERE project_id=? ORDER BY created_at DESC",
        (project_id,),
    )
    out: dict[str, Any] = {}
    for r in rows:
        if r["kind"] not in out:
            out[r["kind"]] = r
    return out


def _latest_job(project_id: int, user_id: int) -> dict[str, Any] | None:
    row = db.fetchone(
        "SELECT * FROM jobs WHERE project_id=? AND user_id=? ORDER BY created_at DESC LIMIT 1",
        (project_id, user_id),
    )
    return _job_public(row, user_id, full=False) if row else None


def _job_public(job: dict[str, Any], user_id: int, *, full: bool = False) -> dict[str, Any]:
    result: dict[str, Any] = {}
    if job.get("result_json"):
        try:
            result = json.loads(job["result_json"])
        except Exception:
            result = {}
    if result:
        download_path = result.get("output_docx") or result.get("report_docx") or result.get("download_path")
        if download_path:
            result["download_url"] = f"/api/jobs/{job['id']}/download"
            result.setdefault("download_name", os.path.basename(download_path))
        for key in ("output_docx", "report_docx", "download_path", "report_md", "result_json",
                    "requirements_json", "requirements_md", "findings_json"):
            result.pop(key, None)
        if not full:
            result.pop("llm_content", None)
    return {
        "id": job["id"],
        "project_id": job["project_id"],
        "type": job["type"],
        "status": job["status"],
        "progress": job["progress"],
        "message": job["message"],
        "error": job["error"],
        "created_at": job["created_at"],
        "started_at": job["started_at"],
        "finished_at": job["finished_at"],
        "result": result,
    }


def _project_public(project: dict[str, Any], user_id: int) -> dict[str, Any]:
    return {
        "id": project["id"],
        "name": project["name"],
        "description": project.get("description", ""),
        "package": project.get("package", ""),
        "files": _project_files(project["id"]),
        "latest_job": _latest_job(project["id"], user_id),
        "created_at": project["created_at"],
        "updated_at": project["updated_at"],
    }


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.init_db()
    jobs.recover_interrupted()
    security.bootstrap_admin()
    yield


app = FastAPI(title="BidAgent Platform", version="0.3.1", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"ok": True, "service": "bidagent-platform", "version": "0.3.1"}


# ------------------------------ auth ------------------------------
@app.post("/api/auth/register")
def register(body: schemas.RegisterRequest) -> dict[str, Any]:
    user, err = security.register(body.email, body.password, body.name, body.invite_code)
    if not user:
        raise HTTPException(status_code=400, detail=err)
    token = security.create_session(user["id"])
    return {"token": token, "user": _user_public(user)}


@app.post("/api/auth/login")
def login(body: schemas.LoginRequest) -> dict[str, Any]:
    user = security.login(body.email, body.password)
    if not user:
        raise HTTPException(status_code=401, detail="邮箱或密码错误")
    token = security.create_session(user["id"])
    return {"token": token, "user": _user_public(user)}


@app.get("/api/me")
def me(user: dict[str, Any] = Depends(deps.get_current_user)) -> dict[str, Any]:
    return {"user": _user_public(user)}


@app.get("/api/model-providers")
def model_providers(_user: dict[str, Any] = Depends(deps.get_current_user)) -> dict[str, Any]:
    return {"providers": PROVIDER_CHOICES}


@app.get("/api/me/model")
def get_model(user: dict[str, Any] = Depends(deps.get_current_user)) -> dict[str, Any]:
    return llm_config.model_state(user["id"])


@app.put("/api/me/model")
def put_model(body: schemas.ModelConfigIn, user: dict[str, Any] = Depends(deps.get_current_user)) -> dict[str, Any]:
    try:
        return llm_config.save_model_config(user["id"], body)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ------------------------------ style learning ------------------------------
@app.get("/api/me/style")
def get_style(user: dict[str, Any] = Depends(deps.get_current_user)) -> dict[str, Any]:
    return {
        "samples": styles.list_samples(user["id"]),
        "profile": styles.get_profile(user["id"]),
        "model_configured": bool(llm_config.resolve_llm_config(user["id"])),
    }


@app.post("/api/me/style/samples")
async def upload_style_sample(file: UploadFile = File(...),
                              user: dict[str, Any] = Depends(deps.get_current_user)) -> dict[str, Any]:
    original = storage.safe_filename(file.filename or "style.docx")
    ext = Path(original).suffix.lower()
    if ext != ".docx":
        raise HTTPException(status_code=400, detail="历史技术标书样本目前只支持 .docx")
    dest = storage.user_style_dir(user["id"]) / f"{uuid.uuid4().hex}{ext}"
    size = 0
    sha = hashlib.sha256()
    tmp = dest.with_suffix(dest.suffix + ".part")
    try:
        with open(tmp, "wb") as f:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > settings.max_upload_bytes():
                    raise HTTPException(status_code=413, detail="文件过大")
                f.write(chunk)
                sha.update(chunk)
        if size == 0:
            raise HTTPException(status_code=400, detail="文件为空")
        tmp.replace(dest)
    except HTTPException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    try:
        styles.add_sample(user["id"], original, Path(original).stem, str(dest), size, sha.hexdigest())
    except Exception:
        try:
            dest.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return {"ok": True, "samples": styles.list_samples(user["id"])}


@app.post("/api/me/style/learn")
def learn_style(user: dict[str, Any] = Depends(deps.get_current_user)) -> dict[str, Any]:
    rows = styles.sample_paths(user["id"])
    if not rows:
        raise HTTPException(status_code=400, detail="请先上传历史技术标书样本")
    samples = []
    try:
        for r in rows:
            samples.append(style_learn.extract_style_sample(r["path"], title=r.get("title", "")))
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"历史标书解析失败：{e}")
    config = llm_config.resolve_llm_config(user["id"])
    consumed = False
    if config:
        row = db.fetchone("SELECT quota_generations, used_generations FROM users WHERE id=?", (user["id"],))
        if not row or row["used_generations"] >= row["quota_generations"]:
            raise HTTPException(status_code=402, detail="生成配额已用完，无法调用大模型学习风格")
        consumed = security.consume_generation(user["id"])
        if not consumed:
            raise HTTPException(status_code=402, detail="生成配额已用完")
    try:
        profile = style_learn.learn_style(samples, config)
    except Exception:
        if consumed:
            security.refund_generation(user["id"])
        raise
    if consumed and profile.get("source") != "llm":
        security.refund_generation(user["id"])
    profile["sample_count"] = len(samples)
    styles.save_profile(user["id"], profile)
    return {"profile": profile, "samples": styles.list_samples(user["id"])}


@app.delete("/api/me/style")
def clear_style(user: dict[str, Any] = Depends(deps.get_current_user)) -> dict[str, Any]:
    styles.delete_all(user["id"])
    shutil.rmtree(storage.user_style_dir(user["id"]), ignore_errors=True)
    return {"ok": True}


# ------------------------------ admin ------------------------------
@app.post("/api/admin/invites")
def create_invite(body: schemas.InviteCreate, user: dict[str, Any] = Depends(deps.require_admin)) -> dict[str, Any]:
    return security.create_invite(user["id"], code=body.code, max_uses=body.max_uses, note=body.note)


@app.get("/api/admin/invites")
def list_invites(_user: dict[str, Any] = Depends(deps.require_admin)) -> dict[str, Any]:
    return {"invites": security.list_invites()}


@app.get("/api/admin/users")
def list_users(_user: dict[str, Any] = Depends(deps.require_admin)) -> dict[str, Any]:
    return {"users": security.list_users()}


@app.patch("/api/admin/users/{user_id}")
def update_user(user_id: int, body: schemas.UserUpdate,
                _user: dict[str, Any] = Depends(deps.require_admin)) -> dict[str, Any]:
    u = security.update_user(user_id, quota=body.quota_generations, active=body.active)
    if not u:
        raise HTTPException(status_code=404, detail="用户不存在")
    return _user_public(u)


# ------------------------------ projects ------------------------------
@app.get("/api/projects")
def list_projects(user: dict[str, Any] = Depends(deps.get_current_user)) -> dict[str, Any]:
    rows = db.fetchall("SELECT * FROM projects WHERE user_id=? ORDER BY updated_at DESC", (user["id"],))
    return {"projects": [_project_public(p, user["id"]) for p in rows]}


@app.post("/api/projects")
def create_project(body: schemas.ProjectCreate, user: dict[str, Any] = Depends(deps.get_current_user)) -> dict[str, Any]:
    pid = db.execute(
        "INSERT INTO projects(user_id, name, description, package, out_dir, created_at, updated_at) "
        "VALUES(?,?,?,?,?,?,?)",
        (user["id"], body.name.strip(), body.description.strip(), body.package.strip(), "", db.now(), db.now()),
    )
    out_dir = storage.project_out_dir(pid)
    db.execute("UPDATE projects SET out_dir=? WHERE id=?", (str(out_dir), pid))
    p = db.fetchone("SELECT * FROM projects WHERE id=?", (pid,))
    return _project_public(p, user["id"])


@app.get("/api/projects/{project_id}")
def get_project(project: dict[str, Any] = Depends(deps.get_owned_project)) -> dict[str, Any]:
    return _project_public(project, project["user_id"])


@app.patch("/api/projects/{project_id}")
def update_project(body: schemas.ProjectUpdate,
                   project: dict[str, Any] = Depends(deps.get_owned_project)) -> dict[str, Any]:
    sets, args = [], []
    if body.name is not None:
        sets.append("name=?")
        args.append(body.name.strip())
    if body.description is not None:
        sets.append("description=?")
        args.append(body.description.strip())
    if body.package is not None:
        sets.append("package=?")
        args.append(body.package.strip())
    if sets:
        sets.append("updated_at=?")
        args.append(db.now())
        args.append(project["id"])
        db.execute(f"UPDATE projects SET {', '.join(sets)} WHERE id=?", args)
    p = db.fetchone("SELECT * FROM projects WHERE id=?", (project["id"],))
    return _project_public(p, project["user_id"])


@app.delete("/api/projects/{project_id}")
def delete_project(project: dict[str, Any] = Depends(deps.get_owned_project)) -> dict[str, Any]:
    # 数据库级联删除项目、文件、任务；再删除文件目录
    db.execute("DELETE FROM projects WHERE id=?", (project["id"],))
    shutil.rmtree(storage.project_dir(project["id"]), ignore_errors=True)
    return {"ok": True}


@app.post("/api/projects/{project_id}/files")
async def upload_file(project_id: int, kind: str = Form(...), file: UploadFile = File(...),
                      project: dict[str, Any] = Depends(deps.get_owned_project)) -> dict[str, Any]:
    if kind not in storage.KINDS:
        raise HTTPException(status_code=400, detail="不支持的文件类型")
    original = storage.safe_filename(file.filename or "file")
    try:
        dest = storage.upload_path(project_id, kind, original)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    max_bytes = settings.max_upload_bytes()
    size = 0
    sha = hashlib.sha256()
    tmp = dest.with_suffix(dest.suffix + ".part")
    try:
        with open(tmp, "wb") as f:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > max_bytes:
                    raise HTTPException(status_code=413, detail="文件过大")
                f.write(chunk)
                sha.update(chunk)
        tmp.replace(dest)
    except HTTPException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    except Exception as e:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise HTTPException(status_code=500, detail=f"上传失败：{e}")
    if kind == "asset_db":
        ok, msg = storage.validate_asset_db(dest)
        if not ok:
            try:
                dest.unlink(missing_ok=True)
            except OSError:
                pass
            raise HTTPException(status_code=400, detail=msg)
    extracted = 0
    if kind == "asset_zip":
        root = storage.asset_root_dir(project_id)
        try:
            extracted = storage.extract_asset_zip(dest, root)
        except Exception as e:
            try:
                dest.unlink(missing_ok=True)
            except OSError:
                pass
            raise HTTPException(status_code=400, detail=f"资产图片 ZIP 解压失败：{e}")
        col = "asset_root_path"
        value = str(root)
    else:
        col = {
            "procurement": "procurement_path",
            "announcement": "announcement_path",
            "tech_spec": "tech_spec_path",
            "asset_db": "asset_db_path",
            "bid_business": "bid_business_path",
            "bid_technical": "bid_technical_path",
        }[kind]
        value = str(dest)
    db.execute(f"INSERT INTO files(user_id, project_id, kind, original_name, path, size, sha256, created_at) "
               "VALUES(?,?,?,?,?,?,?,?)",
               (project["user_id"], project_id, kind, original, str(dest), size, sha.hexdigest(), db.now()))
    db.execute(f"UPDATE projects SET {col}=?, updated_at=? WHERE id=?", (value, db.now(), project_id))
    return {"ok": True, "kind": kind, "original_name": original, "size": size,
            "extracted_files": extracted}


# ------------------------------ jobs ------------------------------
@app.post("/api/projects/{project_id}/parse")
def start_parse(project: dict[str, Any] = Depends(deps.get_owned_project)) -> dict[str, Any]:
    if not project.get("procurement_path") or not project.get("package"):
        raise HTTPException(status_code=400, detail="请先上传采购文件并填写分标/包")
    job_id = jobs.create_job(project["user_id"], project["id"], "parse")
    return {"job_id": job_id}


@app.post("/api/projects/{project_id}/asset-audit")
def start_asset_audit(project: dict[str, Any] = Depends(deps.get_owned_project)) -> dict[str, Any]:
    if not project.get("asset_db_path") or not os.path.isfile(project["asset_db_path"]):
        raise HTTPException(status_code=400, detail="请先上传资产库数据库（assets.db）")
    job_id = jobs.create_job(project["user_id"], project["id"], "asset_audit")
    return {"job_id": job_id}


@app.post("/api/projects/{project_id}/fill-business")
def start_fill_business(project: dict[str, Any] = Depends(deps.get_owned_project)) -> dict[str, Any]:
    if not project.get("procurement_path") or not project.get("package"):
        raise HTTPException(status_code=400, detail="请先上传采购文件并填写分标/包")
    if not project.get("asset_db_path") or not os.path.isfile(project["asset_db_path"]):
        raise HTTPException(status_code=400, detail="请先上传资产库数据库（assets.db）")
    job_id = jobs.create_job(project["user_id"], project["id"], "fill_business")
    return {"job_id": job_id}


@app.post("/api/projects/{project_id}/check")
def start_check(project: dict[str, Any] = Depends(deps.get_owned_project)) -> dict[str, Any]:
    if not project.get("procurement_path") or not project.get("package"):
        raise HTTPException(status_code=400, detail="请先上传采购文件并填写分标/包")
    if not project.get("bid_business_path") and not project.get("bid_technical_path"):
        raise HTTPException(status_code=400, detail="请先上传要检查的商务投标文件和/或技术投标文件")
    job_id = jobs.create_job(project["user_id"], project["id"], "check_bid")
    return {"job_id": job_id}


@app.post("/api/projects/{project_id}/generate-technical")
def start_generate(project: dict[str, Any] = Depends(deps.get_owned_project),
                   user: dict[str, Any] = Depends(deps.get_current_user)) -> dict[str, Any]:
    if not project.get("procurement_path") or not project.get("tech_spec_path") or not project.get("asset_db_path"):
        raise HTTPException(status_code=400, detail="请先上传采购文件、技术规范书和资产库数据库")
    if not project.get("package"):
        raise HTTPException(status_code=400, detail="请先填写分标/包")
    if not llm_config.resolve_llm_config(user["id"]):
        raise HTTPException(status_code=400, detail="平台未配置默认模型，且你未设置自有模型")
    row = db.fetchone("SELECT quota_generations, used_generations FROM users WHERE id=?", (user["id"],))
    if not row or row["used_generations"] >= row["quota_generations"]:
        raise HTTPException(status_code=402, detail="生成配额已用完")
    job_id = jobs.create_job(user["id"], project["id"], "generate_technical")
    return {"job_id": job_id}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str, user: dict[str, Any] = Depends(deps.get_current_user)) -> dict[str, Any]:
    row = jobs.get_job(job_id, user["id"])
    if not row:
        raise HTTPException(status_code=404, detail="任务不存在")
    return _job_public(row, user["id"], full=True)


@app.get("/api/projects/{project_id}/jobs")
def project_jobs(project_id: int, user: dict[str, Any] = Depends(deps.get_current_user)) -> dict[str, Any]:
    project = db.fetchone("SELECT id FROM projects WHERE id=? AND user_id=?", (project_id, user["id"]))
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")
    rows = jobs.list_jobs(user["id"], project_id)
    return {"jobs": [_job_public(r, user["id"], full=False) for r in rows]}


@app.get("/api/jobs/{job_id}/download")
def download(job_id: str, user: dict[str, Any] = Depends(deps.get_current_user)) -> FileResponse:
    row = jobs.get_job(job_id, user["id"])
    if not row:
        raise HTTPException(status_code=404, detail="任务不存在")
    if row["status"] != "completed":
        raise HTTPException(status_code=409, detail="任务尚未完成")
    try:
        result = json.loads(row.get("result_json") or "{}")
    except Exception:
        result = {}
    path = result.get("output_docx") or result.get("report_docx") or result.get("download_path")
    if not path or not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="文件不存在")
    filename = result.get("download_name") or os.path.basename(path)
    lower = filename.lower()
    if lower.endswith(".docx"):
        media_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    elif lower.endswith(".md"):
        media_type = "text/markdown; charset=utf-8"
    elif lower.endswith(".json"):
        media_type = "application/json"
    else:
        media_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    return FileResponse(path, filename=filename, media_type=media_type)


# ------------------------------ review workbench ------------------------------
@app.get("/api/projects/{project_id}/draft")
def latest_draft(project_id: int, user: dict[str, Any] = Depends(deps.get_current_user)) -> dict[str, Any]:
    project = db.fetchone("SELECT id FROM projects WHERE id=? AND user_id=?", (project_id, user["id"]))
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")
    d = drafts.get_latest_draft(project_id, user["id"])
    if not d:
        raise HTTPException(status_code=404, detail="还没有待复核的技术应答，请先生成技术文件")
    return d


@app.get("/api/drafts/{draft_id}")
def get_draft(draft_id: int, user: dict[str, Any] = Depends(deps.get_current_user)) -> dict[str, Any]:
    d = drafts.get_draft(draft_id, user["id"])
    if not d:
        raise HTTPException(status_code=404, detail="复核草稿不存在")
    return d


@app.patch("/api/draft-items/{item_id}")
def patch_draft_item(item_id: int, body: schemas.DraftItemUpdate,
                     user: dict[str, Any] = Depends(deps.get_current_user)) -> dict[str, Any]:
    try:
        item = drafts.update_item(item_id, user["id"], content=body.content,
                                  citations=body.citations, status=body.status,
                                  comment=body.comment)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not item:
        raise HTTPException(status_code=404, detail="复核项不存在")
    return {"item": item, "draft": drafts.get_draft(item["draft_id"], user["id"])}


@app.post("/api/drafts/{draft_id}/approve-all")
def approve_all(draft_id: int, user: dict[str, Any] = Depends(deps.get_current_user)) -> dict[str, Any]:
    d = drafts.approve_all(draft_id, user["id"])
    if not d:
        raise HTTPException(status_code=404, detail="复核草稿不存在")
    return d


@app.post("/api/drafts/{draft_id}/export")
def export_draft(draft_id: int, user: dict[str, Any] = Depends(deps.get_current_user)) -> dict[str, Any]:
    draft = drafts.get_draft(draft_id, user["id"])
    if not draft:
        raise HTTPException(status_code=404, detail="复核草稿不存在")
    if not drafts.all_approved(draft):
        pending = draft["summary"]["total"] - draft["summary"]["approved"]
        raise HTTPException(status_code=400, detail=f"还有 {pending} 项没有通过，全部通过后才能导出复核版")
    project = db.fetchone("SELECT * FROM projects WHERE id=? AND user_id=?",
                          (draft["project_id"], user["id"]))
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")
    req_path = os.path.join(project["out_dir"], "requirements.json")
    if not os.path.isfile(req_path):
        raise HTTPException(status_code=400, detail="缺少 requirements.json，请先重新生成技术文件")
    if not project.get("asset_db_path") or not os.path.isfile(project["asset_db_path"]):
        raise HTTPException(status_code=400, detail="缺少资产库数据库，无法导出复核版")
    llm_content = drafts.build_llm_content(draft)
    out_dir = storage.reviewed_out_dir(project["id"])
    try:
        res = service.fill_technical_project(
            req_path, project["asset_db_path"], str(out_dir), llm_content=llm_content,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"复核版生成失败：{e}")
    drafts.mark_exported(draft_id, res["output_docx"])
    updated = drafts.get_draft(draft_id, user["id"])
    return {"ok": True, "draft": updated, "download_url": f"/api/drafts/{draft_id}/download"}


@app.get("/api/drafts/{draft_id}/download")
def download_draft(draft_id: int, user: dict[str, Any] = Depends(deps.get_current_user)) -> FileResponse:
    draft = drafts.get_draft(draft_id, user["id"])
    if not draft or not draft.get("download_url"):
        raise HTTPException(status_code=404, detail="复核版尚未导出")
    row = db.fetchone("SELECT export_path FROM drafts WHERE id=? AND user_id=?", (draft_id, user["id"]))
    path = (row or {}).get("export_path", "")
    if not path or not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="复核版文件不存在")
    return FileResponse(path, filename="技术文件（复核版）.docx",
                        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")


# ------------------------------ static web ------------------------------
_web = settings.web_dist()
if _web.exists():
    app.mount("/", StaticFiles(directory=str(_web), html=True), name="web")
else:
    @app.get("/")
    def root() -> dict[str, Any]:
        return {"service": "BidAgent Platform", "docs": "/docs", "frontend": "尚未构建（platform/web）"}
