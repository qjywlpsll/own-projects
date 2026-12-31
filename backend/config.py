"""ORION 全局配置"""
import os

from pydantic import Field
from pydantic_settings import BaseSettings
from pathlib import Path


def _default_llm_key() -> str:
    """LLM_API_KEY 未配置时回退到 DEEPSEEK_API_KEY（用户级环境变量）。"""
    return os.environ.get("DEEPSEEK_API_KEY", "")


class Settings(BaseSettings):
    # 数据库
    database_url: str = "sqlite+aiosqlite:///./data/orion.db"

    # Milvus 向量库
    milvus_host: str = "localhost"
    milvus_port: int = 19530

    # 嵌入模型
    embed_model: str = "BAAI/bge-small-zh-v1.5"
    embed_dim: int = 512

    # LLM
    llm_provider: str = "deepseek"
    llm_base_url: str = "https://api.deepseek.com/v1"
    llm_model: str = "deepseek-chat"
    llm_api_key: str = Field(default_factory=_default_llm_key)

    # 安全
    secret_key: str = "orion-dev-secret"
    session_ttl_hours: int = 24

    # 文件
    upload_dir: str = "./data/uploads"

    class Config:
        env_file = ".env"
        extra = "ignore"


settings = Settings()

# 确保目录存在
Path(settings.upload_dir).mkdir(parents=True, exist_ok=True)
Path("data").mkdir(parents=True, exist_ok=True)
