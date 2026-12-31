"""认证 / 用户 / 角色权限 / 审计 Schema"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.schemas.common import ORMModel, PageParams


# ─────────────────────────────────────────────────────────────
# 登录
# ─────────────────────────────────────────────────────────────
class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    username: str = Field(..., min_length=1, max_length=64, description="用户名")
    password: str = Field(..., min_length=1, max_length=128, description="明文密码")

    @field_validator("username")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = (v or "").strip()
        if not v:
            raise ValueError("用户名不能为空")
        return v


class ChangePasswordRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    old_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=6, max_length=128, description="新密码至少 6 位")

    @field_validator("new_password")
    @classmethod
    def _not_same(cls, v: str, info: Any) -> str:
        old = (info.data or {}).get("old_password")
        if old and v == old:
            raise ValueError("新密码不能与旧密码相同")
        return v


# ─────────────────────────────────────────────────────────────
# 角色 / 权限
# ─────────────────────────────────────────────────────────────
class PermissionOut(ORMModel):
    id: int
    code: str
    name: str = ""
    module: str = ""


class RoleOut(ORMModel):
    id: int
    name: str
    description: str = ""
    data_scope: str = "self"
    permissions: list[str] = Field(default_factory=list, description="权限 code 列表（服务层填充）")


class UserOut(ORMModel):
    id: int
    username: str
    display_name: str = ""
    phone: str | None = None
    email: str | None = None
    is_active: bool = True
    is_superuser: bool = False
    created_at: datetime | None = None
    updated_at: datetime | None = None
    roles: list[str] = Field(default_factory=list, description="角色名列表（服务层填充）")
    permissions: list[str] = Field(default_factory=list, description="权限 code 列表（服务层填充）")
    data_scope: str = "self"


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int = Field(86400, description="秒")
    user: UserOut


class UserCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    username: str = Field(..., min_length=2, max_length=64, pattern=r"^[A-Za-z0-9_.\-]+$")
    password: str = Field(..., min_length=6, max_length=128)
    display_name: str = Field("", max_length=64)
    phone: str | None = Field(None, max_length=32)
    email: str | None = Field(None, max_length=128)
    is_active: bool = True
    is_superuser: bool = False
    roles: list[str] = Field(default_factory=list, description="角色名，如 ['consultant']")


class UserUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    display_name: str | None = Field(None, max_length=64)
    phone: str | None = Field(None, max_length=32)
    email: str | None = Field(None, max_length=128)
    is_active: bool | None = None
    is_superuser: bool | None = None
    password: str | None = Field(None, min_length=6, max_length=128, description="管理员重置密码")
    roles: list[str] | None = None


class UserListQuery(PageParams):
    is_active: bool | None = None
    role: str | None = None
    username: str | None = Field(None, max_length=64)


# ─────────────────────────────────────────────────────────────
# 审计
# ─────────────────────────────────────────────────────────────
ActionType = Literal[
    "create", "update", "delete", "login", "logout", "export",
    "parse_jd", "upload_resume", "auto_tag", "advance_stage", "generate",
    "search", "view", "any",
]


class AuditLogOut(ORMModel):
    id: int
    user_id: int | None = None
    username: str | None = Field(None, description="服务层填充")
    action: str
    resource_type: str
    resource_id: int | None = None
    detail: dict[str, Any] | None = None
    ip: str | None = None
    actor_type: str = "human"
    created_at: datetime | None = None


class AuditQuery(PageParams):
    user_id: int | None = None
    action: str | None = Field(None, max_length=64)
    resource_type: str | None = Field(None, max_length=64)
    resource_id: int | None = None
    actor_type: Literal["human", "ai", "any"] | None = "any"
    date_from: datetime | None = None
    date_to: datetime | None = None


# ─────────────────────────────────────────────────────────────
# 系统状态
# ─────────────────────────────────────────────────────────────
class SystemStatus(BaseModel):
    status: str = "ok"
    version: str = "0.1.0"
    database: str = "unknown"
    database_ok: bool = False
    milvus: str = "unknown"
    milvus_ok: bool = False
    milvus_collections: dict[str, int] = Field(default_factory=dict)
    embed_backend: str = "unknown"
    llm_provider: str = "unknown"
    ai_available: bool = False
    tables: int = 0
    counts: dict[str, int] = Field(default_factory=dict)
    checked_at: datetime | None = None
