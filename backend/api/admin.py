"""管理后台 API"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request, Query, HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.session import get_db
from backend.api.deps import get_current_user, require_perm
from backend.db.models import User, AuditLog, Client, Job, Candidate, Application, Interview, Offer, Warranty
from backend.schemas.auth import *
from backend.schemas.common import PageResult

router = APIRouter()


@router.get("/audit-logs", response_model=PageResult[AuditLogOut], summary="审计日志")
async def audit_logs(
    page: int = 1, page_size: int = 50,
    user_id: int | None = None,
    action: str | None = None,
    resource_type: str | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("admin:audit")),
):
    q = AuditQuery(page=page, page_size=page_size, user_id=user_id,
                   action=action, resource_type=resource_type)
    stmt = select(AuditLog)
    if q.user_id:
        stmt = stmt.where(AuditLog.user_id == q.user_id)
    if q.action:
        stmt = stmt.where(AuditLog.action == q.action)
    if q.resource_type:
        stmt = stmt.where(AuditLog.resource_type == q.resource_type)
    cnt_stmt = select(func.count(AuditLog.id))
    for clause in stmt.whereclause.operands if hasattr(stmt.whereclause, 'operands') else [stmt.whereclause]:
        if clause is not None and not isinstance(clause, bool):
            cnt_stmt = cnt_stmt.where(clause)
    stmt = stmt.order_by(AuditLog.created_at.desc()).offset(q.offset).limit(q.limit)
    total = (await db.execute(cnt_stmt)).scalar() or 0
    rows = (await db.execute(stmt)).scalars().all()
    outs = [AuditLogOut(
        id=a.id, user_id=a.user_id, action=a.action, resource_type=a.resource_type,
        resource_id=a.resource_id, detail=a.detail, ip=a.ip, actor_type=a.actor_type,
        created_at=a.created_at,
    ) for a in rows]
    return PageResult.build(outs, total, page, page_size)


@router.get("/system-status", response_model=SystemStatus, summary="系统状态")
async def system_status(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("admin:audit")),
):
    from datetime import datetime, timezone

    # count all tables
    counts: dict[str, int] = {}
    stmt_counts: list[tuple[str, Any]] = [
        ("users", User), ("clients", Client), ("jobs", Job),
        ("candidates", Candidate), ("applications", Application),
        ("interviews", Interview), ("offers", Offer), ("warranties", Warranty),
        ("audit_logs", AuditLog),
    ]
    for label, model in stmt_counts:
        cnt = (await db.execute(select(func.count(model.id)))).scalar() or 0
        counts[label] = cnt

    # check Milvus
    milvus_ok = False
    milvus_collections: dict[str, int] = {}
    try:
        from backend.vectors.milvus_client import get_client
        from backend.vectors.collections import COLLECTIONS
        milvus = get_client()
        # 只统计 ORION 自己的 4 个向量集合（本机 Milvus 里可能还有其它项目的集合）
        colls = [c for c in milvus.list_collections() if c in COLLECTIONS]
        milvus_ok = True
        for c in colls:
            try:
                milvus_collections[c] = milvus.get_collection_stats(c)["row_count"]
            except Exception:
                milvus_collections[c] = -1
    except Exception:
        pass

    return SystemStatus(
        status="ok", version="0.1.0",
        database="sqlite", database_ok=True,
        milvus="localhost:19530", milvus_ok=milvus_ok,
        milvus_collections=milvus_collections,
        embed_backend="sentence-transformers", llm_provider="deepseek",
        ai_available=bool(__import__("backend.config", fromlist=["settings"]).settings.llm_api_key),
        tables=len(counts), counts=counts,
        checked_at=datetime.now(timezone.utc),
    )


# ═══════════════════════════════════════════════════════════════
#  数据表（数据底座 · 只读浏览）
#  · 只读：没有任何写接口；表名必须命中 sqlite_master 白名单
#  · 凭据列脱敏：user.password_hash / login_session.token
#  · FTS5 影子表（resume_fts_config/content/data/docsize/idx）合并进 resume_fts 展示
# ═══════════════════════════════════════════════════════════════
_GROUP_ORDER = ["客户与岗位", "候选人与简历", "推荐流程", "面试 / Offer / 质保", "记忆与 AI", "账号与权限", "系统与审计"]

_TABLE_META: dict[str, dict[str, str]] = {
    "client": {"label": "客户", "group": "客户与岗位", "desc": "客户档案：公司信息（行业/规模/城市/地址/网站）、AI 画像摘要与标签、归属顾问、软删标记"},
    "client_contact": {"label": "客户联系人", "group": "客户与岗位", "desc": "客户联系人：姓名、职位、电话/邮箱/微信、是否主联系人、备注"},
    "job": {"label": "岗位", "group": "客户与岗位", "desc": "岗位：所属客户、标题、部门、城市、HC、状态、薪资范围（min/max/薪数）、JD 原文、AI 岗位画像（JSON）"},
    "job_requirement": {"label": "岗位要求", "group": "客户与岗位", "desc": "从 JD 拆出的硬性/软性要求：分类、内容、权重、是否必须"},
    "candidate": {"label": "候选人", "group": "候选人与简历", "desc": "候选人档案：姓名/联系方式/城市、当前公司与职位、年限学历、期望薪资、来源渠道、purchased_by_client_id（简历归属客户；NULL=公共）、软删标记"},
    "resume_file": {"label": "简历文件", "group": "候选人与简历", "desc": "简历文件：上传路径、文件哈希/大小/类型、解析文本、解析状态、向量化状态、归属客户"},
    "candidate_tag": {"label": "候选人标签", "group": "候选人与简历", "desc": "候选人标签：标签键值、置信度、来源（AI/人工）、是否人工确认"},
    "resume_view": {"label": "简历查看记录", "group": "候选人与简历", "desc": "简历查看审计：查看人、候选人、关联岗位、用途"},
    "resume_fts": {"label": "简历全文索引", "group": "候选人与简历", "desc": "FTS5 虚拟表：按简历文本做关键词检索；对应的 5 张内部影子表（config/content/data/docsize/idx）不重复展示"},
    "application": {"label": "推荐单", "group": "推荐流程", "desc": "推荐单（候选人在某岗位的推进）：阶段、状态、优先级、AI 匹配分/理由/明细、期望与 Offer 薪资、归属顾问"},
    "application_event": {"label": "推荐流程事件", "group": "推荐流程", "desc": "推荐单流转事件：从哪个阶段到哪个阶段、操作人类型/ID、说明、元数据（JSON）"},
    "interview": {"label": "面试", "group": "面试 / Offer / 质保", "desc": "面试安排与反馈：轮次、面试官、时间、地点/会议链接、状态、AI 结构化反馈与原文"},
    "offer": {"label": "Offer", "group": "面试 / Offer / 质保", "desc": "Offer：版本、基本薪资×月数、奖金、股权、福利、入职日期、状态、发送/回复时间、备注"},
    "warranty": {"label": "质保", "group": "面试 / Offer / 质保", "desc": "入职后质保：质保天数、起止日期、状态、回访检查点（JSON）、风险等级/信号、尾款状态与金额"},
    "memory_atom": {"label": "记忆原子", "group": "记忆与 AI", "desc": "记忆原子：按客户/岗位/候选人/推荐单沉淀的事实（内容、结构化数据、标签层级、来源、关联 ID、向量化状态）"},
    "ai_conversation": {"label": "AI 对话", "group": "记忆与 AI", "desc": "主控 AI 对话会话：用户、标题、创建/更新时间"},
    "ai_message": {"label": "AI 对话消息", "group": "记忆与 AI", "desc": "对话消息：角色（user/assistant）、内容、本轮执行的底座动作（JSON）"},
    "ai_daily_brief": {"label": "每日早报", "group": "记忆与 AI", "desc": "每日首次打开的主控早报：用户+日期、对应会话、早报内容"},
    "user": {"label": "用户", "group": "账号与权限", "desc": "系统账号：用户名、密码哈希（已脱敏）、显示名、联系方式、启用/超管标记"},
    "role": {"label": "角色", "group": "账号与权限", "desc": "角色：名称、说明、数据范围（all/self）"},
    "permission": {"label": "权限", "group": "账号与权限", "desc": "权限点：code、名称、所属模块"},
    "user_role": {"label": "用户角色关联", "group": "账号与权限", "desc": "用户 ↔ 角色 多对多关联"},
    "role_permission": {"label": "角色权限关联", "group": "账号与权限", "desc": "角色 ↔ 权限 多对多关联"},
    "login_session": {"label": "登录会话", "group": "账号与权限", "desc": "登录会话：token（已脱敏）、过期时间、IP、User-Agent、是否吊销"},
    "audit_log": {"label": "审计日志", "group": "系统与审计", "desc": "审计日志：谁在何时对什么资源做了什么（动作、资源类型/ID、详情 JSON、IP、操作者类型）"},
    "rate_limit": {"label": "限流计数", "group": "系统与审计", "desc": "接口限流计数窗口：key、次数、窗口开始时间/秒数、上限"},
}

_TABLE_MASK_COLUMNS: dict[str, set[str]] = {
    "user": {"password_hash"},
    "login_session": {"token"},
}

_RESUME_FTS_SHADOW = {"resume_fts_config", "resume_fts_content", "resume_fts_data", "resume_fts_docsize", "resume_fts_idx"}


async def _visible_table_names(db: AsyncSession) -> list[str]:
    rows = (await db.execute(text(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ))).all()
    return [str(r[0]) for r in rows if str(r[0]) not in _RESUME_FTS_SHADOW]


@router.get("/tables", summary="数据表清单（SQLite 只读）")
async def list_tables(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("admin:audit")),
):
    names = await _visible_table_names(db)
    tables: list[dict] = []
    total_rows = 0
    for name in names:
        meta = _TABLE_META.get(name, {"label": name, "group": "其他", "desc": ""})
        try:
            cnt = int((await db.execute(text(f'SELECT COUNT(*) FROM "{name}"'))).scalar() or 0)
            cols = (await db.execute(text(f'PRAGMA table_info("{name}")'))).all()
        except Exception:  # noqa: BLE001
            cnt, cols = 0, []
        total_rows += cnt
        tables.append({
            "name": name, "label": meta["label"], "group": meta["group"], "desc": meta["desc"],
            "rows": cnt, "columns": len(cols),
        })
    tables.sort(key=lambda x: (_GROUP_ORDER.index(x["group"]) if x["group"] in _GROUP_ORDER else 99, -int(x["rows"]), x["name"]))
    vectors: list[dict] = []
    try:
        from backend.vectors.milvus_client import get_client
        from backend.vectors.collections import COLLECTIONS
        mv = get_client()
        for cname, spec in COLLECTIONS.items():
            try:
                stats = mv.get_collection_stats(cname) if mv.has_collection(cname) else {}
                vrows = int(stats.get("row_count") or 0)
            except Exception:  # noqa: BLE001
                vrows = -1
            vectors.append({
                "name": cname, "desc": spec.get("description", ""),
                "rows": vrows, "fields": len(spec.get("fields", [])),
            })
    except Exception:  # noqa: BLE001
        vectors = []
    return {
        "database": "sqlite", "source": "data/orion.db", "readonly": True,
        "table_count": len(tables), "total_rows": total_rows, "groups": _GROUP_ORDER,
        "tables": tables,
        "vectors": vectors,
        "masked_columns": {k: sorted(v) for k, v in _TABLE_MASK_COLUMNS.items()},
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/tables/{name}", summary="单表字段与数据（SQLite 只读，凭据列脱敏）")
async def table_detail(
    name: str,
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("admin:audit")),
):
    names = await _visible_table_names(db)
    if name not in names:
        raise HTTPException(404, "数据表不存在")
    meta = _TABLE_META.get(name, {"label": name, "group": "其他", "desc": ""})
    col_rows = (await db.execute(text(f'PRAGMA table_info("{name}")'))).all()
    columns = [{"name": str(r[1]), "type": str(r[2] or ""), "notnull": bool(r[3]), "pk": bool(r[5])} for r in col_rows]
    total = int((await db.execute(text(f'SELECT COUNT(*) FROM "{name}"'))).scalar() or 0)
    try:
        data = (await db.execute(text(f'SELECT * FROM "{name}" ORDER BY rowid DESC LIMIT :lim'), {"lim": limit})).all()
    except Exception:  # noqa: BLE001 — 没有 rowid 的表退回自然顺序
        data = (await db.execute(text(f'SELECT * FROM "{name}" LIMIT :lim'), {"lim": limit})).all()
    rows: list[list] = []
    for rec in data:
        vals = []
        for v in rec:
            if isinstance(v, (bytes, bytearray, memoryview)):
                vals.append(f"<{len(bytes(v))} bytes>")
            else:
                vals.append(v)
        rows.append(vals)
    mask = _TABLE_MASK_COLUMNS.get(name, set())
    masked = [c["name"] for c in columns if c["name"] in mask]
    if masked:
        idxs = [i for i, c in enumerate(columns) if c["name"] in mask]
        for r in rows:
            for i in idxs:
                if r[i] is not None:
                    r[i] = "••••••"
    return {
        "name": name, "label": meta["label"], "group": meta["group"], "desc": meta["desc"], "readonly": True,
        "columns": columns, "rows": rows, "total": total, "limit": limit,
        "truncated": total > len(rows), "masked_columns": masked,
    }
