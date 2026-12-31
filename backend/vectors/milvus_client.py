"""Milvus 连接管理 + CRUD（4 Collection）"""
from __future__ import annotations

import logging
from typing import Any

from pymilvus import MilvusClient

from backend.config import settings
from backend.vectors.collections import COLLECTIONS, ensure_collections

logger = logging.getLogger(__name__)

_client: MilvusClient | None = None


def get_client() -> MilvusClient:
    global _client
    if _client is None:
        _client = MilvusClient(uri="http://{}:{}".format(settings.milvus_host, settings.milvus_port))
        ensure_collections(_client)
        logger.info("milvus: connected to %s:%d", settings.milvus_host, settings.milvus_port)
    return _client


def health() -> bool:
    try:
        get_client().list_collections()
        return True
    except Exception:
        return False


_RESUME_OUTPUT = ["id", "candidate_id", "resume_file_id", "chunk_index", "section", "text",
                  "purchased_by_client_ids", "owner_id", "status"]
_JOB_OUTPUT = ["id", "job_id", "client_id", "chunk_index", "section", "text", "owner_id", "status"]
_CLIENT_OUTPUT = ["id", "client_id", "chunk_index", "section", "text", "owner_id", "status"]
_FEEDBACK_OUTPUT = ["id", "application_id", "job_id", "client_id", "chunk_index",
                    "feedback_type", "text", "owner_id", "status"]

_OUTPUT_MAP = {
    "resume_chunks": _RESUME_OUTPUT,
    "job_chunks": _JOB_OUTPUT,
    "client_profile": _CLIENT_OUTPUT,
    "feedback_patterns": _FEEDBACK_OUTPUT,
}


def insert_batch(collection: str, rows: list[dict]) -> int:
    if not rows:
        return 0
    c = get_client()
    if not c.has_collection(collection):
        ensure_collections(c)
    c.insert(collection, rows)
    c.flush(collection)
    c.load_collection(collection)
    return len(rows)


def search(
    collection: str,
    query_vector: list[float],
    expr: str = "",
    limit: int = 50,
    output_fields: list[str] | None = None,
) -> list[dict]:
    c = get_client()
    if not c.has_collection(collection):
        return []
    if output_fields is None:
        output_fields = _OUTPUT_MAP.get(collection, _RESUME_OUTPUT)
    res = c.search(
        collection,
        data=[query_vector],
        anns_field="vector",
        filter=expr or "",
        limit=limit,
        output_fields=output_fields,
    )
    out: list[dict] = []
    for hit in res[0]:
        item: dict[str, Any] = {"id": hit["id"], "distance": float(hit["distance"])}
        item.update(hit.get("entity", {}))
        out.append(item)
    return out


def query(collection: str, expr: str, limit: int = 100,
          output_fields: list[str] | None = None) -> list[dict]:
    c = get_client()
    if not c.has_collection(collection):
        return []
    return c.query(collection, filter=expr,
                   output_fields=output_fields or _OUTPUT_MAP.get(collection, []),
                   limit=limit)


def delete_by_expr(collection: str, expr: str) -> int:
    c = get_client()
    if not c.has_collection(collection):
        return 0
    return c.delete(collection, filter=expr)


def count(collection: str) -> int:
    c = get_client()
    if not c.has_collection(collection):
        return 0
    res = c.query(collection, filter="", output_fields=["count(*)"])
    return int(res[0]["count(*)"]) if res else 0