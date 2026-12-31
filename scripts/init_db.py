"""初始化数据库（建表+种子）"""
import asyncio
import sys
sys.path.insert(0, ".")
from backend.db.init_db import run_init

if __name__ == "__main__":
    asyncio.run(run_init())
