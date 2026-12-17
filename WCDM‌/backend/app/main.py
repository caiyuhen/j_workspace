"""FastAPI 应用装配：路由注册、CORS、生命周期。"""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import agent, assess, attachments, auth, health, plans, prompts, tasks


@asynccontextmanager
async def lifespan(app: FastAPI):
    from app.config import get_settings

    scheduler = None
    if get_settings().enable_scheduler:
        from app.scheduler import build_scheduler

        scheduler = build_scheduler()
        scheduler.start()
    try:
        yield
    finally:
        if scheduler is not None:
            scheduler.shutdown(wait=False)


def create_app() -> FastAPI:
    app = FastAPI(title="全病程管理 AI-Agent", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    for module in (health, auth, plans, tasks, assess, attachments, prompts, agent):
        app.include_router(module.router)
    return app


app = create_app()
