"""关键词服务：SQLite FTS5 全文检索，基于 jieba 分词。
用于简历内容的关键词搜索，不依赖 Milvus。
"""
from __future__ import annotations

import logging
import re
from typing import Optional

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

# FTS5 建表语句（只在首次调用时执行）
_CREATE_FTS_SQL = """
CREATE VIRTUAL TABLE IF NOT EXISTS resume_fts USING fts5(
    candidate_id,
    resume_file_id,
    content,
    tokenize='unicode61'
);
"""

# 不建触发器：FTS 内容必须经过 jieba 分词后写入，由 upload_resume / rebuild_index 显式维护。
# （旧版本建过触发器，会在 resume_file 更新时把分词后的内容覆盖成未分词的原文）
_DROP_LEGACY_TRIGGERS = """
DROP TRIGGER IF EXISTS resume_fts_insert;
DROP TRIGGER IF EXISTS resume_fts_update;
DROP TRIGGER IF EXISTS resume_fts_delete;
"""


async def _ensure_fts(db: AsyncSession) -> None:
    await db.execute(text(_CREATE_FTS_SQL))
    for stmt in _DROP_LEGACY_TRIGGERS.strip().split(";"):
        if stmt.strip():
            await db.execute(text(stmt))


async def index_resume(
    db: AsyncSession,
    candidate_id: int,
    resume_file_id: int,
    content: str,
    *,
    purchased_by_client_id: Optional[int] = None,
) -> None:
    """索引一份简历的内容到 FTS5 表。

    如果简历已存在则先删除再插入（幂等）。
    """
    await _ensure_fts(db)

    # 删除已有记录
    await db.execute(
        text("DELETE FROM resume_fts WHERE resume_file_id = :rid"),
        {"rid": resume_file_id},
    )

    # 分词后拼接：jieba 分词以空格分隔后再插入 FTS5
    try:
        import jieba as _j
    except ImportError:
        import jieba_fast as _j

    words = list(_j.cut_for_search(content))
    tokenized = " ".join(words)

    await db.execute(
        text(
            "INSERT INTO resume_fts(candidate_id, resume_file_id, content) "
            "VALUES (:cid, :rid, :content)"
        ),
        {"cid": candidate_id, "rid": resume_file_id, "content": tokenized},
    )
    logger.info(
        "keyword_service: indexed resume_file_id=%d, candidate_id=%d, "
        "chars=%d, tokens=%d",
        resume_file_id, candidate_id, len(content), len(words),
    )


async def search_fts(
    db: AsyncSession,
    query: str,
    *,
    purchased_by_client_id: Optional[int] = None,
    limit: int = 50,
) -> list[int]:
    """FTS5 全文搜索，返回匹配的 candidate_id 列表。

    硬约束：若传入 purchased_by_client_id，只返回该 client 购买或 NULL（自有）的简历。
    """
    await _ensure_fts(db)

    # 查询清理
    q_clean = re.sub(r'[^\w\s\u4e00-\u9fff]', ' ', query).strip()
    if not q_clean:
        return []

    # 与索引侧一致：jieba 分词后用 OR 组合（任一词命中即召回，再按 bm25 排序）
    try:
        import jieba as _j
    except ImportError:
        import jieba_fast as _j
    terms: list[str] = []
    for t in _j.cut_for_search(q_clean):
        t = t.strip()
        if t and t not in terms:
            terms.append(t)
    if not terms:
        return []
    terms = terms[:12]
    match_expr = " OR ".join('"' + t.replace('"', '') + '"' for t in terms)

    if purchased_by_client_id is not None:
        sql = text(
            "SELECT f.candidate_id FROM resume_fts f "
            "JOIN resume_file rf ON rf.id = f.resume_file_id "
            "WHERE resume_fts MATCH :match "
            "AND (rf.purchased_by_client_id = :pcid OR rf.purchased_by_client_id IS NULL) "
            "ORDER BY bm25(resume_fts) "
            "LIMIT :lim"
        )
        result = await db.execute(sql, {"match": match_expr, "pcid": purchased_by_client_id, "lim": limit})
    else:
        sql = text(
            "SELECT f.candidate_id FROM resume_fts f "
            "WHERE resume_fts MATCH :match "
            "ORDER BY bm25(resume_fts) "
            "LIMIT :lim"
        )
        result = await db.execute(sql, {"match": match_expr, "lim": limit})

    out: list[int] = []
    for row in result.fetchall():
        if row[0] not in out:
            out.append(row[0])
    return out


async def rebuild_index(db: AsyncSession) -> int:
    """全量重建 FTS 索引：清空 FTS 表，从 resume_file 重新分词写入。"""
    await _ensure_fts(db)
    await db.execute(text("DELETE FROM resume_fts"))

    from sqlalchemy import select
    from backend.db.models import ResumeFile

    result = await db.execute(
        select(ResumeFile).where(
            ResumeFile.parsed_text.isnot(None),
            ResumeFile.parsed_text != "",
        )
    )
    rows = result.scalars().all()
    count = 0
    for rf in rows:
        await index_resume(db, rf.candidate_id, rf.id, rf.parsed_text)
        count += 1
    logger.info("keyword_service: rebuild_index done, %d resume files indexed", count)
    return count
