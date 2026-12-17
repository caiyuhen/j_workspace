"""页面路由：单页应用入口。"""
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from app.config import settings
from app.web import deps

templates = Jinja2Templates(directory=str(settings.project_root / "app" / "web" / "templates"))
router = APIRouter()


@router.get("/", response_class=HTMLResponse)
def index(request: Request, p_id: int | None = None):
    """需求 1：入口可携带 ?p_id=，进入即绑定到 session。"""
    if p_id is not None:
        deps.bind_p_id(request, p_id)
    return templates.TemplateResponse(
        "index.html",
        {"request": request, "p_id": deps.bind_p_id(request), "server_port": settings.server.port},
    )


@router.get("/plan", response_class=HTMLResponse)
def plan_page(request: Request, p_id: int | None = None):
    """健康管理计划展示页；未绑定 p_id 也允许打开，由前端提示绑定。"""
    if p_id is not None:
        deps.bind_p_id(request, p_id)
    return templates.TemplateResponse(
        "plan.html",
        {"request": request, "p_id": deps.bind_p_id(request)},
    )


@router.get("/menu", response_class=HTMLResponse)
def menu_page(request: Request, p_id: int | None = None):
    """独立菜单导航页：多级菜单展示与交互，不嵌入任何其他组件。"""
    if p_id is not None:
        deps.bind_p_id(request, p_id)
    return templates.TemplateResponse(
        "menu.html",
        {"request": request, "p_id": deps.bind_p_id(request)},
    )
