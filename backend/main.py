"""ORION · AI 原生招聘系统 —— FastAPI 入口"""
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from backend.infra.exceptions import OrionError, orion_error_handler


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 启动：建表 + 种子
    from backend.db.init_db import run_init
    await run_init()
    yield
    # 关闭


app = FastAPI(
    title="猎户座 ORION · AI 原生招聘系统",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_exception_handler(OrionError, orion_error_handler)

# 静态文件（前端）
import pathlib as _pl
_STATIC_DIR = _pl.Path(__file__).parent / "static"
_STATIC_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")


# ── 路由注册 ──
def register_routes():
    from backend.api import auth, clients, jobs, candidates, applications
    from backend.api import interviews, offers, warranty, search, reports
    from backend.api import todos, memory, admin
    from backend.api import ai

    app.include_router(auth.router, prefix="/api/auth", tags=["认证"])
    app.include_router(clients.router, prefix="/api/clients", tags=["客户管理"])
    app.include_router(jobs.router, prefix="/api/jobs", tags=["岗位管理"])
    app.include_router(candidates.router, prefix="/api/candidates", tags=["候选人"])
    app.include_router(applications.router, prefix="/api/applications", tags=["推荐流程"])
    app.include_router(interviews.router, prefix="/api/interviews", tags=["面试管理"])
    app.include_router(offers.router, prefix="/api/offers", tags=["Offer管理"])
    app.include_router(warranty.router, prefix="/api/warranty", tags=["质保管理"])
    app.include_router(search.router, prefix="/api/search", tags=["匹配搜索"])
    app.include_router(reports.router, prefix="/api/reports", tags=["复盘报告"])
    app.include_router(todos.router, prefix="/api/todos", tags=["待办"])
    app.include_router(memory.router, prefix="/api/memory", tags=["记忆存取"])
    app.include_router(admin.router, prefix="/api/admin", tags=["系统管理"])
    app.include_router(ai.router, prefix="/api/ai", tags=["AI 主控"])


register_routes()


from fastapi.responses import RedirectResponse


@app.get("/", include_in_schema=False)
async def index():
    return RedirectResponse("/static/index.html")


@app.get("/api/health")
async def health():
    milvus_ok = False
    try:
        from backend.vectors.milvus_client import health as milvus_health
        milvus_ok = milvus_health()
    except Exception:
        milvus_ok = False
    from backend.config import settings
    return {
        "status": "ok", "service": "orion", "version": "0.1.0",
        "milvus": milvus_ok, "llm_model": settings.llm_model,
        "embed_model": settings.embed_model, "ai_enabled": bool(settings.llm_api_key),
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("backend.main:app", host="0.0.0.0", port=8000, reload=True)
