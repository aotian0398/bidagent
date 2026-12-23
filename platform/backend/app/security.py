# -*- coding: utf-8 -*-
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from cryptography.fernet import Fernet, InvalidToken

from . import db
from .settings import default_quota, secret_key, session_days

_ITERATIONS = 210_000


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _hash_password(password: str, salt: Optional[bytes] = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _ITERATIONS)
    return "pbkdf2_sha256${}${}${}".format(
        _ITERATIONS, base64.b64encode(salt).decode("ascii"), base64.b64encode(digest).decode("ascii")
    )


def verify_password(password: str, stored: str) -> bool:
    try:
        alg, it, salt_b64, digest_b64 = stored.split("$", 3)
        if alg != "pbkdf2_sha256":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(digest_b64)
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, int(it))
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def create_session(user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    expires = (datetime.now(timezone.utc) + timedelta(days=session_days())).replace(microsecond=0).isoformat()
    db.execute("INSERT INTO sessions(token_hash, user_id, expires_at, created_at) VALUES(?,?,?,?)",
               (token_hash, user_id, expires, db.now()))
    return token


def get_user_for_token(token: str) -> Optional[dict[str, Any]]:
    if not token:
        return None
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    row = db.fetchone(
        "SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id "
        "WHERE s.token_hash=? AND s.expires_at>? AND u.active=1",
        (token_hash, _now()),
    )
    return row


def get_user_by_email(email: str) -> Optional[dict[str, Any]]:
    return db.fetchone("SELECT * FROM users WHERE lower(email)=lower(?)", (email.strip(),))


def get_user(user_id: int) -> Optional[dict[str, Any]]:
    return db.fetchone("SELECT * FROM users WHERE id=?", (user_id,))


def login(email: str, password: str) -> Optional[dict[str, Any]]:
    user = get_user_by_email(email)
    if not user or not user.get("active") or not verify_password(password, user["password_hash"]):
        return None
    return user


def register(email: str, password: str, name: str, invite_code: str) -> tuple[Optional[dict[str, Any]], str]:
    email = email.strip().lower()
    if not email or "@" not in email:
        return None, "邮箱格式不正确"
    if len(password) < 8:
        return None, "密码至少 8 位"
    code = invite_code.strip().upper()
    if not code:
        return None, "需要邀请码"
    if get_user_by_email(email):
        return None, "该邮箱已注册"
    con = sqlite3.connect(str(db.db_path()), timeout=30)
    con.row_factory = sqlite3.Row
    try:
        con.execute("BEGIN IMMEDIATE")
        inv = con.execute("SELECT * FROM invite_codes WHERE code=?", (code,)).fetchone()
        if not inv or not inv["active"] or inv["used_count"] >= inv["max_uses"]:
            con.rollback()
            return None, "邀请码无效或已用完"
        con.execute("UPDATE invite_codes SET used_count=used_count+1 WHERE code=?", (code,))
        cur = con.execute(
            "INSERT INTO users(email, password_hash, name, role, quota_generations, used_generations, active, created_at) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (email, _hash_password(password), name.strip() or email.split("@")[0], "user",
             default_quota(), 0, 1, db.now()),
        )
        con.commit()
        user_id = cur.lastrowid
    except sqlite3.IntegrityError:
        con.rollback()
        return None, "该邮箱已注册"
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()
    return get_user(user_id), ""


def create_invite(admin_user_id: int, code: str = "", max_uses: int = 1, note: str = "") -> dict[str, Any]:
    code = (code.strip().upper() or secrets.token_urlsafe(6).replace("-", "").replace("_", "").upper())[:32]
    max_uses = max(1, min(int(max_uses), 10000))
    db.execute(
        "INSERT INTO invite_codes(code, max_uses, used_count, active, note, created_at) VALUES(?,?,?,?,?,?)",
        (code, max_uses, 0, 1, note.strip(), db.now()),
    )
    return db.fetchone("SELECT * FROM invite_codes WHERE code=?", (code,)) or {}


def list_invites() -> list[dict[str, Any]]:
    return db.fetchall("SELECT * FROM invite_codes ORDER BY created_at DESC")


def list_users() -> list[dict[str, Any]]:
    return db.fetchall(
        "SELECT id,email,name,role,quota_generations,used_generations,active,created_at "
        "FROM users ORDER BY id"
    )


def update_user(user_id: int, *, quota: Optional[int] = None, active: Optional[bool] = None) -> Optional[dict[str, Any]]:
    sets = []
    args: list[Any] = []
    if quota is not None:
        sets.append("quota_generations=?")
        args.append(max(0, int(quota)))
    if active is not None:
        sets.append("active=?")
        args.append(1 if active else 0)
    if sets:
        args.append(user_id)
        db.execute(f"UPDATE users SET {', '.join(sets)} WHERE id=?", args)
    return get_user(user_id)


def consume_generation(user_id: int) -> bool:
    con = sqlite3.connect(str(db.db_path()), timeout=30)
    con.row_factory = sqlite3.Row
    try:
        con.execute("BEGIN IMMEDIATE")
        row = con.execute("SELECT quota_generations, used_generations FROM users WHERE id=?", (user_id,)).fetchone()
        if not row or row["used_generations"] >= row["quota_generations"]:
            con.rollback()
            return False
        con.execute("UPDATE users SET used_generations=used_generations+1 WHERE id=?", (user_id,))
        con.commit()
        return True
    finally:
        con.close()


def refund_generation(user_id: int) -> None:
    db.execute("UPDATE users SET used_generations=MAX(0, used_generations-1) WHERE id=?", (user_id,))


def encrypt_secret(value: str) -> str:
    if not value:
        return ""
    f = Fernet(secret_key())
    return f.encrypt(value.encode("utf-8")).decode("ascii")


def decrypt_secret(value: str) -> str:
    if not value:
        return ""
    try:
        f = Fernet(secret_key())
        return f.decrypt(value.encode("ascii")).decode("utf-8")
    except InvalidToken:
        return ""


def bootstrap_admin() -> Optional[dict[str, str]]:
    if db.fetchone("SELECT id FROM users LIMIT 1"):
        return None
    email = os.getenv("BIDAGENT_ADMIN_EMAIL", "").strip()
    password = os.getenv("BIDAGENT_ADMIN_PASSWORD", "").strip()
    generated = False
    if not email:
        email = "admin@local"
    if not password:
        password = secrets.token_urlsafe(12)
        generated = True
    db.execute(
        "INSERT INTO users(email, password_hash, name, role, quota_generations, used_generations, active, created_at) "
        "VALUES(?,?,?,?,?,?,?,?)",
        (email.lower(), _hash_password(password), "管理员", "admin", 10000, 0, 1, db.now()),
    )
    info = {"email": email, "password": password, "generated": "1" if generated else "0"}
    if generated:
        from .settings import data_dir
        path = data_dir() / "bootstrap_admin.txt"
        path.write_text(f"email={email}\npassword={password}\n", encoding="utf-8")
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        print(f"[platform] 已创建管理员：{email} / {password}（也写入 {path}）")
    return info
