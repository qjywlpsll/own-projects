"""匹配搜索底座④：向量召回 + 关键词召回 + 标签召回 → 融合排序（hybrid）。
纯读，不写任何表。
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from sqlalchemy import select, or_
from sqlalchemy.ext.asyncio import AsyncSession

from backend.vectors.milvus_client import search as milvus_search
from backend.vectors.embed import embed_query
from backend.services.keyword_service import search_fts
from backend.db.models import Candidate, CandidateTag, ResumeFile

logger = logging.getLogger(__name__)

VECTOR_WEIGHT = 0.5
KEYWORD_WEIGHT = 0.3
TAG_WEIGHT = 0.2


async def vector_search(
    db: AsyncSession,
    query_text: str,
    *,
    purchased_by_client_id: int,
    limit: int = 50,
) -> list[dict]:
    """纯向量语义搜索 resume_chunks，返回候选 candidate_id + distance。

    硬约束：expr 强制注入 purchased_by_client_ids 过滤。
    """
    if not query_text or not query_text.strip():
        return []

    vec = embed_query(query_text)

    # resume_chunks 的 purchased_by_client_ids 是 ARRAY<INT64>
    # 自有渠道（purchased_by_client_id IS NULL）插入时数组为空 = 全客户可见；
    # 客户购买的简历数组只含该客户 id。expr 在底座内部强制注入，调用方不可绕过。
    cid = int(purchased_by_client_id or 0)
    expr = (
        "((array_length(purchased_by_client_ids) == 0) "
        "or array_contains(purchased_by_client_ids, {cid})) "
        "and status == \"active\""
    ).format(cid=cid)

    results = milvus_search(
        collection="resume_chunks",
        query_vector=vec,
        expr=expr,
        limit=limit,
    )

    # 去重（按 candidate_id），累计最高分
    seen: dict[int, dict] = {}
    for hit in results:
        cid = hit.get("candidate_id", 0)
        dist = hit.get("distance", 0.0)
        if cid in seen:
            if dist > seen[cid]["score"]:
                seen[cid]["score"] = dist
        else:
            seen[cid] = {"candidate_id": cid, "score": dist, "source": "vector"}
    return sorted(seen.values(), key=lambda x: x["score"], reverse=True)[:limit]


async def keyword_search(
    db: AsyncSession,
    query_text: str,
    *,
    purchased_by_client_id: int,
    limit: int = 50,
) -> list[dict]:
    """关键词 FTS5 搜索，返回 candidate_id 列表，score 归一化为 [0,1]。
    简历隔离依赖 FTS5 SQL 层过滤。
    """
    cids = await search_fts(
        db, query_text,
        purchased_by_client_id=purchased_by_client_id,
        limit=limit,
    )
    out = []
    for i, cid in enumerate(cids):
        # 排名靠前 = score 高
        score = 1.0 - (i / max(len(cids), 1)) * 0.5
        out.append({"candidate_id": cid, "score": score, "source": "keyword"})
    return out


async def tag_search(
    db: AsyncSession,
    query_text: str,
    *,
    purchased_by_client_id: int,
    limit: int = 50,
) -> list[dict]:
    """标签搜索：对 CandidateTag 做 LIKE 匹配 + 简历隔离。"""
    if not query_text or not query_text.strip():
        return []

    # 构建标签 LIKE 条件：对查询做 jieba 分词，任一词命中标签值即可
    q = query_text.strip()
    try:
        import jieba as _j
    except ImportError:
        import jieba_fast as _j
    tokens: list[str] = []
    for t in list(_j.cut_for_search(q)) + q.split():
        t = t.strip()
        if len(t) >= 2 and t not in tokens:
            tokens.append(t)
    if not tokens:
        tokens = [q]
    tokens = tokens[:12]
    like_any = or_(*[CandidateTag.tag_value.like(f"%{t}%") for t in tokens])
    like_any = or_(like_any, CandidateTag.tag_key.like(f"%{q}%"))

    stmt = (
        select(CandidateTag.candidate_id, CandidateTag.confidence)
        .join(Candidate, Candidate.id == CandidateTag.candidate_id)
        .where(
            like_any,
            Candidate.is_deleted == False,
            or_(
                Candidate.purchased_by_client_id == purchased_by_client_id,
                Candidate.purchased_by_client_id.is_(None),
            ),
        )
        .limit(limit)
    )
    result = await db.execute(stmt)
    rows = result.all()

    out = []
    seen: set[int] = set()
    for cid, conf in rows:
        if cid in seen:
            continue
        seen.add(cid)
        out.append({"candidate_id": cid, "score": float(conf or 0.8), "source": "tag"})
    return out


async def hybrid_search(
    db: AsyncSession,
    query_text: str,
    *,
    purchased_by_client_id: int,
    limit: int = 50,
    vector_weight: float = VECTOR_WEIGHT,
    keyword_weight: float = KEYWORD_WEIGHT,
    tag_weight: float = TAG_WEIGHT,
) -> list[dict]:
    """混合搜索：三路召回 + 加权融合排序。

    权重默认：向量0.5 / 关键词0.3 / 标签0.2。
    返回排序后的 candidate_id 列表 + 分数 + 来源标记。
    """
    # 三路召回串行执行：同一个 AsyncSession 不能被 asyncio.gather 并发使用
    # （主控底座执行时处于事务/savepoint 中，并发使用会触发 IllegalStateChangeError）
    v_results = await vector_search(db, query_text, purchased_by_client_id=purchased_by_client_id, limit=limit)
    k_results = await keyword_search(db, query_text, purchased_by_client_id=purchased_by_client_id, limit=limit)
    t_results = await tag_search(db, query_text, purchased_by_client_id=purchased_by_client_id, limit=limit)

    # 融合：按 candidate_id 加权求和
    merged: dict[int, dict] = {}

    def _merge(results: list[dict], weight: float, source: str):
        for r in results:
            cid = r["candidate_id"]
            s = r["score"] * weight
            if cid in merged:
                merged[cid]["score"] += s
                merged[cid]["sources"].add(source)
            else:
                merged[cid] = {"candidate_id": cid, "score": s, "sources": {source}}

    _merge(v_results, vector_weight, "vector")
    _merge(k_results, keyword_weight, "keyword")
    _merge(t_results, tag_weight, "tag")

    sorted_results = sorted(merged.values(), key=lambda x: x["score"], reverse=True)

    # 关系层兜底过滤（商业底线）：融合结果再按候选人归属校验一次
    if sorted_results:
        ids = [r["candidate_id"] for r in sorted_results]
        ok_stmt = select(Candidate.id).where(
            Candidate.id.in_(ids),
            Candidate.is_deleted == False,
            or_(
                Candidate.purchased_by_client_id.is_(None),
                Candidate.purchased_by_client_id == purchased_by_client_id,
            ),
        )
        allowed = set((await db.execute(ok_stmt)).scalars().all())
        sorted_results = [r for r in sorted_results if r["candidate_id"] in allowed]
    sorted_results = sorted_results[:limit]

    # 转为可序列化
    for r in sorted_results:
        r["sources"] = list(r["sources"])

    return sorted_results


async def get_candidate_details(
    db: AsyncSession,
    candidate_ids: list[int],
) -> dict[int, dict]:
    """批量获取候选人详情（用于搜索结果展示）。"""
    if not candidate_ids:
        return {}

    stmt = select(Candidate).where(Candidate.id.in_(candidate_ids))
    result = await db.execute(stmt)
    rows = result.scalars().all()

    out = {}
    for c in rows:
        out[c.id] = {
            "id": c.id,
            "name": c.name,
            "current_company": c.current_company,
            "current_title": c.current_title,
            "years_experience": c.years_experience,
            "education": c.education,
            "city": c.city,
            "expected_salary": c.expected_salary,
            "status": c.status,
            "tags": [],
        }

    # 批量拿 tags
    if out:
        tag_stmt = select(CandidateTag).where(CandidateTag.candidate_id.in_(list(out.keys())))
        tag_result = await db.execute(tag_stmt)
        for tag in tag_result.scalars().all():
            if tag.candidate_id in out:
                out[tag.candidate_id]["tags"].append({
                    "key": tag.tag_key,
                    "value": tag.tag_value,
                    "confidence": tag.confidence,
                    "confirmed": tag.confirmed_by_human,
                })

    return out
