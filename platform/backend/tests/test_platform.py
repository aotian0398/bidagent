# -*- coding: utf-8 -*-
import io
import json
import os
import shutil
import tempfile
import time
import unittest
import zipfile

from cryptography.fernet import Fernet
from docx import Document
from PIL import Image

DATA_DIR = tempfile.mkdtemp(prefix="bidagent-platform-test-")
os.environ["BIDAGENT_DATA_DIR"] = DATA_DIR
os.environ["BIDAGENT_SECRET_KEY"] = Fernet.generate_key().decode()
os.environ["BIDAGENT_ADMIN_EMAIL"] = "admin@test.local"
os.environ["BIDAGENT_ADMIN_PASSWORD"] = "AdminPass123"
os.environ["BIDAGENT_DEFAULT_QUOTA"] = "5"
os.environ["BIDAGENT_PLATFORM_LLM_BASE_URL"] = ""
os.environ["BIDAGENT_PLATFORM_LLM_MODEL"] = ""

from fastapi.testclient import TestClient  # noqa: E402

from app import drafts  # noqa: E402
from app.main import app  # noqa: E402
from bidagent.assetlib.store import init_db  # noqa: E402


def _docx_bytes() -> bytes:
    bio = io.BytesIO()
    doc = Document()
    doc.add_paragraph("采购文件测试")
    doc.save(bio)
    return bio.getvalue()


def _style_docx_bytes() -> bytes:
    bio = io.BytesIO()
    doc = Document()
    doc.add_paragraph("历史技术标书")
    doc.add_heading("对项目的理解", level=1)
    doc.add_paragraph("我方理解本项目的服务范围与工作要求，采用总述加展开的方式说明。")
    doc.add_heading("工作规划", level=1)
    doc.add_paragraph("我方按启动、实施、收尾三个阶段组织工作，并明确人员职责和交付节点。")
    doc.save(bio)
    return bio.getvalue()


def _asset_db_bytes() -> bytes:
    path = os.path.join(DATA_DIR, "assets-test.db")
    if not os.path.exists(path):
        init_db(path)
    with open(path, "rb") as f:
        return f.read()


def _asset_zip_bytes() -> bytes:
    bio = io.BytesIO()
    img = io.BytesIO()
    Image.new("RGB", (8, 8), (255, 255, 255)).save(img, format="PNG")
    with zipfile.ZipFile(bio, "w") as zf:
        zf.writestr("licenses/license.png", img.getvalue())
    return bio.getvalue()


def _wait_job(client, headers, job_id, timeout=30):
    deadline = time.time() + timeout
    while time.time() < deadline:
        j = client.get(f"/api/jobs/{job_id}", headers=headers).json()
        if j["status"] in ("completed", "failed"):
            return j
        time.sleep(0.1)
    raise AssertionError("任务超时")


