"""嵌入：bge-small-zh-v1.5 优先，失败 fallback jieba+hash 伪向量。
输出固定 dim=512，保证 Milvus schema 不炸。
"""
from __future__ import annotations

import hashlib
import logging

from backend.config import settings

logger = logging.getLogger(__name__)

_ST_MODEL = None
_ST_FAILED = False
_JIEBA_LOADED = False


_MODEL_ALIASES = {
    "bge-small-zh-v1.5": "BAAI/bge-small-zh-v1.5",
}


def _local_model_path() -> str:
    """把配置的模型名解析为本地缓存快照路径（离线可用），解析不到就返回原名。"""
    name = _MODEL_ALIASES.get(settings.embed_model, settings.embed_model)
    try:
        from huggingface_hub import snapshot_download
        return snapshot_download(name, local_files_only=True)
    except Exception:
        return name


def _load_st():
    global _ST_MODEL, _ST_FAILED
    if _ST_FAILED:
        return
    if _ST_MODEL is not None:
        return
    try:
        from sentence_transformers import SentenceTransformer
        path = _local_model_path()
        _ST_MODEL = SentenceTransformer(path, local_files_only=True, device="cpu")
        logger.info("embed: sentence-transformers loaded, model=%s", path)
    except Exception as e:
        _ST_FAILED = True
        logger.warning("embed: sentence-transformers unavailable (%s), fallback to jieba+hash", e)


def _ensure_jieba():
    global _JIEBA_LOADED
    if _JIEBA_LOADED:
        return
    try:
        import jieba_fast as _jieba_mod
    except ImportError:
        import jieba as _jieba_mod
    _ensure_jieba._jieba = _jieba_mod
    _JIEBA_LOADED = True
    logger.info("embed: jieba loaded for fallback")


def _fallback_embed(text: str, dim: int = 512) -> list[float]:
    _ensure_jieba()
    words = list(_ensure_jieba._jieba.cut(text))
    vec = [0.0] * dim
    for i, w in enumerate(words):
        h = hashlib.sha256((w + str(i)).encode()).digest()
        for j in range(dim):
            byte_val = h[j % len(h)]
            vec[j] += ((byte_val - 127.5) / 127.5) * 0.1
    norm = sum(v * v for v in vec) ** 0.5
    if norm > 0:
        vec = [v / norm for v in vec]
    return vec


def embed_texts(texts: list[str], batch_size: int = 16) -> list[list[float]]:
    if not texts:
        return []
    _load_st()
    if _ST_MODEL is not None:
        try:
            vecs = _ST_MODEL.encode(texts, normalize_embeddings=True,
                                    batch_size=batch_size, show_progress_bar=False)
            return [v.tolist() for v in vecs]
        except Exception as e:
            logger.warning("embed: ST encode failed (%s), fallback", e)
    return [_fallback_embed(t, settings.embed_dim) for t in texts]


def embed_query(q: str) -> list[float]:
    return embed_texts([q])[0]


def is_st_available() -> bool:
    _load_st()
    return _ST_MODEL is not None