"""4 个 Milvus Collection 的 schema 定义与确保创建"""
from __future__ import annotations

from pymilvus import DataType, MilvusClient

from backend.config import settings

COLLECTIONS = {
    "resume_chunks": {
        "description": "简历正文 + 候选人标签",
        "fields": [
            dict(name="id", dtype=DataType.INT64, is_primary=True, auto_id=True),
            dict(name="candidate_id", dtype=DataType.INT64),
            dict(name="resume_file_id", dtype=DataType.INT64),
            dict(name="chunk_index", dtype=DataType.INT64),
            dict(name="section", dtype=DataType.VARCHAR, max_length=32),
            dict(name="text", dtype=DataType.VARCHAR, max_length=65535),
            dict(name="purchased_by_client_ids", dtype=DataType.ARRAY, element_type=DataType.INT64, max_capacity=100),
            dict(name="owner_id", dtype=DataType.INT64),
            dict(name="status", dtype=DataType.VARCHAR, max_length=16),
            dict(name="vector", dtype=DataType.FLOAT_VECTOR, dim=settings.embed_dim),
        ],
        "scalar_indexes": ["candidate_id", "resume_file_id", "owner_id", "status"],
    },
    "job_chunks": {
        "description": "JD + 岗位画像",
        "fields": [
            dict(name="id", dtype=DataType.INT64, is_primary=True, auto_id=True),
            dict(name="job_id", dtype=DataType.INT64),
            dict(name="client_id", dtype=DataType.INT64),
            dict(name="chunk_index", dtype=DataType.INT64),
            dict(name="section", dtype=DataType.VARCHAR, max_length=32),
            dict(name="text", dtype=DataType.VARCHAR, max_length=65535),
            dict(name="owner_id", dtype=DataType.INT64),
            dict(name="status", dtype=DataType.VARCHAR, max_length=16),
            dict(name="vector", dtype=DataType.FLOAT_VECTOR, dim=settings.embed_dim),
        ],
        "scalar_indexes": ["job_id", "client_id", "owner_id", "status"],
    },
    "client_profile": {
        "description": "客户画像",
        "fields": [
            dict(name="id", dtype=DataType.INT64, is_primary=True, auto_id=True),
            dict(name="client_id", dtype=DataType.INT64),
            dict(name="chunk_index", dtype=DataType.INT64),
            dict(name="section", dtype=DataType.VARCHAR, max_length=32),
            dict(name="text", dtype=DataType.VARCHAR, max_length=65535),
            dict(name="owner_id", dtype=DataType.INT64),
            dict(name="status", dtype=DataType.VARCHAR, max_length=16),
            dict(name="vector", dtype=DataType.FLOAT_VECTOR, dim=settings.embed_dim),
        ],
        "scalar_indexes": ["client_id", "owner_id", "status"],
    },
    "feedback_patterns": {
        "description": "面试反馈 + 离职原因",
        "fields": [
            dict(name="id", dtype=DataType.INT64, is_primary=True, auto_id=True),
            dict(name="application_id", dtype=DataType.INT64),
            dict(name="job_id", dtype=DataType.INT64),
            dict(name="client_id", dtype=DataType.INT64),
            dict(name="chunk_index", dtype=DataType.INT64),
            dict(name="feedback_type", dtype=DataType.VARCHAR, max_length=32),
            dict(name="text", dtype=DataType.VARCHAR, max_length=65535),
            dict(name="owner_id", dtype=DataType.INT64),
            dict(name="status", dtype=DataType.VARCHAR, max_length=16),
            dict(name="vector", dtype=DataType.FLOAT_VECTOR, dim=settings.embed_dim),
        ],
        "scalar_indexes": ["application_id", "job_id", "client_id", "feedback_type", "owner_id", "status"],
    },
}


def ensure_collections(client: MilvusClient) -> None:
    for name, spec in COLLECTIONS.items():
        if client.has_collection(name):
            continue
        schema = client.create_schema(auto_id=False, enable_dynamic_field=False)
        for f in spec["fields"]:
            fcopy = dict(f)
            fname = fcopy.pop("name")
            fdtype = fcopy.pop("dtype")
            schema.add_field(fname, fdtype, **fcopy)
        index_params = client.prepare_index_params()
        index_params.add_index(field_name="vector", index_type="AUTOINDEX", metric_type="COSINE")
        for sf in spec.get("scalar_indexes", []):
            index_params.add_index(field_name=sf, index_type="AUTOINDEX")
        client.create_collection(name, schema=schema, index_params=index_params)
        client.load_collection(name)