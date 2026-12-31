"""通用 Schema + 跨服务公共工具

包含：
- ORMModel      所有 Out 型 schema 的基类（Pydantic v2 from_attributes）
- PageParams    分页 / 排序 / 关键字入参
- PageResult    泛型分页返回体
- MessageResponse / IdResponse / CountResult 通用返回体
- scope_clause  数据范围（self/team/all）过滤条件
- resolve_sort  安全排序字段解析（防注入 + 防非法列名）
- write_memory_atom 记忆原子写入（优先走 memory_service，降级直接 ORM）

约定：全部 Pydantic v2；模块级不导入 ORM，避免层次污染与循环导入。
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator

logger = logging.getLogger(__name__)

T = TypeVar("T")

_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")


# ─────────────────────────────────────────────────────────────
# 基类
# ─────────────────────────────────────────────────────────────
class ORMModel(BaseModel):
    """所有从 ORM 对象序列化的 schema 基类"""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True, extra="ignore")


# ─────────────────────────────────────────────────────────────
# 分页
# ─────────────────────────────────────────────────────────────
class PageParams(BaseModel):
    """分页 + 排序 + 关键字（所有 list 接口复用）"""

    model_config = ConfigDict(extra="ignore")

    page: int = Field(1, ge=1, description="页码，从 1 开始")
    page_size: int = Field(20, ge=1, le=200, description="每页条数，最大 200")
    sort_by: str | None = Field(None, description="排序字段（模型列名）")
    sort_order: str = Field("desc", description="asc / desc")
    keyword: str | None = Field(None, max_length=128, description="模糊搜索关键字")

    @field_validator("sort_by")
    @classmethod
    def _check_sort_by(cls, v: str | None) -> str | None:
        if v is None or v == "":
            return None
        v = v.strip()
        if not _IDENT_RE.match(v):
            raise ValueError("sort_by 非法")
        return v

    @field_validator("sort_order")
    @classmethod
    def _check_sort_order(cls, v: str) -> str:
        v = (v or "desc").strip().lower()
        if v not in ("asc", "desc"):
            raise ValueError("sort_order 只能是 asc / desc")
        return v

    @field_validator("keyword")
    @classmethod
    def _strip_keyword(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        return v or None

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size

    @property
    def limit(self) -> int:
        return self.page_size


class PageResult(BaseModel, Generic[T]):
    """统一分页返回体"""

    items: list[T] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = 20
    pages: int = 0

    @classmethod
    def build(cls, items: list[Any], total: int, page: int, page_size: int) -> "PageResult[Any]":
        page = max(1, int(page or 1))
        page_size = max(1, int(page_size or 20))
        total = max(0, int(total or 0))
        pages = (total + page_size - 1) // page_size
        return cls(items=list(items), total=total, page=page, page_size=page_size, pages=pages)

    @classmethod
    def empty(cls, page: int = 1, page_size: int = 20) -> "PageResult[Any]":
        return cls(items=[], total=0, page=page, page_size=page_size, pages=0)


class MessageResponse(BaseModel):
    """通用消息返回"""

    success: bool = True
    message: str = ""
    data: dict[str, Any] | None = None


class IdResponse(BaseModel):
    """只回 id 的创建返回"""

    id: int
    message: str = ""


class CountResult(BaseModel):
    """计数返回"""

    total: int = 0
    groups: dict[str, int] = Field(default_factory=dict)


class HealthResponse(BaseModel):
    status: str = "ok"
    service: str = "orion"
    version: str = "0.1.0"
    database: str = "unknown"
    milvus: str = "unknown"
    checked_at: datetime | None = None


# ─────────────────────────────────────────────────────────────
# 公共工具：数据范围 / 排序
# ─────────────────────────────────────────────────────────────
def scope_clause(
    model: Any,
    *,
    user_id: int | None,
    is_superuser: bool = False,
    data_scope: str = "all",
) -> Any:
    """按角色数据范围返回过滤条件；返回 None 表示不限制。

    - all  ：看全部（管理员 / data_scope=all 角色）
    - team ：暂无团队模型，等同 all
    - self ：只看 owner_id == 自己 或 owner_id 为空（公共池）
    """
    if is_superuser or data_scope in ("all", "team", ""):
        return None
    if user_id is None:
        return None
    owner_col = getattr(model, "owner_id", None)
    if owner_col is None:
        return None
    return (owner_col == user_id) | (owner_col.is_(None))


def resolve_sort(model: Any, sort_by: str | None, sort_order: str = "desc", default: str = "id") -> Any:
    """把 PageParams 的排序入参解析成 SQLAlchemy order_by 子句。

    只接受模型真实存在的列名，其余一律回落到 default，杜绝注入 / 报错。
    """
    from sqlalchemy import asc, desc
    from sqlalchemy import inspect as sa_inspect

    try:
        cols = set(sa_inspect(model).columns.keys())
    except Exception:  # pragma: no cover - 非映射类
        cols = set()

    field = (sort_by or "").strip()
    if field not in cols:
        field = default if default in cols else ("id" if "id" in cols else next(iter(cols), "id"))

    col = getattr(model, field)
    return desc(col) if (sort_order or "desc").lower() == "desc" else asc(col)


def paginate(total: int, page: int, page_size: int) -> int:
    """总页数"""
    page_size = max(1, int(page_size or 20))
    return (max(0, int(total or 0)) + page_size - 1) // page_size


def ensure_utc(dt: datetime | None) -> datetime | None:
    """SQLite 读回来的 datetime 可能没有 tzinfo；统一补成 UTC 再参与算术。"""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


# ─────────────────────────────────────────────────────────────
# 公共工具：记忆原子（数据飞轮最小单元）
# ─────────────────────────────────────────────────────────────
_LONG_TERM_TYPES = {"profile", "fact", "preference", "rule"}
_EVENT_TTL_DAYS = 90


def infer_tag_level(atom_type: str, source: str = "system", tag_level: str | None = None) -> str:
    """自动判定四级标签：correction > insight > long_term > event"""
    if tag_level:
        return tag_level
    at = (atom_type or "").lower()
    src = (source or "system").lower()
    if at == "correction":
        return "correction"
    if at in ("insight", "inference", "prediction"):
        return "insight"
    if at in _LONG_TERM_TYPES:
        return "long_term"
    if src == "human" and at in ("decision", "observation"):
        return "long_term"
    return "event"


async def write_memory_atom(
    db: Any,
    *,
    entity_type: str,
    content: str,
    entity_id: int | None = None,
    atom_type: str = "event",
    tag_level: str | None = None,
    source: str = "system",
    source_actor_id: int | None = None,
    structured_data: dict[str, Any] | None = None,
    related_application_id: int | None = None,
    related_job_id: int | None = None,
    related_client_id: int | None = None,
    is_confirmed: bool | None = None,
    expires_at: datetime | None = None,
) -> int | None:
    """写一条记忆原子。永不抛异常（失败只记日志），保证业务主流程不被记忆系统拖垮。

    优先调用 ``backend.services.memory_service.write_atom``（批次 B 产物）；
    模块不存在或签名不兼容时降级为直接 ORM 写入。
    """
    level = infer_tag_level(atom_type, source, tag_level)
    if is_confirmed is None:
        is_confirmed = level in ("correction", "long_term") and source == "human"

    payload: dict[str, Any] = dict(
        entity_type=entity_type,
        entity_id=entity_id,
        atom_type=atom_type,
        content=(content or "")[:8000],
        structured_data=structured_data,
        tag_level=level,
        source=source,
        source_actor_id=source_actor_id,
        related_application_id=related_application_id,
        related_job_id=related_job_id,
        related_client_id=related_client_id,
        expires_at=expires_at,
        is_confirmed=is_confirmed,
    )

    write_atom = None
    try:
        from backend.services.memory_service import write_atom as _wa  # type: ignore

        write_atom = _wa
    except Exception:
        write_atom = None

    if write_atom is not None:
        try:
            atom = await write_atom(db, **payload)  # type: ignore[misc]
            if atom is not None:
                return getattr(atom, "id", None)
        except TypeError:
            # 批次 B 的签名不同 → 降级
            logger.debug("memory_service.write_atom 签名不兼容，降级为直接 ORM 写入")
        except Exception as e:  # pragma: no cover
            logger.warning("memory_service.write_atom 失败(%s)，降级为直接 ORM 写入", e)

    try:
        from backend.db.models import MemoryAtom

        if payload["expires_at"] is None and level == "event":
            payload["expires_at"] = datetime.now(timezone.utc) + timedelta(days=_EVENT_TTL_DAYS)
        atom = MemoryAtom(**payload)
        db.add(atom)
        await db.flush()
        return atom.id
    except Exception as e:  # pragma: no cover
        logger.warning("记忆原子写入失败: %s", e)
        return None
