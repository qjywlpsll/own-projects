"""清空演示数据：删除 SQLite 库、上传文件、ORION 的 4 个 Milvus collection。

用法（必须先停掉 ORION 服务）：
    python tests/reset_demo.py
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DB_FILE = ROOT / "data" / "orion.db"
UPLOAD_DIR = ROOT / "data" / "uploads"
ORION_COLLECTIONS = ["resume_chunks", "job_chunks", "client_profile", "feedback_patterns"]


def main() -> None:
    # 1. SQLite
    for p in [DB_FILE, DB_FILE.with_name("orion.db-journal"), DB_FILE.with_name("orion.db-wal")]:
        if p.exists():
            p.unlink()
            print("removed", p)
    # 2. uploads
    if UPLOAD_DIR.exists():
        shutil.rmtree(UPLOAD_DIR, ignore_errors=True)
        print("cleaned", UPLOAD_DIR)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    # 3. Milvus 4 collections（只删 ORION 自己的，不动其它项目 collection）
    try:
        from pymilvus import MilvusClient
        mc = MilvusClient(uri="http://localhost:19530")
        for name in ORION_COLLECTIONS:
            if mc.has_collection(name):
                mc.drop_collection(name)
                print("dropped milvus collection", name)
    except Exception as e:  # noqa: BLE001
        print("[warn] Milvus cleanup skipped:", e)
    print("reset done")


if __name__ == "__main__":
    main()
