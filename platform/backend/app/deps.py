# -*- coding: utf-8 -*-
from __future__ import annotations

from typing import Any, Optional

from fastapi import Depends, Header, HTTPException

from . import db, security


def _token_from_header(authorization: Optional[str]) -> str:
    if not authorization:
        return ""
    parts = authorization.strip().split()
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1]
    return ""


def get_current_user(authorization: Optional[str] = Header(default=None)) -> dict[str, Any]:
    token = _token_from_header(authorization)
    user = security.get_user_for_token(token)
    if not user:
        raise HTTPException(status_code=401, detail="请先登录")
    return user


def require_admin(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="需要管理员权限")
    return user


def get_owned_project(project_id: int, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    project = db.fetchone("SELECT * FROM projects WHERE id=? AND user_id=?", (project_id, user["id"]))
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")
    return project
