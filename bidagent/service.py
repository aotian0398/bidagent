# -*- coding: utf-8 -*-
"""核心服务的统一入口：CLI / GUI / agent 共用。"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Optional

from .bizfill import fill_business
from .checker import run_checks
from .report import findings_to_docx, findings_to_md, requirements_to_md
from .requirements import extract_requirements, list_packages, save_json


def resource_root() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent.parent


def rules_path() -> str:
    return str(resource_root() / "rules" / "rules.json")


def load_rules(path: Optional[str] = None) -> dict[str, Any]:
    p = Path(path) if path else Path(rules_path())
    with open(p, "r", encoding="utf-8") as f:
        return json.load(f)


def parse_project(procurement: str, package: str, announcement: Optional[str] = None,
                  out_dir: str = "out", rules: Optional[dict[str, Any]] = None,
                  hints: Optional[list[dict[str, str]]] = None,
                  tech_spec: Optional[str] = None) -> dict[str, Any]:
    rules = rules or load_rules()
    req = extract_requirements(
        procurement, package, announcement_path=announcement,
        hints=hints if hints is not None else rules.get("scoring_hints", []),
        tech_spec_path=tech_spec,
    )
    os.makedirs(out_dir, exist_ok=True)
    req_path = os.path.join(out_dir, "requirements.json")
    md_path = os.path.join(out_dir, "requirements.md")
    save_json(req, req_path)
    with open(md_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(requirements_to_md(req, rules))
    return {
        "requirements": req,
        "requirements_json": os.path.abspath(req_path),
        "requirements_md": os.path.abspath(md_path),
        "input_gaps": req.get("input_gaps", []),
        "stats": req.get("stats", {}),
    }


def check_project(requirements: str, biz: Optional[str], tech: Optional[str],
                  out_dir: str, assets_db: Optional[str] = None,
                  rules: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    rules = rules or load_rules()
    with open(requirements, "r", encoding="utf-8") as f:
        req = json.load(f)
    check = run_checks(req, rules, biz, tech, assets_db=assets_db)
    os.makedirs(out_dir, exist_ok=True)
    findings_path = os.path.join(out_dir, "findings.json")
    md_path = os.path.join(out_dir, "check-report.md")
    docx_path = os.path.join(out_dir, "check-report.docx")
    save_json(check, findings_path)
    with open(md_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(findings_to_md(req, check))
    findings_to_docx(req, check, docx_path)
    return {
        "check": check,
        "findings_json": os.path.abspath(findings_path),
        "report_md": os.path.abspath(md_path),
        "report_docx": os.path.abspath(docx_path),
        "summary": check.get("summary", {}),
    }


def fill_business_project(requirements: str, assets_db: str, out_dir: str,
                          date_str: Optional[str] = None,
                          asset_root: Optional[str] = None,
                          vision_config: Optional[Any] = None) -> dict[str, Any]:
    with open(requirements, "r", encoding="utf-8") as f:
        req = json.load(f)
    return fill_business(req, assets_db, out_dir, date_str=date_str, asset_root=asset_root,
                         vision_config=vision_config)


def fill_technical_project(requirements: str, assets_db: str, out_dir: str,
                           date_str: Optional[str] = None,
                           asset_root: Optional[str] = None,
                           llm_content: Optional[dict[str, Any]] = None,
                           vision_config: Optional[Any] = None) -> dict[str, Any]:
    from .techfill import fill_technical
    with open(requirements, "r", encoding="utf-8") as f:
        req = json.load(f)
    return fill_technical(req, assets_db, out_dir, date_str=date_str,
                          asset_root=asset_root, llm_content=llm_content,
                          vision_config=vision_config)


def asset_audit(db_path: str) -> dict[str, Any]:
    from .assetlib.store import audit
    return audit(db_path)


def import_asset_workbook(excel_path: str, db_path: str) -> dict[str, Any]:
    from .assetlib.store import import_excel
    return import_excel(excel_path, db_path)


def create_package_list(procurement: str) -> list[dict[str, str]]:
    return list_packages(procurement)
