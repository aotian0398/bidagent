# -*- coding: utf-8 -*-
import os
import tempfile
import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

TMP_ROOT = ROOT / ".test-tmp"
TMP_ROOT.mkdir(exist_ok=True)


def _tempdir():
    return tempfile.TemporaryDirectory(dir=str(TMP_ROOT))

from bidagent.assetlib.excel import read_workbook, write_workbook  # noqa: E402
from bidagent.assetlib.store import audit, evidence_missing, import_excel  # noqa: E402
from bidagent.checker import _check_assets  # noqa: E402
from bidagent.docx_io import Block, DocModel, TableData  # noqa: E402


def sample_data(evidence_status="待核", element="待核"):
    return {
        "主体信息": [{"单位名称": "测试公司", "统一社会信用代码": "X", "法定代表人": "张三",
                       "注册地址": "示例市", "注册资金（万元）": "100", "联系人": "李四",
                       "电话": "021", "邮箱": "a@b.c", "备注": ""}],
        "资质证照": [{"记录编号": "L001", "单位名称": "测试公司", "证照名称": "营业执照",
                       "证书编号": "", "发证机关": "", "有效期至": "", "覆盖范围": "",
                       "证照文件": "", "状态": "待核", "备注": ""}],
        "业绩": [{"项目编号": "P001", "项目名称": "项目A", "项目法人/服务对象": "客户",
                   "项目规模（万元）": "100", "服务范围": "咨询", "服务开始": "2024.1",
                   "服务结束": "2024.12", "项目进度": "已完成", "建设单位联系人": "王五",
                   "联系电话": "", "来源文件": "测试", "备注": ""}],
        "业绩证据": [{"项目编号": "P001", "项目名称": "项目A", "合同文件": "contract.pdf" if evidence_status == "有" else "",
                       "合同状态": evidence_status, "发票文件": "invoice.pdf" if evidence_status == "有" else "",
                       "发票状态": evidence_status, "验真文件": "verify.pdf" if evidence_status == "有" else "",
                       "验真状态": evidence_status, "验收/评价文件": "", "验收状态": "待核",
                       "要素齐全": element, "核对人": "", "备注": ""}],
        "人员": [{"人员编号": "R001", "姓名": "张三", "性别": "男", "年龄": "40",
                   "学历": "本科", "参加工作时间": "2005年", "工作年限": "20", "职称": "工程师",
                   "职务/岗位": "项目经理", "社保/劳动关系": "待核", "可投入档期": "",
                   "简历文件": "", "来源文件": "测试", "备注": ""}],
        "人员证书": [{"记录编号": "C001", "人员姓名": "张三", "证书名称": "工程师", "级别": "中级",
                       "证书编号": "Z001", "专业": "计算机", "发证机关": "", "有效期至": "",
                       "证书文件": "", "状态": "有效", "备注": ""}],
        "模板库": [],
    }


class AssetRoundTripTest(unittest.TestCase):
    def test_template_roundtrip_and_audit(self):
        with _tempdir() as td:
            xlsx = os.path.join(td, "assets.xlsx")
            db = os.path.join(td, "assets.db")
            write_workbook(xlsx, sample_data(evidence_status="待核", element="待核"))
            wb_data, warnings = read_workbook(xlsx)
            self.assertEqual(wb_data["业绩"][0]["项目名称"], "项目A")
            self.assertEqual(warnings, [])

            res = import_excel(xlsx, db)
            self.assertEqual(res["counts"]["projects"], 1)
            a = audit(db)
            self.assertEqual(a["project_evidence"]["complete"], 0)
            self.assertEqual(a["personnel"]["with_cert"], 1)

            # 三件套齐全后应通过
            write_workbook(xlsx, sample_data(evidence_status="有", element="是"))
            import_excel(xlsx, db)
            self.assertEqual(audit(db)["project_evidence"]["complete"], 1)


class EvidenceTest(unittest.TestCase):
    def test_evidence_missing(self):
        self.assertIn("合同（待核）", evidence_missing({"contract_status": "待核", "invoice_status": "待核",
                                                     "verify_status": "待核", "elements_complete": "待核"}))
        self.assertEqual(evidence_missing({"contract_status": "有", "contract_file": "c.pdf",
                                          "invoice_status": "有", "invoice_file": "i.pdf",
                                          "verify_status": "有", "verify_file": "v.pdf",
                                          "elements_complete": "是"}), [])


class AssetCheckTest(unittest.TestCase):
    def test_asset_finding(self):
        with _tempdir() as td:
            xlsx = os.path.join(td, "assets.xlsx")
            db = os.path.join(td, "assets.db")
            write_workbook(xlsx, sample_data(evidence_status="待核", element="待核"))
            import_excel(xlsx, db)

            doc = DocModel(path="商务.docx", blocks=[Block(kind="table", table=TableData(rows=[
                ["项目法人 / （服务对象单位名称）", "项目名称", "项目规模 / （万元）"],
                ["客户", "项目A", "100"],
            ]))])
            findings = _check_assets(doc, None, db)
            self.assertTrue(any(f["title"] == "业绩证据三件套在资产库中仍为待核" for f in findings))


if __name__ == "__main__":
    unittest.main()