class PlatformApiTest(unittest.TestCase):
    def test_auth_project_upload_model(self):
        with TestClient(app) as client:
            r = client.get("/api/health")
            self.assertEqual(r.status_code, 200)

            admin_login = client.post("/api/auth/login", json={
                "email": "admin@test.local", "password": "AdminPass123"})
            self.assertEqual(admin_login.status_code, 200, admin_login.text)
            admin_token = admin_login.json()["token"]
            ah = {"Authorization": f"Bearer {admin_token}"}

            inv = client.post("/api/admin/invites", headers=ah, json={"max_uses": 2, "note": "test"})
            self.assertEqual(inv.status_code, 200, inv.text)
            code = inv.json()["code"]

            reg = client.post("/api/auth/register", json={
                "email": "user@test.local", "password": "UserPass123", "name": "测试用户",
                "invite_code": code})
            self.assertEqual(reg.status_code, 200, reg.text)
            token = reg.json()["token"]
            uh = {"Authorization": f"Bearer {token}"}

            me = client.get("/api/me", headers=uh)
            self.assertEqual(me.status_code, 200)
            user_id = me.json()["user"]["id"]
            self.assertEqual(me.json()["user"]["quota_generations"], 5)

            providers = client.get("/api/model-providers", headers=uh)
            self.assertEqual(providers.status_code, 200)
            ids = [p["id"] for p in providers.json()["providers"]]
            self.assertIn("deepseek", ids)
            self.assertIn("kimi", ids)
            self.assertIn("glm", ids)
            self.assertIn("opencodego", ids)
            self.assertIn("custom", ids)

            st = client.post("/api/me/style/samples", headers=uh,
                             files={"file": ("history.docx", _style_docx_bytes(), "application/octet-stream")})
            self.assertEqual(st.status_code, 200, st.text)
            learned = client.post("/api/me/style/learn", headers=uh)
            self.assertEqual(learned.status_code, 200, learned.text)
            self.assertIn(learned.json()["profile"]["source"], ("deterministic", "llm"))
            self.assertEqual(len(learned.json()["samples"]), 1)
            cleared = client.delete("/api/me/style", headers=uh)
            self.assertEqual(cleared.status_code, 200)

            p = client.post("/api/projects", headers=uh, json={"name": "测试项目", "package": "LOT-001/2"})
            self.assertEqual(p.status_code, 200, p.text)
            pid = p.json()["id"]

            up = client.post(f"/api/projects/{pid}/files", headers=uh,
                             data={"kind": "procurement"},
                             files={"file": ("../../evil.docx", _docx_bytes(),
                                             "application/vnd.openxmlformats-officedocument.wordprocessingml.document")})
            self.assertEqual(up.status_code, 200, up.text)
            self.assertNotIn("..", up.json()["original_name"])

            bad = client.post(f"/api/projects/{pid}/files", headers=uh,
                              data={"kind": "asset_db"},
                              files={"file": ("bad.db", b"not a sqlite db", "application/octet-stream")})
            self.assertEqual(bad.status_code, 400)

            db_up = client.post(f"/api/projects/{pid}/files", headers=uh,
                                data={"kind": "asset_db"},
                                files={"file": ("assets.db", _asset_db_bytes(), "application/octet-stream")})
            self.assertEqual(db_up.status_code, 200, db_up.text)
            zip_up = client.post(f"/api/projects/{pid}/files", headers=uh,
                                 data={"kind": "asset_zip"},
                                 files={"file": ("assets.zip", _asset_zip_bytes(), "application/zip")})
            self.assertEqual(zip_up.status_code, 200, zip_up.text)
            self.assertEqual(zip_up.json()["extracted_files"], 1)

            out_dir = os.path.join(DATA_DIR, "projects", str(pid), "out")
            os.makedirs(out_dir, exist_ok=True)
            req = {
                "project": {"name": "测试项目", "procurement_no": "TEST-001",
                            "authorization_required": True},
                "package": {"lot_no": "LOT-001", "package_no": "2", "project_name": "测试项目"},
                "input_gaps": [],
            }
            with open(os.path.join(out_dir, "requirements.json"), "w", encoding="utf-8") as f:
                json.dump(req, f, ensure_ascii=False)

            r = client.post(f"/api/projects/{pid}/asset-audit", headers=uh)
            self.assertEqual(r.status_code, 200, r.text)
            audit_job = _wait_job(client, uh, r.json()["job_id"])
            self.assertEqual(audit_job["status"], "completed", audit_job.get("error"))
            self.assertIn("audit", audit_job["result"])
            self.assertTrue(audit_job["result"]["download_url"])
            audit_dl = client.get(audit_job["result"]["download_url"], headers=uh)
            self.assertEqual(audit_dl.status_code, 200)
            self.assertIn("资产库审计报告", audit_dl.content.decode("utf-8"))

            r = client.post(f"/api/projects/{pid}/fill-business", headers=uh)
            self.assertEqual(r.status_code, 200, r.text)
            biz_job = _wait_job(client, uh, r.json()["job_id"])
            self.assertEqual(biz_job["status"], "completed", biz_job.get("error"))
            self.assertIn("filled", biz_job["result"])
            self.assertTrue(biz_job["result"]["download_url"])
            self.assertTrue(biz_job["result"]["asset_root_used"])

            for kind, name in (("bid_business", "biz.docx"), ("bid_technical", "tech.docx")):
                r = client.post(f"/api/projects/{pid}/files", headers=uh, data={"kind": kind},
                                files={"file": (name, _docx_bytes(), "application/octet-stream")})
                self.assertEqual(r.status_code, 200, r.text)
            r = client.post(f"/api/projects/{pid}/check", headers=uh)
            self.assertEqual(r.status_code, 200, r.text)
            check_job = _wait_job(client, uh, r.json()["job_id"])
            self.assertEqual(check_job["status"], "completed", check_job.get("error"))
            self.assertTrue(check_job["result"]["summary"]["total_findings"] > 0)
            self.assertTrue(check_job["result"]["download_url"])
            check_dl = client.get(check_job["result"]["download_url"], headers=uh)
            self.assertEqual(check_dl.status_code, 200)

            fake_llm = {
                "narrative": {"2.3": ["初稿段落一", "初稿段落二"], "2.4": ["初稿工作规划"],
                              "2.5": ["初稿质量保证"], "2.6": ["初稿服务承诺"]},
                "clause_responses": [{"number": "2.1", "title": "日度监控辅助", "requirement": "要求",
                                      "response": "初稿逐条应答", "citations": ["2.1"]}],
                "scoring_responses": [{"item": "测试评分点", "response": "初稿评分应答", "citations": ["2.1"]}],
            }
            draft_id = drafts.create_from_llm_content(user_id, pid, "job-test", fake_llm)
            d = client.get(f"/api/projects/{pid}/draft", headers=uh).json()
            self.assertEqual(d["summary"]["total"], 6)
            item = d["items"][0]
            p = client.patch(f"/api/draft-items/{item['id']}", headers=uh,
                             json={"content": item["content"] + "\n\n人工修订", "status": "approved"})
            self.assertEqual(p.status_code, 200, p.text)
            self.assertEqual(p.json()["item"]["status"], "approved")
            all_done = client.post(f"/api/drafts/{draft_id}/approve-all", headers=uh).json()
            self.assertEqual(all_done["summary"]["approved"], 6)
            content = drafts.build_llm_content(all_done)
            self.assertTrue(content["manual_reviewed"])
            self.assertIn("人工修订", "\n".join(content["narrative"]["2.3"]))

            gen = client.post(f"/api/projects/{pid}/generate-technical", headers=uh)
            self.assertEqual(gen.status_code, 400)  # 缺技术规范书/资产库

            cfg = client.put("/api/me/model", headers=uh, json={
                "source": "user", "base_url": "http://127.0.0.1:9999/v1",
                "api_key": "sk-secret", "model": "mock", "temperature": 0.2, "max_tokens": 4096,
                "session_id": "ses_platform_test",
                "custom_headers": {"X-Tenant": "alpha", "X-Trace": "platform"}})
            self.assertEqual(cfg.status_code, 200, cfg.text)
            state = cfg.json()
            self.assertEqual(state["source"], "user")
            self.assertEqual(state["provider"], "custom")
            self.assertTrue(state["has_api_key"])
            self.assertNotIn("sk-secret", str(state))
            self.assertEqual(state["session_id"], "ses_platform_test")
            self.assertEqual(state["custom_headers"], {"X-Tenant": "alpha", "X-Trace": "platform"})
            from app import llm_config
            resolved = llm_config.resolve_llm_config(user_id)
            self.assertEqual(resolved.session_id, "ses_platform_test")
            self.assertEqual(resolved.custom_headers, {"X-Tenant": "alpha", "X-Trace": "platform"})

            bad_header = client.put("/api/me/model", headers=uh, json={
                "source": "user", "base_url": "http://127.0.0.1:9999/v1",
                "api_key": "sk-secret", "model": "mock",
                "custom_headers": {"X-Bad": "ok\r\nX-Injected: yes"}})
            self.assertEqual(bad_header.status_code, 400)

            back = client.put("/api/me/model", headers=uh, json={"source": "platform"})
            self.assertEqual(back.status_code, 200)
            self.assertEqual(back.json()["source"], "none")

            users = client.get("/api/admin/users", headers=ah)
            self.assertEqual(users.status_code, 200)
            uid = [u for u in users.json()["users"] if u["email"] == "user@test.local"][0]["id"]
            upd = client.patch(f"/api/admin/users/{uid}", headers=ah, json={"quota_generations": 7})
            self.assertEqual(upd.status_code, 200)
            self.assertEqual(upd.json()["quota_generations"], 7)

            bad_token = client.get("/api/me", headers={"Authorization": "Bearer invalid"})
            self.assertEqual(bad_token.status_code, 401)

    def test_platform_env_custom_headers_and_session(self):
        from app import llm_config, settings
        keys = (
            "BIDAGENT_PLATFORM_LLM_BASE_URL", "BIDAGENT_PLATFORM_LLM_MODEL",
            "BIDAGENT_PLATFORM_LLM_API_KEY", "BIDAGENT_PLATFORM_LLM_SESSION_ID",
            "BIDAGENT_PLATFORM_LLM_CUSTOM_HEADERS",
        )
        old = {k: os.environ.get(k) for k in keys}
        try:
            os.environ["BIDAGENT_PLATFORM_LLM_BASE_URL"] = "https://opencode.ai/inference/go/openai/v1"
            os.environ["BIDAGENT_PLATFORM_LLM_MODEL"] = "glm-5.4"
            os.environ["BIDAGENT_PLATFORM_LLM_API_KEY"] = "oc_sk_test"
            os.environ["BIDAGENT_PLATFORM_LLM_SESSION_ID"] = "ses_platform_env"
            os.environ["BIDAGENT_PLATFORM_LLM_CUSTOM_HEADERS"] = json.dumps({"X-Tenant": "platform-env"})
            cfg = settings.platform_llm_config()
            self.assertEqual(cfg.endpoint(), "https://opencode.ai/inference/go/openai/v1/chat/completions")
            self.assertEqual(cfg.session_id, "ses_platform_env")
            self.assertEqual(cfg.custom_headers, {"X-Tenant": "platform-env"})
            state = llm_config.model_state(999999)
            self.assertEqual(state["source"], "platform")
            self.assertEqual(state["session_id"], "ses_platform_env")
            self.assertTrue(state["has_custom_headers"])
            self.assertEqual(state["custom_headers"], {})

            os.environ["BIDAGENT_PLATFORM_LLM_CUSTOM_HEADERS"] = "not-json"
            with self.assertRaises(ValueError):
                settings.platform_llm_config()
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


def tearDownModule():
    shutil.rmtree(DATA_DIR, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
