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

from bidagent.bizfill import fill_business  # noqa: E402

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


class BusinessFillTest(unittest.TestCase):
    @unittest.skipUnless((DEMO / "requirements.json").exists() and (ROOT / "assets" / "assets.db").exists(),
                         "缺样例 requirements/assets")
    def test_fill_business(self):
        req = json.loads((DEMO / "requirements.json").read_text(encoding="utf-8"))
        with _tempdir() as td:
            res = fill_business(req, str(ROOT / "assets" / "assets.db"), td, date_str="2026年12月05日")
            self.assertTrue(os.path.exists(res["output_docx"]))
            doc = Document(res["output_docx"])
            text = "\n".join(p.text for p in doc.paragraphs)
            for t in doc.tables:
                for r in t.rows:
                    for c in r.cells:
                        text += "\n" + c.text
            self.assertIn("响应文件", text)
            self.assertIn("商务偏差表", text)
            self.assertIn("同类服务业绩", text)
            self.assertIn("2026年12月05日", text)
            self.assertGreaterEqual(res["filled"]["projects"], 1)
            self.assertTrue(res["placeholders"])

    @unittest.skipUnless((DEMO / "requirements.json").exists() and (ROOT / "assets" / "assets.db").exists(),
                         "缺样例 requirements/assets")
    def test_asset_images_embedded(self):
        req = json.loads((DEMO / "requirements.json").read_text(encoding="utf-8"))
        with _tempdir() as td:
            asset_dir = os.path.join(td, "assets")
            os.makedirs(asset_dir)
            names = ["营业执照.png", "信用中国.png", "2023年审计报告.png", "绿电证书.png"]
            for n in names:
                Image.new("RGB", (300, 400), (240, 245, 250)).save(os.path.join(asset_dir, n))
            out = os.path.join(td, "business")
            res = fill_business(req, str(ROOT / "assets" / "assets.db"), out, asset_root=asset_dir)
            inserted = [os.path.basename(x["file"]) for x in res["inserted_images"]]
            for n in names:
                self.assertIn(n, inserted)
            self.assertNotIn("4.4 企业法人营业执照扫描件", res["placeholders"])
            self.assertNotIn("4.6.2 信用中国查询截图", res["placeholders"])


if __name__ == "__main__":
    unittest.main()
