"""
全病程管理 AI Agent —— FastAPI 主入口。

启动：
  cd /home/user/WCDM‌
  python -m uvicorn app.main:app --host 0.0.0.0 --port 8020
入口：
  http://<host>:8020/?p_id=80005483
"""
from __future__ import annotations

import logging
import threading

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from app.config import settings
from app.db.connection import SessionLocal, init_db
from app.services.mongo_log_service import get_writer, shutdown_writer
from app.services.ooh_outbox_service import retry_pending_outbox
from app.web.middleware.audit import AuditMiddleware
from app.web.routes.api import router as api_router
from app.web.routes.openapi import router as openapi_router
from app.web.routes.pages import router as page_router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

# 后台调度器（单进程 BackgroundScheduler，随应用生命周期启停）
_scheduler = None


app = FastAPI(title="全病程管理 AI Agent", version="1.0.0")

# 会话中间件：需求 1 的 p_id 存储载体（签名 cookie，防篡改）
app.add_middleware(SessionMiddleware, secret_key="wcdm-session-secret-2026", same_site="lax")
# 最后添加 = 最外层执行，可在 Session 读取后记录身份，并捕获未处理异常。
app.add_middleware(AuditMiddleware)


@app.on_event("startup")
def _startup() -> None:
    get_writer().start()
    init_db()  # 补缺建表，不动既有表
    # 幂等内置标准量表库（HADS/PSQI/症状自评），供量表任务模块使用
    from app.db.connection import SessionLocal
    from app.services.scale_seed import ensure_seed_scales
    from app.services.doctor_seed import ensure_seed_doctors

    with SessionLocal() as db:
        added = ensure_seed_scales(db)
        doc_added = ensure_seed_doctors(db)
    if added:
        logger.info("内置标准量表库初始化：新增 %s 个量表", added)
    if doc_added:
        logger.info("内置医生账号初始化：新增 %s 个医生", doc_added)

    _start_auto_refresh_scheduler()
    logger.info("WCDM Agent 启动完成，端口 %s", settings.server.port)


def run_ooh_outbox_retry() -> dict[str, int]:
    """定时重试到期 OOH outbox 事件；异常交由调度器记录。"""
    db = SessionLocal()
    try:
        return retry_pending_outbox(db)
    finally:
        db.close()


def _start_auto_refresh_scheduler() -> None:
    """启动计划刷新与 OOH outbox 重试调度。"""
    global _scheduler
    from apscheduler.schedulers.background import BackgroundScheduler
    from apscheduler.triggers.cron import CronTrigger
    from apscheduler.triggers.interval import IntervalTrigger

    from app.services.auto_refresh_service import run_scheduled_refresh

    def _delayed_catchup() -> None:
        # 启动补跑：服务重启后若已有计划过期，不必等到下一个定时点
        try:
            run_scheduled_refresh()
        except Exception:
            logger.exception("[auto-refresh] 启动补跑失败")

    _scheduler = BackgroundScheduler(timezone="Asia/Shanghai")
    _scheduler.add_job(
        run_scheduled_refresh,
        CronTrigger(hour=0, minute=30),
        id="daily_plan_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    _scheduler.add_job(
        run_ooh_outbox_retry,
        IntervalTrigger(minutes=5),
        id="ooh_outbox_retry",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    _scheduler.start()
    threading.Timer(120, _delayed_catchup).start()
    logger.info("[scheduler] 已启动计划刷新与每 5 分钟 OOH outbox 重试")


@app.on_event("shutdown")
def _shutdown() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
    shutdown_writer()


app.mount(
    "/static",
    StaticFiles(directory=str(settings.project_root / "app" / "web" / "static")),
    name="static",
)
app.include_router(page_router)
app.include_router(api_router)
app.include_router(openapi_router)


@app.get("/healthz")
def healthz():
    return {"status": "ok"}
