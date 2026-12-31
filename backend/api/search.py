"""搜索 API：语义搜索 + 混合搜索"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.session import get_db
from backend.api.deps import get_current_user, require_perm
from backend.db.models import User, Candidate
from backend.services.search_service import hybrid_search, get_candidate_details
from backend.infra.exceptions import NotFoundError

router = APIRouter()


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(..., min_length=1, max_length=500, description="搜索关键词/语义查询")
    limit: int = Field(default=20, ge=1, le=100)
    vector_weight: float = Field(default=0.5, ge=0.0, le=1.0)
    keyword_weight: float = Field(default=0.3, ge=0.0, le=1.0)
    tag_weight: float = Field(default=0.2, ge=0.0, le=1.0)
    purchased_by_client_id: int | None = Field(default=None, description="客户ID，用于简历隔离；不传则不过滤")


class CandidateBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    current_company: str | None = None
    current_title: str | None = None
    years_experience: int | None = None
    education: str | None = None
    city: str | None = None
    expected_salary: float | None = None
    tags: list[dict] = []


class SearchResultItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    candidate_id: int
    score: float
    sources: list[str]
    candidate: CandidateBrief | None = None


class SearchResponse(BaseModel):
    results: list[SearchResultItem]
    total: int
    query: str


@router.post("/candidates", response_model=SearchResponse, summary="混合搜索候选人")
async def search_candidates(
    body: SearchRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """多路召回 + 加权融合排序搜索候选人。

    简历隔离：必须传入 purchased_by_client_id 或默认不过滤（仅管理员可看全部）。
    若传了 purchased_by_client_id，强制注入过滤。
    """
    await require_perm("search:use")(current_user, db)

    purchased_by_client_id = body.purchased_by_client_id

    # 调用混合搜索
    merged = await hybrid_search(
        db,
        query_text=body.query,
        purchased_by_client_id=purchased_by_client_id if purchased_by_client_id else 0,
        limit=body.limit,
        vector_weight=body.vector_weight,
        keyword_weight=body.keyword_weight,
        tag_weight=body.tag_weight,
    )

    # 批量获取候选人详情
    cids = [r["candidate_id"] for r in merged]
    details = await get_candidate_details(db, cids)

    results = []
    for r in merged:
        cid = r["candidate_id"]
        c = details.get(cid)
        brief = None
        if c:
            brief = CandidateBrief(
                id=c["id"],
                name=c["name"],
                current_company=c.get("current_company"),
                current_title=c.get("current_title"),
                years_experience=c.get("years_experience"),
                education=c.get("education"),
                city=c.get("city"),
                expected_salary=c.get("expected_salary"),
                tags=c.get("tags", []),
            )
        results.append(SearchResultItem(
            candidate_id=cid,
            score=round(r["score"], 4),
            sources=r.get("sources", []),
            candidate=brief,
        ))

    return SearchResponse(results=results, total=len(results), query=body.query)