# -*- coding: utf-8 -*-
import tempfile
import unittest
from pathlib import Path

from docx import Document

from bidagent.tech_narrative import (
    commitment_blocks,
    understanding_blocks,
    planning_blocks,
)
from bidagent.tech_spec import load_technical_spec, section_text, summary

ROOT = Path(__file__).resolve().parents[1]
TMP_ROOT = ROOT / ".test-tmp"
TMP_ROOT.mkdir(exist_ok=True)


class TechnicalSpecTest(unittest.TestCase):
    def test_parse_spec_and_narrative(self):
        with tempfile.TemporaryDirectory(dir=str(TMP_ROOT)) as td:
            path = Path(td) / "spec.docx"
            doc = Document()
            doc.add_paragraph("示例技术规范书")
            doc.add_heading("1 概述", level=1)
            doc.add_heading("1.1 项目概要", level=2)
            doc.add_paragraph("本项目用于测试技术规范书解析。")
            doc.add_heading("2 工作内容和技术要求", level=1)
            doc.add_heading("2.1 日度监控辅助", level=2)
            doc.add_paragraph("按日跟踪异常，发现时限不大于1工作日。")
            doc.add_heading("3 质量要求", level=1)
            doc.add_heading("3.1 交付成果", level=2)
            doc.add_paragraph("（1）通用成果包括工作计划和人员职责表。")
            doc.add_heading("4 管理要求", level=1)
            doc.add_heading("4.1 项目组织机构", level=2)
            doc.add_paragraph("服务方应配备项目负责人及业务协调人员。")
            doc.add_heading("4.4 项目进度管理", level=2)
            doc.add_paragraph("项目启动阶段提交工作计划，实施阶段按日、周、月开展，收尾提交年度总结及资料移交清单。")
            doc.add_heading("4.5 保密要求", level=2)
            doc.add_paragraph("服务方应按保密要求处理业务数据，结束后完成资料移交及账号权限交接。")
            doc.save(str(path))

            spec = load_technical_spec(str(path))
            self.assertEqual(summary(spec)["section_count"], 10)
            self.assertIn("不大于1工作日", section_text(spec, "2.1"))
            self.assertIn("4.5", [s["number"] for s in spec["sections"]])

            req = {"package": {"project_name": "示例项目"}, "project": {}}
            u = "".join(str(b[1]) for b in understanding_blocks(spec, req, {}) if b[0] in ("p", "p_bold"))
            self.assertIn("按日跟踪异常", u)
            self.assertIn("项目背景与目标", u)
            p = str(planning_blocks(spec, req, {}))
            self.assertIn("日度监控辅助", p)
            self.assertIn("阶段划分与主要工作", p)
            c = str(commitment_blocks(spec, req, {}))
            self.assertIn("不大于1工作日", c)


if __name__ == "__main__":
    unittest.main()
