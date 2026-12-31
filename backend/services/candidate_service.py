"""候选人·简历·标签服务（底座③）

职责：CRUD + 上传简历（SHA256去重→解析→入库）+ 自动标签 + 隔离过滤。
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.config import settings
from backend.db.models import Candidate, ResumeFile, CandidateTag, ResumeView, Application
from backend.infra.exceptions import NotFoundError, DuplicateError, StateError
from backend.schemas.common import PageResult, scope_clause, resolve_sort, write_memory_atom
from backend.schemas.candidate import (
    CandidateCreate, CandidateUpdate, CandidateOut, CandidateDetail,
    CandidateTagCreate, CandidateTagUpdate, CandidateTagOut,
    ResumeFileOut, ResumeParseResult, ResumeUploadResult, ResumeUploadOptions,
    ResumeSection, ResumeViewCreate, ResumeViewOut,
    CandidateListQuery, AutoTagRequest, AutoTagResult, CandidateStats, CandidateApplicationBrief,
)
from backend.security.audit import write_audit

logger = logging.getLogger(__name__)


async def create_candidate(
    db: AsyncSession, payload: CandidateCreate,
    *, user_id: int, actor_type: str = "human", ip: str | None = None,
) -> CandidateOut:
    c = Candidate(
        name=payload.name,
        phone=payload.phone,
        email=payload.email,
        gender=payload.gender,
        birth_date=payload.birth_date,
        city=payload.city,
        current_company=payload.current_company,
        current_title=payload.current_title,
        years_experience=payload.years_experience,
        education=payload.education,
        school=payload.school,
        current_salary=payload.current_salary,
        expected_salary=payload.expected_salary,
        status=payload.status,
        source_channel=payload.source_channel,
        owner_id=user_id,
        purchased_by_client_id=payload.purchased_by_client_id,
        summary=payload.summary,
    )
    db.add(c)
    await db.flush()
    for tag in payload.tags or []:
        ct = CandidateTag(
            candidate_id=c.id, tag_key=tag.tag_key, tag_value=tag.tag_value,
            confidence=tag.confidence, source=tag.source, confirmed_by_human=tag.confirmed_by_human,
        )
        db.add(ct)
    await write_audit(db, user_id, "create", "candidate", c.id, {"name": c.name}, ip=ip, actor_type=actor_type)
    await write_memory_atom(db, entity_type="candidate", entity_id=c.id,
                            atom_type="action", content=f"创建候选人「{c.name}」",
                            source=actor_type, source_actor_id=user_id)
    await db.flush()
    return await _to_out(db, c)


async def update_candidate(
    db: AsyncSession, candidate_id: int, payload: CandidateUpdate,
    *, user_id: int, actor_type: str = "human", ip: str | None = None,
) -> CandidateOut:
    c = await _get(db, candidate_id)
    for k in ("name", "phone", "email", "gender", "birth_date", "city",
              "current_company", "current_title", "years_experience", "education",
              "school", "current_salary", "expected_salary", "status",
              "source_channel", "summary", "owner_id", "purchased_by_client_id"):
        v = getattr(payload, k, None)
        if v is not None:
            setattr(c, k, v)
    await write_audit(db, user_id, "update", "candidate", candidate_id, {"name": c.name}, ip=ip, actor_type=actor_type)
    await write_memory_atom(db, entity_type="candidate", entity_id=candidate_id,
                            atom_type="action", content=f"更新候选人「{c.name}」",
                            source=actor_type, source_actor_id=user_id)
    await db.flush()
    return await _to_out(db, c)


async def get_candidate(db: AsyncSession, candidate_id: int) -> CandidateOut:
    return await _to_out(db, await _get(db, candidate_id))


async def get_candidate_detail(db: AsyncSession, candidate_id: int) -> CandidateDetail:
    c = await _get(db, candidate_id)
    return await _to_detail(db, c)


async def list_candidates(
    db: AsyncSession,
    query: CandidateListQuery,
    *,
    user_id: int,
    is_superuser: bool = False,
    data_scope: str = "all",
) -> PageResult[CandidateOut]:
    sc = scope_clause(Candidate, user_id=user_id, is_superuser=is_superuser, data_scope=data_scope)
    stmt = select(Candidate).where(Candidate.is_deleted == False)

    # ── 简历隔离（商业底线） ──
    if query.isolation_client_id:
        cid = query.isolation_client_id
        stmt = stmt.where(
            or_(Candidate.purchased_by_client_id.is_(None),
                Candidate.purchased_by_client_id == cid)
        )
    if query.exclude_purchased:
        stmt = stmt.where(Candidate.purchased_by_client_id.is_(None))
    if query.status:
        stmt = stmt.where(Candidate.status == query.status)
    if query.city:
        stmt = stmt.where(Candidate.city == query.city)
    if query.education:
        stmt = stmt.where(Candidate.education == query.education)
    if query.min_years is not None:
        stmt = stmt.where(Candidate.years_experience >= query.min_years)
    if query.max_years is not None:
        stmt = stmt.where(Candidate.years_experience <= query.max_years)
    if query.current_company:
        stmt = stmt.where(Candidate.current_company.ilike(f"%{query.current_company}%"))
    if query.owner_id:
        stmt = stmt.where(Candidate.owner_id == query.owner_id)
    if query.only_mine and user_id:
        stmt = stmt.where(Candidate.owner_id == user_id)
    if query.keyword:
        kw = f"%{query.keyword}%"
        stmt = stmt.where(or_(
            Candidate.name.ilike(kw), Candidate.phone.ilike(kw),
            Candidate.email.ilike(kw), Candidate.current_company.ilike(kw),
            Candidate.summary.ilike(kw),
        ))
    if sc is not None:
        stmt = stmt.where(sc)

    cnt_stmt = select(func.count(Candidate.id)).where(Candidate.is_deleted == False)
    cnt_stmt = _reapply(cnt_stmt, stmt, Candidate)
    order = resolve_sort(Candidate, query.sort_by, query.sort_order, default="updated_at")
    stmt = stmt.order_by(order).offset(query.offset).limit(query.limit)
    total = (await db.execute(cnt_stmt)).scalar() or 0
    rows = (await db.execute(stmt)).scalars().all()
    outs = [await _to_out(db, c) for c in rows]
    return PageResult.build(outs, total, query.page, query.page_size)


async def delete_candidate(db: AsyncSession, candidate_id: int, *, user_id: int, ip: str | None = None) -> None:
    c = await _get(db, candidate_id)
    c.is_deleted = True
    c.deleted_at = datetime.now(timezone.utc)
    await write_audit(db, user_id, "delete", "candidate", candidate_id, {"name": c.name}, ip=ip)
    await write_memory_atom(db, entity_type="candidate", entity_id=candidate_id,
                            atom_type="action", content=f"删除候选人「{c.name}」",
                            source="human", source_actor_id=user_id)
    await db.flush()


# ── 简历上传 ──
async def upload_resume(
    db: AsyncSession,
    file_content: bytes,
    file_name: str,
    mime_type: str,
    options: ResumeUploadOptions,
    *,
    user_id: int,
    actor_type: str = "human",
    ip: str | None = None,
) -> ResumeUploadResult:
    file_hash = hashlib.sha256(file_content).hexdigest()

    # 去重
    dup_stmt = select(ResumeFile).where(
        ResumeFile.file_hash == file_hash,
        ResumeFile.candidate_id.isnot(None),
    )
    dup = (await db.execute(dup_stmt.limit(1))).scalar_one_or_none()
    if dup and not options.strict_dedup:
        c = await _get(db, dup.candidate_id)
        return ResumeUploadResult(
            candidate_id=c.id, resume_file_id=dup.id,
            is_new_candidate=False, is_new_file=False,
            duplicate_of=dup.id, file_hash=file_hash,
            file_name=dup.file_name, file_size=dup.file_size,
            parse_status=dup.parse_status,
            purchased_by_client_id=options.purchased_by_client_id,
            warnings=["该文件已存在（SHA256 相同）"] if dup else [],
        )
    if dup and options.strict_dedup:
        raise DuplicateError("简历文件", "file_hash", file_hash[:16])

    # 存文件
    upload_dir = Path(settings.upload_dir) / "resumes"
    upload_dir.mkdir(parents=True, exist_ok=True)
    store_name = f"{user_id}_{file_hash[:16]}_{file_name}"
    store_path = upload_dir / store_name
    store_path.write_bytes(file_content)

    # 候选人：已有或新建
    c: Candidate
    if options.candidate_id:
        c = await _get(db, options.candidate_id)
    else:
        name = options.name or os.path.splitext(file_name)[0]
        c = Candidate(
            name=name, owner_id=user_id,
            purchased_by_client_id=options.purchased_by_client_id,
            source_channel=options.source_channel,
        )
        db.add(c)
        await db.flush()

    rf = ResumeFile(
        candidate_id=c.id,
        file_path=str(store_path),
        file_name=file_name,
        file_hash=file_hash,
        file_size=len(file_content),
        mime_type=mime_type or "application/octet-stream",
        purchased_by_client_id=options.purchased_by_client_id,
        parse_status="pending",
        vector_status="pending",
    )
    db.add(rf)
    await db.flush()

    # 解析正文
    parsed = await _parse_file(file_content, file_name, mime_type)
    raw_text = "\n".join(s.content for s in parsed.sections if s.content)
    if options.use_ai and raw_text.strip():
        parsed = await _ai_enhance_resume(parsed, raw_text)
    parsed_text = "\n".join(s.content for s in parsed.sections if s.content)[:65535]
    rf.parsed_text = parsed_text
    rf.parse_status = "done"
    rf.parsed_at = datetime.now(timezone.utc)

    # 用解析结果补齐候选人字段（只补空值；新建候选人优先用简历里的姓名）
    is_new_candidate = options.candidate_id is None
    if is_new_candidate and parsed.name and len(parsed.name) <= 8:
        c.name = parsed.name
    for field_name in ("phone", "email", "gender", "education", "school",
                       "years_experience", "expected_salary",
                       "city", "current_company", "current_title"):
        parsed_value = getattr(parsed, field_name, None)
        if parsed_value is not None and getattr(c, field_name, None) in (None, "", 0):
            setattr(c, field_name, parsed_value)
    if parsed.summary and not c.summary:
        c.summary = parsed.summary

    warnings: list[str] = []

    # 自动标签
    tags_out: list[CandidateTagOut] = []
    if options.auto_tag:
        tags_out = await _auto_tag_simple(db, c, parsed)

    # FTS5 关键词索引（jieba 分词后写入，失败不影响上传）
    try:
        from backend.services.keyword_service import index_resume
        await index_resume(db, c.id, rf.id, parsed_text,
                           purchased_by_client_id=options.purchased_by_client_id)
    except Exception as e:
        logger.warning("upload_resume: fts index failed: %s", e)
        warnings.append(f"关键词索引失败: {e}")

    # Milvus 向量索引（切块 -> 512 维向量 -> resume_chunks）
    if options.index_vectors and parsed_text.strip():
        try:
            await _index_resume_vectors(c, rf, parsed_text, user_id=user_id)
            rf.vector_status = "done"
        except Exception as e:
            rf.vector_status = "failed"
            logger.warning("upload_resume: vector index failed: %s", e)
            warnings.append(f"向量索引失败: {e}")
    elif options.index_vectors:
        warnings.append("简历正文为空，跳过向量索引")

    await write_audit(db, user_id, "upload_resume", "candidate", c.id, {"file": file_name, "hash": file_hash[:16]}, ip=ip, actor_type=actor_type)
    await write_memory_atom(db, entity_type="candidate", entity_id=c.id,
                            atom_type="action", content=f"上传简历「{file_name}」",
                            source=actor_type, source_actor_id=user_id)
    if parsed.summary or parsed.skills or parsed.industries:
        profile_text = parsed.summary or (
            f"技能：{'、'.join(parsed.skills[:10])}" if parsed.skills else "候选人画像已提取"
        )
        await write_memory_atom(
            db, entity_type="candidate", entity_id=c.id,
            atom_type="observation", tag_level="long_term",
            content=f"候选人画像：{profile_text}"[:2000],
            structured_data={"skills": parsed.skills, "industries": parsed.industries,
                             "education": parsed.education, "years_experience": parsed.years_experience},
            source="ai" if parsed.generated_by == "ai" else "system", source_actor_id=user_id,
        )
    await db.flush()

    return ResumeUploadResult(
        candidate_id=c.id, resume_file_id=rf.id,
        is_new_candidate=is_new_candidate, is_new_file=True,
        file_hash=file_hash, file_name=file_name, file_size=len(file_content),
        parse_status="done",
        parsed=parsed,
        tags=tags_out,
        vector_status=rf.vector_status,
        purchased_by_client_id=options.purchased_by_client_id,
        warnings=warnings,
    )


async def auto_tag(db: AsyncSession, req: AutoTagRequest) -> AutoTagResult:
    c = await _get(db, req.candidate_id)
    if req.resume_file_id:
        rf = await db.get(ResumeFile, req.resume_file_id)
        if not rf or rf.candidate_id != c.id:
            raise NotFoundError("简历文件", req.resume_file_id or 0)
        text = rf.parsed_text or ""
    else:
        rfs = (await db.execute(
            select(ResumeFile).where(ResumeFile.candidate_id == c.id).order_by(ResumeFile.created_at.desc()).limit(1)
        )).scalars().all()
        text = "\n".join((f.parsed_text or "") for f in rfs)
    parsed = _parse_text(text)
    generated_by = "rule"
    if req.use_ai and text.strip():
        parsed = await _ai_enhance_resume(parsed, text)
        if parsed.generated_by == "ai":
            generated_by = "ai"
    tags = await _auto_tag_simple(db, c, parsed, overwrite=req.overwrite)
    return AutoTagResult(
        candidate_id=c.id,
        generated_by=generated_by,
        created=len(tags), updated=0, skipped=0,
        tags=tags,
    )


# ── 查看记录 ──
async def record_view(db: AsyncSession, req: ResumeViewCreate, *, user_id: int) -> ResumeViewOut:
    v = ResumeView(candidate_id=req.candidate_id, viewer_id=user_id,
                   job_id=req.job_id, purpose=req.purpose)
    db.add(v)
    await db.flush()
    return ResumeViewOut.model_validate(v)


async def get_candidate_stats(db: AsyncSession, isolation_client_id: int | None = None) -> CandidateStats:
    base = select(func.count(Candidate.id)).where(Candidate.is_deleted == False)
    if isolation_client_id:
        base = base.where(or_(Candidate.purchased_by_client_id.is_(None),
                              Candidate.purchased_by_client_id == isolation_client_id))
    total = (await db.execute(base)).scalar() or 0

    visible = total
    if isolation_client_id:
        visible = (await db.execute(
            select(func.count(Candidate.id)).where(
                Candidate.is_deleted == False,
                Candidate.purchased_by_client_id.is_(None),
            )
        )).scalar() or 0

    return CandidateStats(
        total=int((await db.execute(select(func.count(Candidate.id)).where(Candidate.is_deleted == False))).scalar() or 0),
        visible_total=visible,
        owned=int((await db.execute(
            select(func.count(Candidate.id)).where(Candidate.is_deleted == False, Candidate.purchased_by_client_id.is_(None))
        )).scalar() or 0),
        purchased=int((await db.execute(
            select(func.count(Candidate.id)).where(Candidate.is_deleted == False, Candidate.purchased_by_client_id.isnot(None))
        )).scalar() or 0),
        isolation_client_id=isolation_client_id,
    )


# ─── helpers ─────────────────────────────────────────────
async def _get(db: AsyncSession, candidate_id: int) -> Candidate:
    stmt = select(Candidate).where(Candidate.id == candidate_id, Candidate.is_deleted == False)
    row = (await db.execute(stmt)).scalar_one_or_none()
    if not row:
        raise NotFoundError("候选人", candidate_id)
    return row


async def _to_out(db: AsyncSession, c: Candidate) -> CandidateOut:
    tags = (await db.execute(select(CandidateTag).where(CandidateTag.candidate_id == c.id))).scalars().all()
    tag_outs = [CandidateTagOut.model_validate(t) for t in tags]
    tag_map: dict[str, list[str]] = {}
    for t in tags:
        tag_map.setdefault(t.tag_key, []).append(t.tag_value)

    rf_cnt = (await db.execute(
        select(func.count(ResumeFile.id)).where(ResumeFile.candidate_id == c.id)
    )).scalar() or 0
    app_cnt = (await db.execute(
        select(func.count(Application.id)).where(Application.candidate_id == c.id)
    )).scalar() or 0

    return CandidateOut(
        id=c.id, name=c.name, phone=c.phone, email=c.email,
        gender=c.gender, birth_date=c.birth_date, city=c.city,
        current_company=c.current_company, current_title=c.current_title,
        years_experience=c.years_experience, education=c.education, school=c.school,
        current_salary=c.current_salary, expected_salary=c.expected_salary,
        status=c.status or "active", source_channel=c.source_channel,
        owner_id=c.owner_id, purchased_by_client_id=c.purchased_by_client_id,
        summary=c.summary, created_at=c.created_at, updated_at=c.updated_at,
        tags=tag_outs, tag_map=tag_map,
        resume_file_count=rf_cnt, application_count=app_cnt,
    )


async def _to_detail(db: AsyncSession, c: Candidate) -> CandidateDetail:
    rfs = (await db.execute(
        select(ResumeFile).where(ResumeFile.candidate_id == c.id).order_by(ResumeFile.created_at.desc())
    )).scalars().all()
    rf_outs: list[ResumeFileOut] = []
    for f in rfs:
        preview = None
        if f.parsed_text:
            preview = f.parsed_text[:500]
        rf_outs.append(ResumeFileOut(
            id=f.id, candidate_id=f.candidate_id,
            file_name=f.file_name, file_path=f.file_path,
            file_hash=f.file_hash, file_size=f.file_size or 0,
            mime_type=f.mime_type,
            parse_status=f.parse_status or "pending", parsed_at=f.parsed_at,
            vector_status=f.vector_status or "pending",
            purchased_by_client_id=f.purchased_by_client_id,
            created_at=f.created_at,
            text_preview=preview,
        ))
    apps = (await db.execute(
        select(Application).where(Application.candidate_id == c.id).order_by(Application.created_at.desc()).limit(20)
    )).scalars().all()
    app_briefs: list[CandidateApplicationBrief] = [
        CandidateApplicationBrief(
            id=a.id, job_id=a.job_id, stage=a.stage or "screening",
            status=a.status or "active", match_score=a.match_score,
            created_at=a.created_at,
        ) for a in apps
    ]
    v_cnt = (await db.execute(
        select(func.count(ResumeView.id)).where(ResumeView.candidate_id == c.id)
    )).scalar() or 0
    base = await _to_out(db, c)
    return CandidateDetail(
        **base.model_dump(),
        resume_files=rf_outs, applications=app_briefs, view_count=v_cnt,
    )


def _reapply(count_base: Any, filter_stmt: Any, model: Any) -> Any:
    if not hasattr(filter_stmt, "whereclause"):
        return count_base
    for clause in (filter_stmt.whereclause.operands if hasattr(filter_stmt.whereclause, "operands")
                   else [filter_stmt.whereclause]):
        if clause is not None and not isinstance(clause, bool):
            count_base = count_base.where(clause)
    return count_base


async def _parse_file(content: bytes, file_name: str, mime_type: str) -> ResumeParseResult:
    """解析简历文件正文。支持 PDF/DOCX/TXT。"""
    text = ""
    fn_lower = file_name.lower()
    try:
        if fn_lower.endswith(".pdf"):
            try:
                import fitz  # pymupdf
                doc = fitz.open(stream=content, filetype="pdf")
                pages = []
                for page in doc:
                    pages.append(page.get_text())
                text = "\n".join(pages)
            except Exception:
                try:
                    import pdfplumber
                    with pdfplumber.open(content) as pdf:
                        pages = [p.extract_text() or "" for p in pdf.pages]
                    text = "\n".join(pages)
                except Exception:
                    text = "[PDF 解析失败]"
        elif fn_lower.endswith(".docx"):
            try:
                from docx import Document
                from io import BytesIO
                doc = Document(BytesIO(content))
                text = "\n".join(p.text for p in doc.paragraphs)
            except Exception:
                text = "[DOCX 解析失败]"
        else:
            try:
                text = content.decode("utf-8")
            except Exception:
                text = content.decode("gbk", errors="replace")
    except Exception as e:
        text = f"[解析异常: {e}]"

    return _parse_text(text)


def _parse_text(text: str) -> ResumeParseResult:
    sections = [
        ResumeSection(section="personal_info", content=text[:30000]),
    ]
    result = ResumeParseResult(
        text_length=len(text),
        sections=sections,
        generated_by="rule",
    )
    # 简单正则抽取姓名
    m = re.search(r'(?:姓名|名字)[\s：:]*([^\s]{2,4})', text)
    if m:
        result.name = m.group(1).strip()
    m = re.search(r'(?:电话|手机|联系方式)[\s：:]*(\d[\d\- ]{7,15})', text)
    if m:
        result.phone = re.sub(r'[\s\-]', '', m.group(1))
    m = re.search(r'[\w.+-]+@[\w-]+\.[\w.]+', text)
    if m:
        result.email = m.group(0)
    m = re.search(r'(?:学历|教育)[\s：:]*(本科|硕士|博士|大专|研究生)', text)
    if m:
        result.education = m.group(1)
    m = re.search(r'(?:毕业院校|学校)[\s：:]*(\S{2,30}(?:大学|学院))', text)
    if m:
        result.school = m.group(1)
    m = re.search(r'(\d+)\s*(?:年|年以上)', text)
    if m:
        result.years_experience = int(m.group(1))
    # 薪资
    m = re.search(r'期望薪资[\s：:]*(?:税前)?(\d+)\s*[kK千]', text)
    if m:
        result.expected_salary = float(m.group(1)) * 1000
    return result


async def _auto_tag_simple(db: AsyncSession, c: Candidate, parsed: ResumeParseResult | None,
                           *, overwrite: bool = False) -> list[CandidateTagOut]:
    """规则打标签并落库（幂等：已有相同 tag_key+tag_value 跳过；overwrite 只清 AI 未确认标签）。"""
    text = ""
    if parsed:
        text = "\n".join(s.content for s in (parsed.sections or []) if hasattr(s, "content"))
    if not text:
        return []

    if overwrite:
        from sqlalchemy import delete
        await db.execute(
            delete(CandidateTag).where(
                CandidateTag.candidate_id == c.id,
                CandidateTag.source == "ai",
                CandidateTag.confirmed_by_human == False,
            )
        )

    existing = (await db.execute(
        select(CandidateTag).where(CandidateTag.candidate_id == c.id)
    )).scalars().all()
    seen = {(t.tag_key, t.tag_value) for t in existing}

    candidates: list[dict] = []

    skill_keywords = [
        ("Java", "skill"), ("Python", "skill"), ("JavaScript", "skill"), ("TypeScript", "skill"),
        ("Go", "skill"), ("C++", "skill"), ("React", "skill"), ("Vue", "skill"), ("Node.js", "skill"),
        ("Spring Boot", "skill"), ("MySQL", "skill"), ("PostgreSQL", "skill"), ("Redis", "skill"),
        ("Docker", "skill"), ("Kubernetes", "skill"), ("AWS", "skill"), ("AI", "skill"),
        ("算法", "skill"), ("数据分析", "skill"), ("机器学习", "skill"), ("项目管理", "skill"),
        ("微服务", "skill"), ("分布式", "skill"), ("高并发", "skill"), ("Kafka", "skill"),
        ("Elasticsearch", "skill"), ("React Native", "skill"), ("Linux", "skill"),
    ]
    industry_keywords = [
        ("金融", "industry"), ("医疗", "industry"), ("教育", "industry"), ("电商", "industry"),
        ("游戏", "industry"), ("SaaS", "industry"), ("物流", "industry"), ("制造", "industry"),
    ]
    for kw, tk in skill_keywords:
        # 英文技能按词边界匹配，避免 Go 命中 Google 这类误判
        if kw.isascii():
            hit = re.search(r'(?<![A-Za-z0-9+#])' + re.escape(kw) + r'(?![A-Za-z0-9+#])', text, re.I)
        else:
            hit = kw in text
        if hit:
            candidates.append({"tag_key": tk, "tag_value": kw, "confidence": 0.7, "source": "ai"})
    for kw, tk in industry_keywords:
        if kw in text:
            candidates.append({"tag_key": tk, "tag_value": kw, "confidence": 0.6, "source": "ai"})
    # AI 解析出的技能 / 行业（质量高于规则关键词）
    if parsed:
        for sk in (parsed.skills or []):
            sk = (sk or "").strip()
            if sk:
                candidates.append({"tag_key": "skill", "tag_value": sk[:256], "confidence": 0.85, "source": "ai"})
        for ind in (parsed.industries or []):
            ind = (ind or "").strip()
            if ind:
                candidates.append({"tag_key": "industry", "tag_value": ind[:256], "confidence": 0.8, "source": "ai"})
    # 经验年限标签
    if c.years_experience is not None:
        level = "junior" if c.years_experience < 3 else "senior" if c.years_experience >= 5 else "mid"
        candidates.append({"tag_key": "level", "tag_value": level, "confidence": 0.8, "source": "system"})
    # 城市标签
    if c.city:
        candidates.append({"tag_key": "city", "tag_value": c.city, "confidence": 0.9, "source": "system"})

    created_rows: list[CandidateTag] = []
    for item in candidates:
        key = (item["tag_key"], item["tag_value"])
        if key in seen:
            continue
        seen.add(key)
        row = CandidateTag(
            candidate_id=c.id,
            tag_key=item["tag_key"],
            tag_value=item["tag_value"],
            confidence=item["confidence"],
            source=item["source"],
            confirmed_by_human=False,
        )
        db.add(row)
        created_rows.append(row)
    await db.flush()

    # 返回该候选人当前全部标签（新打的 + 已有的人确认标签）
    all_rows = (await db.execute(
        select(CandidateTag).where(CandidateTag.candidate_id == c.id)
    )).scalars().all()
    return [CandidateTagOut.model_validate(t) for t in all_rows]


async def _ai_enhance_resume(parsed: ResumeParseResult, text: str) -> ResumeParseResult:
    """调用 DeepSeek 解析简历并合并到规则结果上；失败时原样返回规则结果。"""
    try:
        from backend.ai.tasks import parse_resume_ai
        ai = await parse_resume_ai(text)
    except Exception as e:  # noqa: BLE001
        logger.warning("resume AI parse failed: %s", e)
        ai = None
    if not ai:
        return parsed

    def _pick(field: str, current: Any) -> Any:
        v = ai.get(field)
        if v in (None, "", []):
            return current
        if isinstance(v, str) and current:
            return current  # 规则已抽到就保留（姓名/电话这类以规则为准更稳）
        return v

    skills = list(dict.fromkeys((ai.get("skills") or []) + (parsed.skills or [])))
    industries = list(dict.fromkeys((ai.get("industries") or []) + (parsed.industries or [])))
    for t in ai.get("tags") or []:
        key = (t.get("key") or "").lower()
        val = (t.get("value") or "").strip()
        if not val:
            continue
        if "industry" in key or "行业" in key:
            if val not in industries:
                industries.append(val)
        else:
            if val not in skills:
                skills.append(val)

    return parsed.model_copy(update={
        "name": parsed.name or ai.get("name"),
        "phone": parsed.phone or ai.get("phone"),
        "email": parsed.email or ai.get("email"),
        "gender": _pick("gender", parsed.gender),
        "city": _pick("city", parsed.city),
        "education": parsed.education or ai.get("education"),
        "school": parsed.school or ai.get("school"),
        "years_experience": parsed.years_experience if parsed.years_experience is not None else ai.get("years_experience"),
        "current_company": _pick("current_company", parsed.current_company),
        "current_title": _pick("current_title", parsed.current_title),
        "current_salary": parsed.current_salary if parsed.current_salary is not None else ai.get("current_salary"),
        "expected_salary": parsed.expected_salary if parsed.expected_salary is not None else ai.get("expected_salary"),
        "skills": skills,
        "industries": industries,
        "summary": ai.get("summary") or parsed.summary,
        "generated_by": "ai",
    })


async def _index_resume_vectors(c: Candidate, rf: ResumeFile, text: str, *, user_id: int) -> int:
    """把简历正文切块并写入 Milvus resume_chunks（含隔离元数据）。"""
    from backend.vectors.chunker import resume_chunker
    from backend.vectors.embed import embed_texts
    from backend.vectors.milvus_client import insert_batch, delete_by_expr

    chunks = resume_chunker(text)
    if not chunks and text.strip():
        chunks = [{"text": text.strip()[:500], "section": "personal_info", "chunk_index": 0}]
    if not chunks:
        return 0
    vectors = embed_texts([ch["text"] for ch in chunks])
    # 同一份简历重传/重新索引时先删旧块
    try:
        delete_by_expr("resume_chunks", f"resume_file_id == {rf.id}")
    except Exception as e:
        logger.warning("vector index: delete old chunks failed: %s", e)
    locked = [] if c.purchased_by_client_id is None else [int(c.purchased_by_client_id)]
    rows = []
    for i, (ch, vec) in enumerate(zip(chunks, vectors)):
        rows.append({
            "candidate_id": int(c.id),
            "resume_file_id": int(rf.id),
            "chunk_index": int(ch.get("chunk_index", i)),
            "section": (ch.get("section") or "personal_info")[:32],
            "text": ch["text"][:65535],
            "purchased_by_client_ids": locked,
            "owner_id": int(user_id),
            "status": "active",
            "vector": vec,
        })
    return insert_batch("resume_chunks", rows)
