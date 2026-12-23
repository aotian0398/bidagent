# -*- coding: utf-8 -*-
import os
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from bidagent.asset_search import AssetFinder, _get_ocr_engine


def _font(size: int = 44):
    for p in (r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\simhei.ttf"):
        try:
            return ImageFont.truetype(p, size)
        except Exception:
            pass
    return ImageFont.load_default()


class AssetSearchTest(unittest.TestCase):
    def test_vision_fallback_for_blank_image(self):
        with tempfile.TemporaryDirectory() as td:
            Image.new("RGB", (300, 180), "white").save(os.path.join(td, "a.png"))
            calls = []

            def fake_vision(path):
                calls.append(Path(path).name)
                return {"description": "2024年度审计报告", "kind": "审计报告",
                        "suggested_section": "4.7 财务状况"}

            finder = AssetFinder(td, vision_fn=fake_vision)
            got = finder.find_images(["审计报告"])
            self.assertEqual([p.name for p in got], ["a.png"])
            self.assertEqual(calls, ["a.png"])
            stats = finder.stats()
            self.assertEqual(stats["images"], 1)
            self.assertEqual(stats["vision_used"], 1)

    def test_filename_match_without_vision(self):
        with tempfile.TemporaryDirectory() as td:
            Image.new("RGB", (80, 50), "white").save(os.path.join(td, "营业执照.png"))
            got = AssetFinder(td, use_ocr=False).find_images(["营业执照"])
            self.assertEqual([p.name for p in got], ["营业执照.png"])

    @unittest.skipUnless(_get_ocr_engine() is not None, "未安装 RapidOCR")
    def test_ocr_content_match(self):
        with tempfile.TemporaryDirectory() as td:
            img = Image.new("RGB", (640, 200), "white")
            d = ImageDraw.Draw(img)
            d.text((30, 60), "营业执照 副本", fill="black", font=_font(48))
            img.save(os.path.join(td, "a.png"))
            finder = AssetFinder(td)
            got = finder.find_images(["营业执照"])
            self.assertEqual([p.name for p in got], ["a.png"])
            self.assertTrue(finder.analysis(os.path.join(td, "a.png"))["ocr_used"])


if __name__ == "__main__":
    unittest.main()
