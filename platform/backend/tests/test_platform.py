# -*- coding: utf-8 -*-
import io
import os
import shutil
import tempfile
import unittest

from cryptography.fernet import Fernet
from docx import Document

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
                "api_key": "sk-secret", "model": "mock", "temperature": 0.2, "max_tokens": 4096})
            self.assertEqual(cfg.status_code, 200, cfg.text)
            state = cfg.json()
            self.assertEqual(state["source"], "user")
            self.assertTrue(state["has_api_key"])
            self.assertNotIn("sk-secret", str(state))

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


def tearDownModule():
    shutil.rmtree(DATA_DIR, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
