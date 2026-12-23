# -*- coding: utf-8 -*-
import unittest

from bidagent import chartgen, editor_ai


class EditorAiTest(unittest.TestCase):
    def test_parse_table_json_and_markdown(self):
        h, rows = editor_ai.parse_table_response(
            '{"headers":["序号","要求"],"rows":[["1","满足"]]}')
        self.assertEqual(h, ["序号", "要求"])
        self.assertEqual(rows, [["1", "满足"]])
        h2, rows2 = editor_ai.parse_table_response("| 序号 | 要求 |\n|---|---|\n| 1 | 满足 |")
        self.assertEqual(h2, ["序号", "要求"])
        self.assertEqual(rows2, [["1", "满足"]])

    def test_prompt_contains_mode_and_requirement(self):
        msgs = editor_ai.build_text_messages("expand", "原文内容", "突出质量保证")
        text = "\n".join(str(m.get("content", "")) for m in msgs)
        self.assertIn("扩写", text)
        self.assertIn("突出质量保证", text)
        self.assertIn("原文内容", text)

    def test_chart_and_text_card_output_png(self):
        labels, vals = chartgen.parse_series("甲,10\n乙,20")
        self.assertEqual(labels, ["甲", "乙"])
        self.assertEqual(vals, [10.0, 20.0])
        for chart in ("柱状图", "折线图", "饼图"):
            data = chartgen.chart_image(chart, labels, vals, "测试图表")
            self.assertTrue(data.startswith(b"\x89PNG"))
        card = chartgen.text_card_image("文字生图示意图")
        self.assertTrue(card.startswith(b"\x89PNG"))


if __name__ == "__main__":
    unittest.main()
