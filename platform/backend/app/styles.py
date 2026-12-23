# -*- coding: utf-8 -*-
from __future__ import annotations

import json
from typing import Any, Optional

from . import db


def list_samples(user_id: int) -> list[dict[str, Any]]:
    return db.fetchall(
        "SELECT id, original_name, title, size, created_at FROM style_samples "
        "WHERE user_id=? ORDER BY created_at DESC", (user_id,)
    )


def add_sample(user_id: int, original_name: str, title: str, path: str, size: int, sha256: str) -> int:
    return db.execute(
        "INSERT INTO style_samples(user_id, original_name, title, path, size, sha256, created_at) "
        "VALUES(?,?,?,?,?,?,?)",
        (user_id, original_name, title, path, size, sha256, db.now()),
    )


def get_profile(user_id: int) -> Optional[dict[str, Any]]:
    row = db.fetchone("SELECT profile_json, source, updated_at FROM style_profiles WHERE user_id=?", (user_id,))
    if not row or not row.get("profile_json"):
        return None
    try:
        profile = json.loads(row["profile_json"])
    except Exception:
        return None
    profile.setdefault("source", row.get("source", ""))
    profile["updated_at"] = row.get("updated_at", "")
    return profile


def save_profile(user_id: int, profile: dict[str, Any]) -> None:
    db.execute(
        "INSERT INTO style_profiles(user_id, profile_json, source, updated_at) VALUES(?,?,?,?) "
        "ON CONFLICT(user_id) DO UPDATE SET profile_json=excluded.profile_json, "
        "source=excluded.source, updated_at=excluded.updated_at",
        (user_id, json.dumps(profile, ensure_ascii=False), profile.get("source", ""), db.now()),
    )


def sample_paths(user_id: int) -> list[dict[str, Any]]:
    return db.fetchall("SELECT id, original_name, title, path FROM style_samples WHERE user_id=? ORDER BY id", (user_id,))


def delete_all(user_id: int) -> list[str]:
    rows = sample_paths(user_id)
    db.execute("DELETE FROM style_samples WHERE user_id=?", (user_id,))
    db.execute("DELETE FROM style_profiles WHERE user_id=?", (user_id,))
    return [r["path"] for r in rows if r.get("path")]


def state(user_id: int) -> dict[str, Any]:
    return {
        "samples": list_samples(user_id),
        "profile": get_profile(user_id),
    }
