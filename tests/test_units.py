# -*- coding: utf-8 -*-
"""最小单元测试：不依赖真实大文件，验证关键判定逻辑。"""
import json
import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from bidagent.checker import _check_deviation, _check_finance, _amount_num  # noqa: E402
from bidagent.docx_io import Block, DocModel, TableData  # noqa: E402
from bidagent.requirements import _parse_score_range  # noqa: E402


def doc_with_table(rows):
    return DocModel(path="商务.docx", blocks=[Block(kind="table", table=TableData(rows=rows))])


class ScoreRangeTest(unittest.TestCase):
    def test_negative(self):
        self.assertEqual(_parse_score_range("不良行为处理情况通报（-30-0分）"), (-30.0, 0.0))

    def test_range(self):
        self.assertEqual(_parse_score_range("项目团队（12-20分）"), (12.0, 20.0))

    def test_single(self):
        self.assertEqual(_parse_score_range("（0分）"), (0.0, 0.0))


class FinanceTest(unittest.TestCase):
    def test_negative_revenue_and_equal_profit(self):
        rows = [
            ["年份 / 财务指标", "2024", "2025", "平均"],
            ["1", "注册资本金", "1500", "1500", "1500"],
            ["2", "负债总额", "381", "340", "354"],
            ["2", "资产总额", "1655", "1535", "1656"],
            ["2", "资产负债率＝负债总额÷资产总额×100％", "23.02%", "22.15%", "21.37%"],
            ["3", "流动资产", "1560", "1495", "1577"],
            ["3", "流动负债", "381", "339", "370"],
            ["3", "流动比率＝流动资产/流动负债", "409.45%", "441.00%", "426.31%"],
            ["3", "速动比率=（流动资产-存货）÷流动负债", "406.82%", "438.76%", "424.25%"],
            ["4", "营业利润", "-146", "-90", "-11"],
            ["4", "营业收入净额", "-114", "-79", "14"],
            ["4", "营业利润率＝营业利润÷营业收入净额×100％", "128.07%", "113.92%", "-76.74%"],
            ["5", "净利润", "-114", "-79", "14"],
            ["5", "平均所有者权益=（年初所有者权益合计＋年末所有者权益合计）÷2", "1332", "1234", "1279"],
            ["5", "净资产收益率＝净利润÷平均所有者权益×100％", "-8.56%", "-6.40%", "1.12%"],
        ]
        findings = _check_finance(doc_with_table(rows))
        titles = [x["title"] for x in findings]
        self.assertTrue(any("营业收入出现负值" in t for t in titles))
        self.assertTrue(any("净利润与营业收入净额" in t for t in titles))
        # 平均列不应导致比率误报
        self.assertFalse(any("比率与表内数据不符" in t for t in titles))


class DeviationTest(unittest.TestCase):
    def test_modified_header_and_placeholder(self):
        rules = json.loads((ROOT / "rules" / "rules.json").read_text(encoding="utf-8"))
        rows = [
            ["序号", "应答文件条目号", "应答文件条款", "应答文件条款", "偏差说明"],
            ["", "所有条目", "所有条目", "所有条目", "无偏差"],
            ["", "", "", "", ""],
        ]
        findings = _check_deviation({}, rules, doc_with_table(rows), "技术")
        titles = [x["title"] for x in findings]
        self.assertTrue(any("表头" in t for t in titles))
        self.assertTrue(any("占位符" in t for t in titles))


class AmountTest(unittest.TestCase):
    def test_units(self):
        self.assertEqual(_amount_num("180万"), 180.0)
        self.assertEqual(_amount_num("31.5"), 31.5)
        self.assertEqual(_amount_num("60万元"), 60.0)


if __name__ == "__main__":
    unittest.main()
