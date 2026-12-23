# -*- coding: utf-8 -*-
"""命令行入口。

用法（在 bid-agent 目录下）：
  python -m bidagent.cli parse  --procurement 采购文件.docx --package LOT-001/2
  python -m bidagent.cli check  --requirements out/xx/requirements.json --biz 商务.docx --tech 技术.docx
  python -m bidagent.cli run    --procurement 采购文件.docx --announcement 采购公告.docx \
                               --package LOT-001/2 --tech-spec 技术规范书.docx \
                               --biz 商务.docx --tech 技术.docx --out out/xx
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from .checker import run_checks
from .requirements import extract_requirements, save_json
from .report import findings_to_docx, findings_to_md, requirements_to_md
from .assetlib.excel import write_workbook
from .assetlib.seed import build_seed_data
from .assetlib.store import audit as audit_assets
from .assetlib.store import import_excel, init_db
from .bizfill import fill_business
from .techfill import fill_technical


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_RULES = ROOT / "rules" / "rules.json"


def _load_rules(path: str | None) -> dict:
    p = Path(path) if path else DEFAULT_RULES
    with open(p, "r", encoding="utf-8") as f:
        return json.load(f)


def _ensure_dir(p: str) -> str:
    os.makedirs(p, exist_ok=True)
    return p


def _write_text(path: str, text: str) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def cmd_parse(args: argparse.Namespace) -> int:
    rules = _load_rules(args.rules)
    req = extract_requirements(
        args.procurement,
        args.package,
        announcement_path=args.announcement,
        hints=rules.get("scoring_hints", []),
        tech_spec_path=getattr(args, "tech_spec", None),
    )
    outdir = _ensure_dir(args.out)
    save_json(req, os.path.join(outdir, "requirements.json"))
    _write_text(os.path.join(outdir, "requirements.md"), requirements_to_md(req, rules))
    s = req["stats"]
    if req.get("technical_spec"):
        print(f"  技术规范书：{req['technical_spec'].get('title','')}（{len(req['technical_spec'].get('sections',[]))} 节）")
    print(f"[parse] 响应清单已生成：{outdir}")
    print(f"  否决条款 {s['veto_count']} 条 / 格式清单 {s['format_item_count']} 项 / "
          f"商务评分 {s['business_scoring_count']} 项 / 技术评分 {s['technical_scoring_count']} 项")
    for g in req.get("input_gaps", []):
        print(f"  [输入缺口] {g['item']}")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    rules = _load_rules(args.rules)
    with open(args.requirements, "r", encoding="utf-8") as f:
        req = json.load(f)
    check = run_checks(req, rules, args.biz, args.tech, assets_db=args.assets)
    outdir = _ensure_dir(args.out)
    save_json(check, os.path.join(outdir, "findings.json"))
    _write_text(os.path.join(outdir, "check-report.md"), findings_to_md(req, check))
    findings_to_docx(req, check, os.path.join(outdir, "check-report.docx"))
    s = check["summary"]
    print(f"[check] 检查完成：{outdir}")
    print(f"  自动发现 {s['total_findings']} 项（高 {s['high']} / 中 {s['medium']} / 低 {s['low']}），"
          f"人工核验 {s['manual_checks']} 项")
    for x in check["findings"]:
        print(f"  [{x['id']}][{x['severity']}] {x['title']}")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    rules = _load_rules(args.rules)
    req = extract_requirements(
        args.procurement,
        args.package,
        announcement_path=args.announcement,
        hints=rules.get("scoring_hints", []),
        tech_spec_path=getattr(args, "tech_spec", None),
    )
    outdir = _ensure_dir(args.out)
    save_json(req, os.path.join(outdir, "requirements.json"))
    _write_text(os.path.join(outdir, "requirements.md"), requirements_to_md(req, rules))
    print(f"[parse] 响应清单已生成：{outdir}")
    for g in req.get("input_gaps", []):
        print(f"  [输入缺口] {g['item']}")

    if not args.biz and not args.tech:
        print("[check] 未提供 --biz/--tech，仅生成响应清单。")
        return 0

    check = run_checks(req, rules, args.biz, args.tech, assets_db=args.assets)
    save_json(check, os.path.join(outdir, "findings.json"))
    _write_text(os.path.join(outdir, "check-report.md"), findings_to_md(req, check))
    findings_to_docx(req, check, os.path.join(outdir, "check-report.docx"))
    s = check["summary"]
    print(f"[check] 检查完成：{outdir}")
    print(f"  自动发现 {s['total_findings']} 项（高 {s['high']} / 中 {s['medium']} / 低 {s['low']}），"
          f"人工核验 {s['manual_checks']} 项")
    for x in check["findings"]:
        print(f"  [{x['id']}][{x['severity']}] {x['title']}")
    return 0


def cmd_assets_init(args: argparse.Namespace) -> int:
    outdir = _ensure_dir(args.dir)
    template = os.path.join(outdir, "资产库模板.xlsx")
    if os.path.exists(template) and not args.force:
        print(f"[assets init] 模板已存在，未覆盖：{template}（需要覆盖请加 --force）")
    else:
        write_workbook(template)
        print(f"[assets init] 已生成空白模板：{template}")
    db = os.path.join(outdir, "assets.db")
    init_db(db)
    print(f"[assets init] 已初始化数据库：{db}")
    return 0


def cmd_assets_import(args: argparse.Namespace) -> int:
    res = import_excel(args.excel, args.db)
    print(f"[assets import] 已导入：{res['db']}")
    for k, v in res["counts"].items():
        print(f"  {k}: {v}")
    for w in res["warnings"]:
        print(f"  [告警] {w}")
    return 0


def _print_audit(a: dict) -> None:
    c = a["counts"]
    print(f"[assets audit] 日期：{a['date']}")
    print("  记录数：" + "，".join(f"{k}={v}" for k, v in c.items()))
    pe = a["project_evidence"]
    print(f"  业绩证据齐全：{pe['complete']}/{pe['total']}；待补：{len(pe['missing'])} 项")
    for x in pe["missing"][:20]:
        print(f"    - {x['project_id']} {x['name']}：缺 {'、'.join(x['missing'])}")
    if len(pe["missing"]) > 20:
        print(f"    …… 其余 {len(pe['missing']) - 20} 项见 --json")
    p = a["personnel"]
    print(f"  人员：{p['total']} 人；有证书记录 {p['with_cert']} 人；无证书记录 {len(p['missing_cert'])} 人")
    if p["missing_cert"]:
        print("    - 无证书记录：" + "、".join(p["missing_cert"]))
    lic = a["licenses"]
    print(f"  资质证照：{lic['total']} 条；需关注/待核 {len(lic['attention'])} 条")
    cert = a["certs"]
    print(f"  人员证书：{cert['total']} 条；需关注/待核 {len(cert['attention'])} 条")
    if a.get("orphan_evidence"):
        print("  [告警] 证据表指向不存在的项目：" + "、".join(x["project_id"] or "空" for x in a["orphan_evidence"]))


def cmd_assets_audit(args: argparse.Namespace) -> int:
    a = audit_assets(args.db)
    if args.json:
        print(json.dumps(a, ensure_ascii=False, indent=2))
    else:
        _print_audit(a)
    return 0


def cmd_assets_seed(args: argparse.Namespace) -> int:
    data = build_seed_data(args.biz, args.tech)
    write_workbook(args.excel, data)
    print(f"[assets seed] 已生成初始资产库：{args.excel}")
    for k, v in data.items():
        print(f"  {k}: {len(v)} 行")
    if args.db:
        res = import_excel(args.excel, args.db)
        print(f"[assets seed] 已导入数据库：{res['db']}")
    return 0


def cmd_fill_business(args: argparse.Namespace) -> int:
    with open(args.requirements, "r", encoding="utf-8") as f:
        req = json.load(f)
    res = fill_business(req, args.assets, args.out, date_str=args.date, asset_root=args.asset_root)
    print(f"[fill-business] 已生成商务文件：{res['output_docx']}")
    print(f"  填充：主体={'是' if res['filled']['entity'] else '否'}，负责人 {res['filled']['leaders']}，"
          f"股东 {res['filled']['shareholders']}，财务年度 {res['filled']['finance_years']}，"
          f"业绩 {res['filled']['projects']}，证照 {res['filled']['licenses']}")
    print(f"  待补充材料 {len(res['placeholders'])} 项，待确认 {len(res['confirmations'])} 项，"
          f"数据告警 {len(res['warnings'])} 项")
    print(f"  填充报告：{res['report_md']}")
    for x in res["warnings"]:
        print(f"  [告警] {x}")
    return 0


def cmd_fill_technical(args: argparse.Namespace) -> int:
    with open(args.requirements, "r", encoding="utf-8") as f:
        req = json.load(f)
    res = fill_technical(req, args.assets, args.out, date_str=args.date, asset_root=args.asset_root)
    print(f"[fill-technical] 已生成技术文件：{res['output_docx']}")
    f = res["filled"]
    print(f"  业绩 {f.get('projects',0)}，人员 {f.get('personnel',0)}，人员经历 {f.get('experiences',0)}，"
          f"证书记录 {f.get('certs',0)}")
    print(f"  自动插入图片 {len(res.get('inserted_images',[]))} 张，待补充 {len(res['placeholders'])} 项，"
          f"待确认 {len(res['confirmations'])} 项，告警 {len(res['warnings'])} 项")
    print(f"  填充报告：{res['report_md']}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="bid-agent", description="团队内部标书响应清单/风险检查工具")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(q: argparse.ArgumentParser):
        q.add_argument("--rules", default=None, help="规则文件，默认 rules/rules.json")

    parse = sub.add_parser("parse", help="解析采购公告/采购文件，生成响应清单")
    common(parse)
    parse.add_argument("--procurement", required=True, help="采购文件 .docx")
    parse.add_argument("--announcement", default=None, help="采购公告 .docx（可选，但通用资格/截止时间通常在这里）")
    parse.add_argument("--package", required=True, help="分标/包，如 LOT-001/2")
    parse.add_argument("--tech-spec", default=None, help="技术规范书 .docx 或 .doc（可选；接入后技术标2.3-2.6可自动生成）")
    parse.add_argument("--out", default="out/parse", help="输出目录")
    parse.set_defaults(func=cmd_parse)

    check = sub.add_parser("check", help="用响应清单检查商务/技术投标文件")
    common(check)
    check.add_argument("--requirements", required=True, help="requirements.json")
    check.add_argument("--biz", default=None, help="商务投标文件 .docx")
    check.add_argument("--tech", default=None, help="技术投标文件 .docx")
    check.add_argument("--assets", default=None, help="资产库 SQLite（assets.db），用于核验业绩三件套")
    check.add_argument("--out", default="out/check", help="输出目录")
    check.set_defaults(func=cmd_check)

    run = sub.add_parser("run", help="解析 + 检查一步完成")
    common(run)
    run.add_argument("--procurement", required=True)
    run.add_argument("--announcement", default=None)
    run.add_argument("--package", required=True)
    run.add_argument("--tech-spec", default=None, help="技术规范书 .docx 或 .doc（可选）")
    run.add_argument("--biz", default=None)
    run.add_argument("--tech", default=None)
    run.add_argument("--assets", default=None, help="资产库 SQLite（assets.db）")
    run.add_argument("--out", default="out/run", help="输出目录")
    run.set_defaults(func=cmd_run)

    fill = sub.add_parser("fill-business", help="根据响应清单+资产库自动填充商务文件初稿")
    fill.add_argument("--requirements", required=True, help="requirements.json")
    fill.add_argument("--assets", default="assets/assets.db", help="资产库 SQLite")
    fill.add_argument("--asset-root", default=None, help="证照/报告/支撑材料图片目录（会自动匹配并插入商务文件）")
    fill.add_argument("--out", required=True, help="输出目录")
    fill.add_argument("--date", default=None, help="落款日期，如 2026年12月05日；默认今天")
    fill.set_defaults(func=cmd_fill_business)

    fillt = sub.add_parser("fill-technical", help="根据响应清单+资产库自动生成技术文件初稿")
    fillt.add_argument("--requirements", required=True, help="requirements.json")
    fillt.add_argument("--assets", default="assets/assets.db", help="资产库 SQLite")
    fillt.add_argument("--asset-root", default=None, help="证照/证书/专利等图片目录")
    fillt.add_argument("--out", required=True, help="输出目录")
    fillt.add_argument("--date", default=None, help="落款日期；默认今天")
    fillt.set_defaults(func=cmd_fill_technical)

    assets = sub.add_parser("assets", help="维护团队投标资产库（Excel → SQLite）")
    asub = assets.add_subparsers(dest="assets_cmd", required=True)

    a_init = asub.add_parser("init", help="生成空白资产库模板并初始化 SQLite")
    a_init.add_argument("--dir", default="assets", help="资产目录")
    a_init.add_argument("--force", action="store_true", help="覆盖已存在的模板")
    a_init.set_defaults(func=cmd_assets_init)

    a_imp = asub.add_parser("import", help="从 Excel 全量重建 SQLite")
    a_imp.add_argument("--excel", required=True)
    a_imp.add_argument("--db", default="assets/assets.db")
    a_imp.set_defaults(func=cmd_assets_import)

    a_audit = asub.add_parser("audit", help="检查资产库缺口（业绩证据/人员证书/证照）")
    a_audit.add_argument("--db", default="assets/assets.db")
    a_audit.add_argument("--json", action="store_true", help="输出 JSON")
    a_audit.set_defaults(func=cmd_assets_audit)

    a_seed = asub.add_parser("seed", help="从一份商务/技术标抽取初始资产库（证据状态一律待核）")
    a_seed.add_argument("--biz", required=True)
    a_seed.add_argument("--tech", required=True)
    a_seed.add_argument("--excel", required=True)
    a_seed.add_argument("--db", default=None, help="可选：生成后直接导入 SQLite")
    a_seed.set_defaults(func=cmd_assets_seed)
    return p


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
