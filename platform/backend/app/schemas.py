# -*- coding: utf-8 -*-
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


class RegisterRequest(BaseModel):
    email: str
    password: str
    name: str = ""
    invite_code: str


class LoginRequest(BaseModel):
    email: str
    password: str


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = ""
    package: str = ""


class ProjectUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    description: Optional[str] = None
    package: Optional[str] = None


class ModelConfigIn(BaseModel):
    source: str = "user"
    base_url: str = ""
    api_key: Optional[str] = None
    model: str = ""
    temperature: float = 0.2
    max_tokens: int = 6000
    use_tools: bool = False
    session_id: Optional[str] = None
    custom_headers: Optional[dict[str, str]] = None


class InviteCreate(BaseModel):
    code: str = ""
    max_uses: int = 1
    note: str = ""


class UserUpdate(BaseModel):
    quota_generations: Optional[int] = None
    active: Optional[bool] = None


class GenerateRequest(BaseModel):
    date: Optional[str] = None


class DraftItemUpdate(BaseModel):
    content: Optional[str] = None
    citations: Optional[list[str]] = None
    status: Optional[str] = None
    comment: Optional[str] = None
