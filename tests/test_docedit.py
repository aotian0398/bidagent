# -*- coding: utf-8 -*-
import io
import os
import tempfile
import unittest

from docx import Document
from docx.shared import Cm
from PIL import Image

from bidagent.docedit import EditorBlock, ImageData, export_document, load_document


class DocEditTest(unittest.TestCase):
    def test_load_modify_insert_export(self):
        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, "src.docx")
            out = os.path.join(td, "out.docx")
            img = io.BytesIO()
            Image.new("RGB", (200, 100), "red").save(img, format="PNG")
            img.seek(0)
            d = Document()
            d.sections[0].header.paragraphs[0].text = "页眉保留"
            d.add_heading("第一章 测试", level=1)
            d.add_paragraph("原文段落内容")
            d.add_picture(img, width=Cm(5))
            t = d.add_table(rows=2, cols=2)
            t.cell(0, 0).text = "A"
            t.cell(0, 1).text = "B"
            t.cell(1, 0).text = "1"
            t.cell(1, 1).text = "2"
            d.save(src)

            model = load_document(src)
            self.assertEqual([b.kind for b in model.blocks], ["heading", "paragraph", "paragraph", "table"])
            para = next(b for b in model.blocks if b.text == "原文段落内容")
            para.text = "修改后的段落"
            table = next(b for b in model.blocks if b.kind == "table")
            table.rows[1][1] = "22"

            new_para = EditorBlock(id=900, kind="paragraph", text="新增段落")
            new_img = io.BytesIO()
            Image.new("RGB", (100, 80), "blue").save(new_img, format="PNG")
            new_image = EditorBlock(id=901, kind="image",
                                    images=[ImageData(new_img.getvalue(), ".png", 6.0, 4.8, 100, 80)])
            export_document(src, model.blocks + [new_para, new_image], out)

            m2 = load_document(out)
            texts = [b.text for b in m2.blocks if b.text]
            self.assertIn("修改后的段落", texts)
            self.assertIn("新增段落", texts)
            self.assertIn(["A", "B"], [b.rows[0] for b in m2.blocks if b.kind == "table"])
            self.assertIn(["1", "22"], [b.rows[1] for b in m2.blocks if b.kind == "table"])
            self.assertEqual(sum(len(b.images) for b in m2.blocks), 2)
            self.assertEqual(Document(out).sections[0].header.paragraphs[0].text, "页眉保留")


if __name__ == "__main__":
    unittest.main()
