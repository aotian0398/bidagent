# -*- coding: utf-8 -*-
"""资产库表结构：Excel 表头、SQLite 表、字段映射与数据验证。

Excel 是团队维护入口；SQLite 是程序查询副本（每次 import 重建）。
"""

VERSION = "0.2"

# sheet 顺序
SHEET_ORDER = [
    "说明", "主体信息", "单位负责人", "股东信息", "财务数据", "资质证照",
    "业绩", "业绩证据", "人员", "人员证书", "人员经历", "模板库",
]

# 每个 sheet：中文表头 -> SQLite 字段
FIELD_MAP: dict[str, dict[str, str]] = {
    "主体信息": {
        "单位名称": "name",
        "统一社会信用代码": "credit_code",
        "法定代表人": "legal_rep",
        "注册地址": "address",
        "注册资金（万元）": "reg_capital",
        "联系人": "contact",
        "电话": "phone",
        "邮箱": "email",
        "成立时间": "established",
        "批准部门": "approval_authority",
        "批准文号": "approval_no",
        "单位性质": "entity_type",
        "开户银行及账号": "bank_account",
        "经营范围": "business_scope",
        "网址": "website",
        "员工总数": "employee_total",
        "技术人员数": "technical_count",
        "高级工程师": "senior_engineer",
        "工程师": "engineer",
        "助理工程师": "assistant_engineer",
        "技术员": "technician",
        "企业资质等级": "qualification_level",
        "单位概况": "profile",
        "备注": "notes",
    },
    "单位负责人": {
        "姓名": "name",
        "职务及职称": "title",
        "年龄": "age",
        "专业": "major",
        "备注": "notes",
    },
    "股东信息": {
        "股东名称": "name",
        "出资金额（万元）": "amount",
        "出资比例": "ratio",
        "备注": "notes",
    },
    "财务数据": {
        "年度": "year",
        "注册资本金（万元）": "reg_capital",
        "负债总额（万元）": "total_liabilities",
        "资产总额（万元）": "total_assets",
        "资产负债率": "debt_ratio",
        "流动资产（万元）": "current_assets",
        "流动负债（万元）": "current_liabilities",
        "流动比率": "current_ratio",
        "速动比率": "quick_ratio",
        "营业利润（万元）": "operating_profit",
        "营业收入净额（万元）": "revenue",
        "营业利润率": "operating_margin",
        "净利润（万元）": "net_profit",
        "平均所有者权益（万元）": "avg_equity",
        "净资产收益率": "roe",
        "备注": "notes",
    },
    "资质证照": {
        "记录编号": "record_id",
        "单位名称": "entity_name",
        "证照名称": "license_name",
        "证书编号": "cert_no",
        "发证机关": "authority",
        "有效期至": "valid_to",
        "覆盖范围": "scope",
        "证照文件": "file",
        "状态": "status",
        "备注": "notes",
    },
    "业绩": {
        "项目编号": "project_id",
        "项目名称": "name",
        "项目法人/服务对象": "client",
        "项目规模（万元）": "amount",
        "服务范围": "scope",
        "服务开始": "start_date",
        "服务结束": "end_date",
        "项目进度": "progress",
        "服务人员人数（高峰/平均）": "staffing",
        "建设单位联系人": "contact",
        "联系电话": "phone",
        "来源文件": "source",
        "备注": "notes",
    },
    "业绩证据": {
        "项目编号": "project_id",
        "项目名称": "name",
        "合同文件": "contract_file",
        "合同状态": "contract_status",
        "发票文件": "invoice_file",
        "发票状态": "invoice_status",
        "验真文件": "verify_file",
        "验真状态": "verify_status",
        "验收/评价文件": "acceptance_file",
        "验收状态": "acceptance_status",
        "要素齐全": "elements_complete",
        "核对人": "reviewer",
        "备注": "notes",
    },
    "人员": {
        "人员编号": "person_id",
        "姓名": "name",
        "性别": "gender",
        "年龄": "age",
        "学历": "education",
        "参加工作时间": "work_start",
        "工作年限": "work_years",
        "职称": "title",
        "职务/岗位": "role",
        "社保/劳动关系": "social_insurance",
        "可投入档期": "availability",
        "简历文件": "resume_file",
        "来源文件": "source",
        "备注": "notes",
    },
    "人员证书": {
        "记录编号": "record_id",
        "人员姓名": "person_name",
        "证书名称": "cert_name",
        "级别": "level",
        "证书编号": "cert_no",
        "专业": "major",
        "发证机关": "issuer",
        "有效期至": "valid_to",
        "证书文件": "file",
        "状态": "status",
        "备注": "notes",
    },
    "人员经历": {
        "人员姓名": "person_name",
        "项目名称": "project_name",
        "项目规模": "project_scale",
        "项目起止时间": "period",
        "担任职务": "role",
        "获奖情况": "award",
        "备注": "notes",
    },
    "模板库": {
        "记录编号": "record_id",
        "模板名称": "name",
        "类型": "type",
        "适用采购条款": "applicable_clause",
        "文件路径": "file",
        "更新日期": "updated_at",
        "状态": "status",
        "备注": "notes",
    },
}

