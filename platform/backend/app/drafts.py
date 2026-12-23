# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import re
import sqlite3
from typing import Any, Optional

from . import db

NARRATIVE_TITLES = {
    "2.3": "对项目的理解",
    "2.4": "工作规划描述",
    "2.5": "履约能力及质量保证措施",
    "2.6": "服务承诺",
}


def _draft_row(draft_id: int, user_id: int) -> Optional[dict[str, Any]]:
    return db.fetchone("SELECT * FROM drafts WHERE id=? AND user_id=?", (draft_id, user_id))


def _item_rows(draft_id: int) -> list[dict[str, Any]]:
    rows = db.fetchall("SELECT * FROM draft_items WHERE draft_id=? ORDER BY position, id", (draft_id,))
    for r in rows:
        try:
            r["citations"] = json.loads(r.get("citations_json") or "[]")
        except Exception:
            r["citations"] = []
    return rows


def _summary(items: list[dict[str, Any]]) -> dict[str, int]:
    out = {"total": len(items), "pending": 0, "approved": 0, "rejected": 0}
    for it in items:
        st = it.get("status") or "pending"
        if st not in out:
            st = "pending"
        out[st] += 1
    return out


def get_draft(draft_id: int, user_id: int) -> Optional[dict[str, Any]]:
    row = _draft_row(draft_id, user_id)
    if not row:
        return None
    items = _item_rows(draft_id)
    result = {
        "id": row["id"],
        "project_id": row["project_id"],
        "job_id": row["job_id"],
        "status": row["status"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "summary": _summary(items),
        "items": items,
        "download_url": f"/api/drafts/{row['id']}/download" if row.get("export_path") else "",
    }
    return result


def get_latest_draft(project_id: int, user_id: int) -> Optional[dict[str, Any]]:
    row = db.fetchone(
        "SELECT * FROM drafts WHERE project_id=? AND user_id=? ORDER BY id DESC LIMIT 1",
        (project_id, user_id),
    )
    return get_draft(row["id"], user_id) if row else None


def create_from_llm_content(user_id: int, project_id: int, job_id: str,
                            llm: dict[str, Any]) -> int:
    con = sqlite3.connect(str(db.db_path()), timeout=30)
    con.row_factory = sqlite3.Row
    try:
        con.execute("BEGIN IMMEDIATE")
        cur = con.execute(
            "INSERT INTO drafts(user_id, project_id, job_id, status, created_at, updated_at) "
            "VALUES(?,?,?,?,?,?)",
            (user_id, project_id, job_id, "draft", db.now(), db.now()),
        )
        draft_id = cur.lastrowid
        items: list[tuple] = []
        pos = 0
        narrative = llm.get("narrative") or {}
        for key in ("2.3", "2.4", "2.5", "2.6"):
            val = narrative.get(key)
            if isinstance(val, list):
                content = "\n\n".join(str(x).strip() for x in val if str(x).strip())
            else:
                content = str(val or "").strip()
            if content:
                items.append((draft_id, "narrative", key, NARRATIVE_TITLES[key], "",
                              content, "[]", "pending", "", pos, db.now()))
                pos += 1
        for r in llm.get("clause_responses") or []:
            num = str(r.get("number", "")).strip()
            if not num:
                continue
            items.append((draft_id, "clause", num, str(r.get("title", "")),
                          str(r.get("requirement", "")), str(r.get("response", "")),
                          json.dumps(r.get("citations") or [], ensure_ascii=False),
                          "pending", "", pos, db.now()))
            pos += 1
        for i, r in enumerate(llm.get("scoring_responses") or [], 1):
            items.append((draft_id, "scoring", f"score-{i}", str(r.get("item", "")), "",
                          str(r.get("response", "")),
                          json.dumps(r.get("citations") or [], ensure_ascii=False),
                          "pending", "", pos, db.now()))
            pos += 1
        con.executemany(
            "INSERT INTO draft_items(draft_id, kind, key, title, requirement, content, citations_json, "
            "status, comment, position, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)", items,
        )
        con.commit()
        return int(draft_id)
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def update_item(item_id: int, user_id: int, *, content: Optional[str] = None,
                citations: Optional[list[str]] = None, status: Optional[str] = None,
                comment: Optional[str] = None) -> Optional[dict[str, Any]]:
    row = db.fetchone(
        "SELECT i.*, d.id AS draft_id, d.user_id FROM draft_items i JOIN drafts d ON d.id=i.draft_id "
        "WHERE i.id=? AND d.user_id=?", (item_id, user_id)
    )
    if not row:
        return None
    sets, args = [], []
    if content is not None:
        sets.append("content=?")
        args.append(str(content))
    if citations is not None:
        sets.append("citations_json=?")
        args.append(json.dumps([str(x).strip() for x in citations if str(x).strip()], ensure_ascii=False))
    if comment is not None:
        sets.append("comment=?")
        args.append(str(comment))
    if status is not None:
        if status not in ("pending", "approved", "rejected"):
            raise ValueError("status 只能是 pending / approved / rejected")
        if status == "approved":
            final_content = content if content is not None else row.get("content", "")
            if not str(final_content).strip():
                raise ValueError("内容为空，不能通过")
        sets.append("status=?")
        args.append(status)
    elif content is not None or citations is not None:
        # 修改了正文或引用，视为需要重新复核
        sets.append("status=?")
        args.append("pending")
    if sets:
        sets.append("updated_at=?")
        args.append(db.now())
        args.append(item_id)
        db.execute(f"UPDATE draft_items SET {', '.join(sets)} WHERE id=?", args)
    db.execute("UPDATE drafts SET status='draft', export_path='', updated_at=? WHERE id=?",
               (db.now(), row["draft_id"]))
    draft = get_draft(int(row["draft_id"]), user_id)
    if not draft:
        return None
    return next((x for x in draft["items"] if x["id"] == item_id), None)


def approve_all(draft_id: int, user_id: int) -> Optional[dict[str, Any]]:
    if not _draft_row(draft_id, user_id):
        return None
    db.execute("UPDATE draft_items SET status='approved', updated_at=? WHERE draft_id=?",
               (db.now(), draft_id))
    db.execute("UPDATE drafts SET status='reviewed', updated_at=? WHERE id=?", (db.now(), draft_id))
    return get_draft(draft_id, user_id)


def all_approved(draft: dict[str, Any]) -> bool:
    items = draft.get("items") or []
    return bool(items) and all(it.get("status") == "approved" for it in items)


def build_llm_content(draft: dict[str, Any]) -> dict[str, Any]:
    narrative: dict[str, list[str]] = {}
    clauses: list[dict[str, Any]] = []
    scoring: list[dict[str, Any]] = []
    for it in sorted(draft.get("items") or [], key=lambda x: (x.get("position", 0), x.get("id", 0))):
        kind = it.get("kind")
        content = str(it.get("content", "")).strip()
        if kind == "narrative":
            parts = [p.strip() for p in re.split(r"\n\s*\n", content) if p.strip()]
            if len(parts) == 1:
                parts = [p.strip() for p in content.splitlines() if p.strip()] or [content]
            narrative[str(it.get("key", ""))] = parts
        elif kind == "clause":
            clauses.append({
                "number": str(it.get("key", "")),
                "title": str(it.get("title", "")),
                "requirement": str(it.get("requirement", "")),
                "response": content,
                "citations": list(it.get("citations") or []),
            })
        elif kind == "scoring":
            scoring.append({
                "item": str(it.get("title", "")),
                "response": content,
                "citations": list(it.get("citations") or []),
            })
    return {
        "narrative": narrative,
        "clause_responses": clauses,
        "scoring_responses": scoring,
        "manual_reviewed": True,
        "validation": {
            "llm_generated": True,
            "manual_reviewed": True,
            "review_required": False,
        },
    }


def mark_exported(draft_id: int, path: str) -> None:
    db.execute("UPDATE drafts SET export_path=?, status='exported', updated_at=? WHERE id=?",
               (path, db.now(), draft_id))
