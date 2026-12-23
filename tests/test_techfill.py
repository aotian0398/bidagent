# -*- coding: utf-8 -*-
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from docx import Document
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from bidagent.techfill import fill_technical  # noqa: E402

TMP_ROOT = ROOT / ".test-tmp"
TMP_ROOT.mkdir(exist_ok=True)


def _find_demo() -> Path:
    env = os.environ.get("BIDAGENT_SAMPLE_DIR")
    if env:
        return Path(env)
    out = ROOT / "out"
    if out.exists():
        found = sorted(p.parent for p in out.glob("*/requirements.json"))
        if found:
            return found[0]
    return ROOT / "out" / "sample-package"


DEMO = _find_demo()


def _tempdir():
    return tempfile.TemporaryDirectory(dir=str(TMP_ROOT))


class TechnicalFillTest(unittest.TestCase):
    @unittest.skipUnless((DEMO / "requirements.json").exists() and (ROOT / "assets" / "assets.db").exists(),
                         "缺样例 requirements/assets")
    def test_fill_technical(self):
        req = json.loads((DEMO / "requirements.json").read_text(encoding="utf-8"))
        if not req.get("technical_spec"):
            req["technical_spec"] = {
                "source": "fake.docx", "title": "示例技术规范书", "cover": [], "toc": [],
                "tables": [], "converted": False, "text": "示例",
                "sections": [
                    {"number": "1.1", "title": "项目概要", "level": 2,
                     "paragraphs": ["示例项目概要。"], "tables": []},
                    {"number": "2", "title": "工作内容和技术要求", "level": 1,
                     "paragraphs": [], "tables": []},
                    {"number": "2.1", "title": "日度监控辅助", "level": 2,
                     "paragraphs": ["按日跟踪异常，发现时限不大于1工作日。"], "tables": []},
                    {"number": "3.2", "title": "验收要求", "level": 2,
                     "paragraphs": ["按合同及成果清单验收。"], "tables": []},
                    {"number": "3.3", "title": "成果审核与整改", "level": 2,
                     "paragraphs": ["提交成果前核对统计口径。"], "tables": []},
                    {"number": "4.1", "title": "项目组织机构", "level": 2,
                     "paragraphs": ["服务方应配备项目负责人及业务协调人员。"], "tables": []},
                    {"number": "4.4", "title": "项目进度管理", "level": 2,
                     "paragraphs": ["项目启动阶段提交工作计划。"], "tables": []},
                    {"number": "4.5", "title": "保密要求", "level": 2,
                     "paragraphs": ["按保密要求处理业务数据。"], "tables": []},
                ],
            }
        with _tempdir() as td:
            assets = os.path.join(td, "assets")
            os.makedirs(assets)
            for n in ["发明专利证书.png", "绩效评价.png"]:
                Image.new("RGB", (300, 400), (240, 245, 250)).save(os.path.join(assets, n))
            res = fill_technical(req, str(ROOT / "assets" / "assets.db"), td,
                                 date_str="2026年12月05日", asset_root=assets)
            self.assertTrue(os.path.exists(res["output_docx"]))
            self.assertGreaterEqual(res["filled"]["personnel"], 10)
            self.assertGreaterEqual(res["filled"]["experiences"], 1)
            self.assertGreaterEqual(len(res["inserted_images"]), 2)
            doc = Document(res["output_docx"])
            text = "\n".join(p.text for p in doc.paragraphs)
            for t in doc.tables:
                for r in t.rows:
                    for c in r.cells:
                        text += "\n" + c.text
            self.assertIn("技术偏差表", text)
            self.assertIn("项目团队", text)
            self.assertIn("项目负责人", text)
            self.assertTrue(res["filled"]["technical_spec"])
            self.assertFalse(any("2.3 对项目的理解" in x for x in res["placeholders"]))


if __name__ == "__main__":
    unittest.main()