TABLE_MAP = {
    "主体信息": "entities",
    "单位负责人": "entity_leaders",
    "股东信息": "shareholders",
    "财务数据": "finance",
    "资质证照": "licenses",
    "业绩": "projects",
    "业绩证据": "project_evidence",
    "人员": "personnel",
    "人员证书": "personnel_certs",
    "人员经历": "personnel_experiences",
    "模板库": "templates",
}

# 列宽（字符）
WIDTHS = {
    "主体信息": [22, 24, 14, 36, 14, 12, 16, 24, 12, 24, 14, 14, 30, 50, 28, 10, 12, 10, 8, 10, 8, 12, 60, 24],
    "单位负责人": [12, 24, 8, 12, 24],
    "股东信息": [22, 16, 12, 24],
    "财务数据": [8, 14, 14, 14, 12, 16, 16, 12, 12, 14, 16, 12, 14, 18, 14, 24],
    "资质证照": [12, 22, 28, 24, 24, 14, 30, 32, 12, 28],
    "业绩": [12, 42, 26, 14, 22, 12, 12, 12, 18, 16, 18, 26, 28],
    "业绩证据": [12, 42, 34, 12, 34, 12, 34, 12, 34, 12, 12, 14, 28],
    "人员": [12, 12, 8, 8, 10, 14, 10, 14, 16, 16, 18, 30, 26, 26],
    "人员证书": [12, 12, 24, 12, 24, 18, 24, 14, 30, 10, 24],
    "人员经历": [12, 42, 14, 18, 16, 18, 24],
    "模板库": [12, 30, 16, 30, 32, 14, 10, 26],
}

# 状态类字段的可选值（用于 Excel 下拉）
VALIDATIONS = {
    "资质证照": {"状态": ["有效", "过期", "待核"]},
    "业绩": {"项目进度": ["已完成", "实施中", "未开始", "待核"]},
    "业绩证据": {
        "合同状态": ["有", "无", "待核"],
        "发票状态": ["有", "无", "待核"],
        "验真状态": ["有", "无", "待核"],
        "验收状态": ["有", "无", "待核"],
        "要素齐全": ["是", "否", "待核"],
    },
    "人员": {"社保/劳动关系": ["有", "无", "待核", "不适用"]},
    "人员证书": {"状态": ["有效", "过期", "待核"]},
    "模板库": {"状态": ["可用", "停用", "待核"]},
}

# 文本列（保持前导零）
TEXT_COLUMNS = {
    "主体信息": ["统一社会信用代码", "电话", "邮箱", "开户银行及账号", "网址", "成立时间"],
    "单位负责人": ["年龄"],
    "股东信息": ["出资金额（万元）", "出资比例"],
    "财务数据": ["年度"],
    "资质证照": ["记录编号", "证书编号", "有效期至"],
    "业绩": ["项目编号", "服务开始", "服务结束", "联系电话"],
    "业绩证据": ["项目编号"],
    "人员": ["人员编号", "参加工作时间", "工作年限"],
    "人员证书": ["记录编号", "证书编号", "有效期至"],
    "模板库": ["记录编号", "更新日期"],
}

# 需要去重的键（import 时检查）
UNIQUE_KEYS = {
    "业绩": "项目编号",
    "业绩证据": "项目编号",
    "人员": "人员编号",
    "资质证照": "记录编号",
    "人员证书": "记录编号",
    "模板库": "记录编号",
}

# 说明页
INSTRUCTIONS = [
    ("用途", "投标团队内部资产库：主体/负责人/股东/财务、证照、业绩及证据、人员及证书、模板。Excel 负责维护，SQLite 供检查器和商务文件填充使用。"),
    ("维护方式", "直接在 Excel 中增删改；每次改完执行 assets import，重建 SQLite。不要改表头；新增列会被忽略。"),
    ("编号", "记录编号/项目编号/人员编号/证书编号建议使用稳定编号，如 L001、P001、R001、C001。"),
    ("状态字段", "证据与证书统一使用“有/无/待核”“有效/过期/待核”“是/否/待核”；不确定就写“待核”，不要留空。"),
    ("业绩证据", "三件套=合同、发票、发票验真；三项“有”且文件路径非空，才视为证据齐全。要素齐全=能否体现专用资格和评分要素（含项目规模）。"),
    ("人员经历", "一个人可多行；用于技术标的人员简历表。项目规模、起止时间、担任职务、获奖情况尽量按合同/验收材料填写。"),
    ("财务数据", "按年度填一行；比率字段可填，程序会按数值展示；请以审计报告为准，不要沿用有疑问的旧数。"),
    ("能力边界", "本库不替代原件；扫描件仍需人工核验。不得把“待核”改成“有”而没有文件。"),
    ("常用命令", "python -m bidagent.cli assets init --dir assets\npython -m bidagent.cli assets import --excel assets/资产库.xlsx --db assets/assets.db\npython -m bidagent.cli assets audit --db assets/assets.db"),
    ("初始数据", "示例数据：资产库.xlsx 的主体/业绩/人员可从历史标书抽取；证据与证书状态默认“待核”，需按原件补齐。"),
]
