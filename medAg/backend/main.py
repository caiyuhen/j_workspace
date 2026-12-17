"""
科研全流程 AI-Agent - FastAPI 后端主应用
提供 11 个功能模块的 API 接口 + 前端静态资源服务
"""
import os
import json
import asyncio
import logging
import re
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional, List, Dict, Any

from fastapi import FastAPI, HTTPException, UploadFile, File, WebSocket, WebSocketDisconnect, Request, Depends
from fastapi.responses import HTMLResponse, FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict

from sqlalchemy.orm import Session

from backend.config import settings
# DB 会话依赖：上方设置/模型路由（Depends(get_db)）在函数定义期即求值，
# 必须在这些 @app 端点之前导入，不能延后到项目管理端点区。
from backend.database.connection import get_db

logger = logging.getLogger(__name__)

# ============================================================
# Pydantic 请求/响应模型
# ============================================================

class HealthResponse(BaseModel):
    status: str
    version: str
    modules: List[str]
    # 维塔大模型探活快照（由 llm_health.llm_health_probe 后台周期采集）。
    # status 仍只反映本服务自身存活，LLM 的可用性单独放在这里，
    # 避免 LLM 抖动把容器本身判成 unhealthy。
    llm: Optional[Dict[str, Any]] = None

class ChatRequest(BaseModel):
    # model_id 与 Pydantic v2 保护命名空间 "model_" 冲突，字段名为前端既有契约不可改，
    # 故在本模型内关闭该保护，消除启动时的 UserWarning。
    model_config = ConfigDict(protected_namespaces=())

    message: str
    module: Optional[str] = "general"
    context: Optional[Dict[str, Any]] = None
    stream: Optional[bool] = False
    model_id: Optional[str] = None  # 选择使用的模型 id（多模型配置）
    conversation_id: Optional[int] = None  # 会话 ID（多会话管理）
    attachments: Optional[List[Dict[str, Any]]] = None  # 输入框附件/引用（文件、截图、网页、笔记、知识库、对话）

class CancelChatRequest(BaseModel):
    # 停止某会话正在运行的聊天生成任务（前端「停止」按钮调用）。
    conversation_id: int


class ChatResponse(BaseModel):
    reply: str
    module: str
    suggestions: List[str] = []
    data: Optional[Dict[str, Any]] = None


class RegenerateMessageRequest(BaseModel):
    model_id: Optional[str] = None
    context: Optional[Dict[str, Any]] = None

class LiteratureSearchRequest(BaseModel):
    query: str
    databases: Optional[List[str]] = ["pubmed"]
    max_results: Optional[int] = 20
    date_from: Optional[str] = None
    date_to: Optional[str] = None
    year_window: Optional[int] = None
    dedup_threshold: Optional[float] = 0.85
    depth: Optional[str] = "pro"
    filters: Optional[Dict[str, Any]] = None
    sort: Optional[str] = None

class LiteratureResolveRequest(BaseModel):
    identifiers: List[str]

class PaperReadRequest(BaseModel):
    source_type: str  # pdf | doi | text
    doi: Optional[str] = None
    text: Optional[str] = None
    file_name: Optional[str] = None

class PaperCompareRequest(BaseModel):
    papers: List[Dict[str, Any]]
    fields: Optional[List[str]] = None

class ProtocolGenerateRequest(BaseModel):
    research_idea: str
    specialty: Optional[str] = "内科"
    study_type: Optional[str] = "RCT"

class SampleSizeRequest(BaseModel):
    design_type: str  # two_means | two_proportions | survival | correlation | anova
    alpha: Optional[float] = 0.05
    power: Optional[float] = 0.80
    # two_means
    effect_size: Optional[float] = 0.5
    mean1: Optional[float] = None
    mean2: Optional[float] = None
    std: Optional[float] = None
    # two_proportions
    p1: Optional[float] = None
    p2: Optional[float] = None
    # survival
    hazard_ratio: Optional[float] = None
    median_control: Optional[float] = None
    accrual_time: Optional[float] = None
    follow_up: Optional[float] = None
    # correlation
    r: Optional[float] = None
    # anova
    num_groups: Optional[int] = None
    f_effect: Optional[float] = None
    # dropout
    dropout_rate: Optional[float] = 0.0
    # 观察性研究（真实世界研究）口径：
    # study_type 用于自动判定是否需要在 RCT 基础样本量上叠加
    # 混杂校正膨胀与倾向性评分匹配损耗；is_observational 可显式覆盖判定。
    study_type: Optional[str] = None
    is_observational: Optional[bool] = None
    confounder_r2: Optional[float] = None
    ps_match_retention: Optional[float] = None
    match_ratio: Optional[float] = None

class ProposalWriteRequest(BaseModel):
    protocol: Dict[str, Any]
    template: Optional[str] = "national_fund"  # national_fund | provincial | university

class ECRFDesignRequest(BaseModel):
    study_title: Optional[str] = None
    research_idea: Optional[str] = None
    specialty: Optional[str] = "内科"
    study_type: Optional[str] = "RCT"  # RCT | cohort | case_control | cross_sectional
    protocol: Optional[Dict[str, Any]] = None
    visit_schedule: Optional[List[Dict[str, Any]]] = None
    # 研究设计基线：终点定义、入排标准、人群、随访安排、样本量
    # eCRF 必须由这些信息推导，否则表单与方案脱耦
    endpoints: Optional[Dict[str, Any]] = None
    baseline: Optional[Dict[str, Any]] = None
    sample_size_result: Optional[Dict[str, Any]] = None
    # 用户上传的研究方案文档（pdf/docx/md）正文，由 /api/v1/attachments/upload 抽取
    # 生成 eCRF 时从中保守抽取入排标准/终点/人群/随访，只补 baseline 的空缺项
    protocol_document: Optional[Dict[str, Any]] = None

class DataManageRequest(BaseModel):
    action: str  # upload | query | validate | lock | export
    study_id: Optional[str] = None
    data: Optional[List[Dict[str, Any]]] = None
    format: Optional[str] = "json"
    # 质控参数：原模型无法传入下列字段，导致 _validate 只能用写死的成人阈值，
    # 儿科等特殊人群的真实数据会被整批判为越界
    required_fields: Optional[List[str]] = None
    baseline: Optional[Dict[str, Any]] = None          # 方案基线，用于推导年龄/生命体征范围
    qc_thresholds: Optional[Dict[str, Any]] = None     # 显式覆盖，{字段: {"min":x,"max":y}} 或 [lo, hi]
    qc_population: Optional[str] = None                # 显式配置时标注适用人群
    filters: Optional[Dict[str, Any]] = None
    limit: Optional[int] = None
    offset: Optional[int] = 0
    lock_action: Optional[str] = None                  # lock | unlock

class SAPGenerateRequest(BaseModel):
    protocol: Dict[str, Any]
    template: Optional[str] = "ich_e9"
    # 用户上传的研究方案文档（pdf/docx/md）正文，由 /api/v1/attachments/upload 抽取。
    # 生成 SAP 时按章节切分补进关联方案上下文，并保守抽取终点/人群/分组/入排
    # 补 baseline 的空缺项，使 SAP 的统计方法与上传方案保持一致。
    protocol_document: Optional[Dict[str, Any]] = None

class CSRGenerateRequest(BaseModel):
    sap: Dict[str, Any]
    study_data: Optional[Dict[str, Any]] = None
    template: Optional[str] = "ich_e3"
    # 用户上传的 SAP 文档（pdf/docx/md）正文，由 /api/v1/attachments/upload 抽取
    # 生成 CSR 时按章节切分后与 sap["sections"] 合并，作为方法学一致性依据
    sap_document: Optional[Dict[str, Any]] = None

class StudyDataAnalyzeRequest(BaseModel):
    """对项目已上传的研究数据执行统计分析，产出统计表 + 图表并汇入一份文档"""
    # 指定要分析的数据文件绝对路径；留空则取该项目最新一次上传的数据
    data_file: Optional[str] = None
    # SAP 正文（可选）。统计模块用它解析预设统计方法，据此判定方法偏离
    sap_text: Optional[str] = ""
    # 是否把统计表 + 图表落盘为交付物（Markdown + Word）
    save_document: Optional[bool] = True
    # 交付物阶段名，决定文件名与文档标题
    stage_name: Optional[str] = "统计分析报告"


class DocxExportRequest(BaseModel):
    """把前端已有的 Markdown 正文渲染为 DOCX 下载"""
    markdown: str
    filename: Optional[str] = "文档"
    doc_title: Optional[str] = None
    module: Optional[str] = ""        # sap_generation | csr_generation | ...
    # 项目 ID（可选）。统计分析结果的 Markdown 里含
    # ![图注](/api/v1/deliverables/{pid}/download/xxx.png) 这类 URL 形式图片，
    # 渲染 DOCX 时无法走 HTTP 取图，必须提供项目交付物目录作为基准目录，
    # 才能按文件名回退到本地 PNG 真正嵌入；缺失时图片会降级为文字行。
    project_id: Optional[str] = None


# ============================================================
# FastAPI 应用
# ============================================================

from contextlib import asynccontextmanager

@asynccontextmanager
async def _app_lifespan(app: FastAPI):
    try:
        from backend.core.connection_manager import connection_manager as _conn_mgr
        _res = await _conn_mgr().sweep(force=True)
        print(f"[lifespan:startup] conn_manager sweep(force=True): {_res}")
    except Exception as _e:
        print(f"[lifespan:startup] conn_manager sweep failed: {_e}")
    try:
        from backend.database.models import init_db
        init_db()
    except Exception as _e:
        print(f"[lifespan:startup] init_db failed: {_e}")
    try:
        from backend.database.connection import SessionLocal as _SL
        from backend.modules.auth.service import get_auth_service
        _db = _SL()
        try:
            _msg = get_auth_service().ensure_default_admin(_db)
            if _msg:
                print(f"[auth] {_msg}")
        finally:
            _db.close()
    except Exception as _e:
        print(f"[lifespan:startup] ensure_default_admin failed: {_e}")
    try:
        from backend.core.llm_health import llm_health_probe
        await llm_health_probe.start()
    except Exception as _e:
        print(f"[lifespan:startup] llm_health_probe start failed: {_e}")
    yield
    try:
        from backend.core.llm_health import llm_health_probe
        await llm_health_probe.stop()
    except Exception as _e:
        print(f"[lifespan:shutdown] llm_health_probe stop failed: {_e}")
    try:
        from backend.core.connection_manager import connection_manager as _conn_mgr
        _res = await _conn_mgr().close_all()
        print(f"[lifespan:shutdown] conn_manager.close_all(): {_res}")
    except Exception as _e:
        print(f"[lifespan:shutdown] conn_manager close_all failed: {_e}")

app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description=settings.APP_DESCRIPTION,
    lifespan=_app_lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ------------------------------------------------------------------
# 静态资源缓存策略
# 背景：/js/app.js 等静态资源此前的响应头里没有 Cache-Control，
# 浏览器会按启发式规则自行缓存（实测等待 167 秒仍命中缓存、
# transferSize=0、强制刷新也无效），导致前端改动无法生效，
# 只能靠给 index.html 加 ?v= 查询串绕过——而查询串管不到子资源。
# 现在显式声明：静态资源与 HTML 都必须回源校验（no-cache 不是不缓存，
# 而是每次带 ETag/If-None-Match 校验，命中则 304，几乎无额外流量）。
# ------------------------------------------------------------------
_REVALIDATE_PREFIXES = ("/css/", "/js/", "/assets/")


@app.middleware("http")
async def add_static_cache_headers(request: Request, call_next):
    response = await call_next(request)
    path = request.url.path
    if path.startswith(_REVALIDATE_PREFIXES):
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
    elif path == "/" or path.endswith(".html"):
        # 入口 HTML 绝不缓存，否则会连带钉住旧版本的子资源引用
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
        response.headers["Pragma"] = "no-cache"
    return response


# ------------------------------------------------------------------
# 认证 / 会员 / 后台管理路由
# 说明：本文件其余端点均以 @app.xxx 直接挂载，认证模块因端点较多
# 且需要独立演进，单独放在 modules/auth/routes.py 里用 APIRouter 组织，
# 这里统一挂进来。路径已在 router 内写全（/api/v1/...），不加 prefix。
# ------------------------------------------------------------------
from backend.modules.auth.routes import router as auth_router
# 隔离守卫在本文件多处端点使用（含下方 study-data / auto-complete），
# 必须在首个使用点之前导入，不能延后到项目端点区。
from backend.modules.auth.deps import (
    get_optional_user, scope_user_id, owner_user_id, active_scope_id,
    get_request_user,
)
# 请求级用户身份穿透：中间件/WS 鉴权后 bind，深层业务服务（LLMService 等）
# 无需层层传参即可解析出当前用户自己的大模型配置，实现用户间配置隔离。
from backend.core.request_context import bind_user_id, reset_user_id

app.include_router(auth_router, tags=["auth"])


# ------------------------------------------------------------------
# 全局登录门禁（所有 /api/v1/ 接口一律要求有效令牌）
#
# 背景：此前 88 个端点用 Depends(get_optional_user)，无令牌时退化为匿名
# （scope_user_id → -1）仍返回 200/404；另有十余个端点连用户依赖都没有，
# 完全裸奔。逐个端点改依赖既易漏又会污染大量函数签名，故改为在中间件层
# 统一拦截：白名单之外，没有有效令牌就直接 401，请求根本进不到端点。
#
# 说明：
#   1. 只管 /api/v1/ 前缀，静态资源与入口 HTML 不受影响（否则登录页打不开）。
#   2. CORS 预检 OPTIONS 不带 Authorization，必须放行，否则跨域全挂。
#   3. WebSocket 不走 http 中间件，在 /api/v1/ws 端点内单独校验。
#   4. 校验通过的 User 挂到 request.state.user，端点内可直接取用，
#      同时保留原有 Depends 链（令牌已确保有效，get_optional_user 必返真实用户）。
# ------------------------------------------------------------------
PUBLIC_API_PATHS = frozenset({
    "/api/v1/health",          # 健康探针：前端启动前用于判断服务是否就绪
    "/api/v1/auth/login",      # 登录本身不可能带令牌
    "/api/v1/auth/register",   # 注册同上
})

# 前缀白名单：安装包下载走的是 <a href> 直链，浏览器不会附带
# Authorization 头（令牌存在 localStorage，前端用 fetch 才加得上），
# 因此下载相关接口必须放行，否则点下载必然 401。
PUBLIC_API_PREFIXES = (
    "/api/v1/desktop/",        # 客户端安装包清单与下载
)


@app.middleware("http")
async def require_login_guard(request: Request, call_next):
    path = request.url.path

    # 非 API 请求（/、/index.html、/js/*、/css/* 等）放行，
    # 否则连登录页都加载不出来。
    if not path.startswith("/api/v1/"):
        return await call_next(request)

    # CORS 预检不携带鉴权头，放行
    if request.method == "OPTIONS":
        return await call_next(request)

    # 白名单
    if path in PUBLIC_API_PATHS or path.startswith(PUBLIC_API_PREFIXES):
        return await call_next(request)

    # DEPRECATED: 直接 SessionLocal() 未注册到 connection_manager 统一管理，
    # 推荐改为 Depends(get_db) 依赖注入或使用 conn_manager 跟踪的会话包装器。
    from backend.database.connection import SessionLocal
    db = SessionLocal()
    try:
        user = get_request_user(request, db)
        if user is None:
            try:
                return JSONResponse(
                    status_code=401,
                    content={"detail": "未登录或登录已过期，请先登录", "code": "auth_required"},
                )
            finally:
                db.close()
        # 端点内可用 request.state.user 直接取，免去重复查库
        request.state.user = user
        # 绑定请求级用户身份，供深层业务（大模型配置解析等）按用户隔离取用
        ctx_token = bind_user_id(user.id)
    finally:
        db.close()

    try:
        return await call_next(request)
    finally:
        reset_user_id(ctx_token)


# @app.on_event startup 已迁移到 FastAPI lifespan(_app_lifespan)，见上方 L194 附近 lifespan 定义

# 模块清单（22 个业务模块，口径与 README 核心功能表一致）
# id 说明：早期 10 个模块沿用 R 编号；后续模块无 R 编号，直接使用模块目录名，
#          这些名称同时是 ResearchAgent.MODULE_KNOWLEDGE / AgentEngine 的 Agent 键。
# path 说明：均为 main.py / auth/routes.py 中实际存在的路由；
#            data_plan、data_suitability 无独立 HTTP 入口，由自动完成流程按研究类型分流驱动。
MODULES = [
    # --- 基础科研模块 (13) ---
    {"id": "R004", "name": "文献检索与智能去重", "icon": "search", "group": "research", "path": "/api/v1/literature/search"},
    {"id": "R005", "name": "论文阅读理解", "icon": "book", "group": "research", "path": "/api/v1/paper/read"},
    {"id": "R006", "name": "多论文对比分析", "icon": "compare", "group": "research", "path": "/api/v1/paper/compare"},
    {"id": "R007", "name": "研究方案设计", "icon": "design", "group": "research", "path": "/api/v1/protocol/generate"},
    {"id": "R008", "name": "样本量计算", "icon": "calculator", "group": "research", "path": "/api/v1/sample-size/calculate"},
    {"id": "R009", "name": "课题标书撰写", "icon": "document", "group": "research", "path": "/api/v1/proposal/write"},
    {"id": "R013", "name": "eCRF 自动生成", "icon": "form", "group": "research", "path": "/api/v1/ecrf/design"},
    {"id": "R014", "name": "临床数据管理", "icon": "database", "group": "research", "path": "/api/v1/data/manage"},
    {"id": "R015", "name": "SAP 统计计划生成", "icon": "chart", "group": "research", "path": "/api/v1/sap/generate"},
    {"id": "R016", "name": "CSR 报告生成", "icon": "report", "group": "research", "path": "/api/v1/csr/generate"},
    {"id": "data_plan", "name": "数据管理/治理计划", "icon": "clipboard", "group": "research", "path": "/api/v1/projects/{project_id}/auto-complete"},
    {"id": "data_suitability", "name": "数据源适用性评估", "icon": "shield", "group": "research", "path": "/api/v1/projects/{project_id}/auto-complete"},
    {"id": "study_data", "name": "研究数据上传解析", "icon": "upload", "group": "research", "path": "/api/v1/projects/{project_id}/study-data/upload"},
    # --- 高级分析模块 (4) ---
    {"id": "grade_assessment", "name": "GRADE 证据评价", "icon": "grade", "group": "analysis", "path": "/api/v1/grade/calculate"},
    {"id": "meta_analysis", "name": "Meta 分析", "icon": "forest", "group": "analysis", "path": "/api/v1/meta-analysis/calculate"},
    {"id": "statistical_analysis", "name": "统计分析引擎", "icon": "sigma", "group": "analysis", "path": "/api/v1/projects/{project_id}/study-data/analyze"},
    {"id": "paper_diagnosis", "name": "论文质量诊断与期刊推荐", "icon": "diagnosis", "group": "analysis", "path": "/api/v1/paper-diagnosis/diagnose"},
    # --- 系统管理模块 (5) ---
    {"id": "project_management", "name": "项目管理", "icon": "folder", "group": "system", "path": "/api/v1/projects"},
    {"id": "dashboard", "name": "研究仪表盘", "icon": "dashboard", "group": "system", "path": "/api/v1/dashboard"},
    {"id": "extensions", "name": "扩展管理", "icon": "plugin", "group": "system", "path": "/api/v1/extensions/status"},
    {"id": "auth", "name": "认证与会员", "icon": "user", "group": "system", "path": "/api/v1/auth/login"},
    {"id": "attachments", "name": "附件与知识库", "icon": "paperclip", "group": "system", "path": "/api/v1/attachments/upload"},
]

# ============================================================
# 健康检查 & 元数据
# ============================================================

@app.get("/api/v1/health")
async def health_check():
    try:
        from backend.core.llm_health import llm_health_probe
        llm_snapshot = llm_health_probe.snapshot()
    except Exception:
        logger.warning("读取 LLM 健康快照失败", exc_info=True)
        llm_snapshot = None
    return HealthResponse(
        status="ok",
        version=settings.APP_VERSION,
        modules=[m["id"] for m in MODULES],
        llm=llm_snapshot,
    )


@app.get("/debug/connections", include_in_schema=False)
async def debug_connections(
    request: Request,
    action: Optional[str] = None,
    force: Optional[bool] = False,
):
    """
    管理员调试端点（仅本机回环地址可访问）。
    ?action=snapshot -> 返回连接注册快照
    ?action=scan     -> 返回 scan() 统计（空闲/过期检测）
    ?action=sweep&force=true  -> 执行 sweep(force=True) 清理
    """
    from backend.core.connection_manager import connection_manager as _cm
    client_host = None
    try:
        client = request.client
        if client:
            client_host = client.host
    except Exception:
        client_host = None
    allow_hosts = {"127.0.0.1", "localhost", "::1", None}
    if client_host not in allow_hosts:
        return JSONResponse(status_code=403, content={"detail": "Forbidden: loopback only", "host": client_host})
    act = (action or "").strip().lower()
    if act == "scan":
        return {"success": True, "action": "scan", "result": _cm().scan()}
    if act == "sweep":
        res = await _cm().sweep(force=bool(force))
        return {"success": True, "action": "sweep", "force": bool(force), "result": res}
    return {"success": True, "action": "snapshot", "host": client_host, "result": _cm().snapshot()}


@app.get("/api/v1/modules")
async def get_modules():
    return {"modules": MODULES}


# ============================================================
# 设置管理
# ============================================================

class SettingsUpdateRequest(BaseModel):
    llm_provider: Optional[str] = None
    llm_api_key: Optional[str] = None
    llm_base_url: Optional[str] = None
    llm_model: Optional[str] = None
    deepseek_api_key: Optional[str] = None
    deepseek_base_url: Optional[str] = None
    deepseek_model: Optional[str] = None
    qwen_api_key: Optional[str] = None
    qwen_base_url: Optional[str] = None
    qwen_model: Optional[str] = None


@app.get("/api/v1/settings")
async def get_settings(db: Session = Depends(get_db), user=Depends(get_optional_user)):
    """获取当前应用设置（脱敏）。

    大模型配置已按用户隔离：llm_models / active_model_id 只反映当前登录
    用户自己的模型（含系统内置维塔），不再是全局共享的一份配置。
    """
    from backend.core.user_models import UserModelService, VITA_MODEL_UID

    svc = UserModelService(db, user.id)
    models = svc.list_all()
    active_uid = svc.active_config_uid() or VITA_MODEL_UID
    return {
        "app_name": settings.APP_NAME,
        "app_version": settings.APP_VERSION,
        "app_description": settings.APP_DESCRIPTION,
        "current_llm": settings.get_llm_config(),
        "providers": settings.get_all_providers_config(),
        "llm_models": models,
        "active_model_id": active_uid,
        "data_dir": str(settings.DATA_DIR),
        "upload_dir": str(settings.UPLOAD_DIR),
        "output_dir": str(settings.OUTPUT_DIR),
        "database_url": settings.DATABASE_URL.replace(
            settings.LLM_API_KEY, "***"
        ) if settings.LLM_API_KEY else settings.DATABASE_URL,
    }


@app.put("/api/v1/settings")
async def update_settings(req: SettingsUpdateRequest):
    """更新应用设置。

    注意：大模型模型列表/活跃模型已迁移到按用户隔离的 /api/v1/models，
    此处仅保留应用级通用配置（目录、旧版三提供商兜底 Key 等）。
    """
    updates = req.model_dump(exclude_none=True)
    # 处理空字符串：允许清空 API Key
    raw = req.model_dump()
    for k, v in raw.items():
        if v == "" and k not in updates:
            updates[k] = ""

    result = settings.update_settings(updates)

    # 返回更新后的配置
    return {
        "success": True,
        "changed_fields": result["changed"],
        "changed_count": result["total"],
        "current_llm": settings.get_llm_config(),
        "providers": settings.get_all_providers_config(),
        "message": f"已更新 {result['total']} 项配置" if result["total"] > 0 else "配置无变化",
    }


@app.post("/api/v1/settings/test-llm")
async def test_llm_connection(
    request: Request,
    db: Session = Depends(get_db),
    user=Depends(get_optional_user),
):
    """测试当前用户活跃模型（或指定 model_id）的连通性。

    模型严格按当前用户解析：维塔免 Key 可直接测；个人模型必须属于本人，
    传入他人 model_id 会被属主校验拒绝。
    """
    from backend.core.llm_service import LLMService
    from backend.core.user_models import (
        UserModelService, is_builtin_uid, VITA_MODEL_UID,
    )

    body: Dict[str, Any] = {}
    try:
        body = await request.json()
    except Exception:
        body = {}
    target_id = (body or {}).get("model_id")

    svc = UserModelService(db, user.id)
    if target_id:
        if is_builtin_uid(target_id):
            active_config = svc.get_config_raw(VITA_MODEL_UID)
        else:
            active_config = svc.get_config_raw(target_id)
        if not active_config:
            return {
                "success": False,
                "available": False,
                "message": "未找到该模型或无权使用（模型配置已按用户隔离）",
            }
    else:
        active_config = svc.get_active_config()

    llm = LLMService.from_config(active_config)
    model_name = active_config.get("name") or active_config.get("model", "")

    if not llm.is_available():
        return {
            "success": False,
            "available": False,
            "message": "LLM 未配置或 API Key 为空，请在「模型管理」中添加并激活一个模型",
        }

    try:
        reply = await llm.ask("请回复'连接成功'四个字", system_prompt="你是一个测试助手。")
        return {
            "success": True,
            "available": True,
            "provider": llm.provider,
            "model": llm.default_model or model_name,
            "reply": reply[:200],
            "message": f"连接成功 - {model_name}（提供商: {llm.provider}）",
        }
    except Exception as e:
        return {
            "success": False,
            "available": True,
            "error": str(e),
            "message": f"连接失败: {str(e)}",
        }

# ============================================================
# 多 LLM 模型管理（按用户隔离 + 系统内置维塔）
# ============================================================

@app.get("/api/v1/models")
async def list_models(db: Session = Depends(get_db), user=Depends(get_optional_user)):
    """列出当前用户可见模型：内置维塔（置顶）+ 本人私有模型。"""
    from backend.core.user_models import UserModelService, VITA_MODEL_UID

    svc = UserModelService(db, user.id)
    return {
        "success": True,
        "models": svc.list_all(),
        "active_model_id": svc.active_config_uid() or VITA_MODEL_UID,
    }

@app.post("/api/v1/models")
async def add_model(req: dict, db: Session = Depends(get_db),
                    user=Depends(get_optional_user)):
    """为当前用户添加私有模型配置（不影响其他用户）。"""
    from backend.core.user_models import UserModelService

    svc = UserModelService(db, user.id)
    return svc.create_config(req or {})

@app.put("/api/v1/models/{model_id}")
async def update_model(model_id: str, req: dict, db: Session = Depends(get_db),
                       user=Depends(get_optional_user)):
    """更新当前用户自己的模型；内置维塔或他人模型一律拒绝。"""
    from backend.core.user_models import UserModelService

    svc = UserModelService(db, user.id)
    return svc.update_config(model_id, req or {})

@app.delete("/api/v1/models/{model_id}")
async def delete_model(model_id: str, db: Session = Depends(get_db),
                       user=Depends(get_optional_user)):
    """删除当前用户自己的模型；内置维塔或他人模型一律拒绝。"""
    from backend.core.user_models import UserModelService

    svc = UserModelService(db, user.id)
    return svc.delete_config(model_id)

@app.post("/api/v1/models/{model_id}/activate")
async def activate_model(model_id: str, db: Session = Depends(get_db),
                         user=Depends(get_optional_user)):
    """把指定模型设为当前用户唯一活跃模型（可激活内置维塔）。"""
    from backend.core.user_models import UserModelService

    svc = UserModelService(db, user.id)
    return svc.activate(model_id)

@app.get("/api/v1/models/active")
async def get_active_model(db: Session = Depends(get_db),
                           user=Depends(get_optional_user)):
    """获取当前用户的活跃模型信息（无个人活跃模型时为内置维塔）。"""
    from backend.core.user_models import UserModelService, mask_config

    svc = UserModelService(db, user.id)
    active = svc.get_active_config()
    active_uid = svc.active_config_uid()
    return {
        "success": True,
        "active_model": mask_config(active, is_active=True),
        "active_model_id": active_uid or active.get("id"),
    }

# ============================================================
# R004: 文献检索与智能去重
# ============================================================

@app.post("/api/v1/literature/search")
async def literature_search(req: LiteratureSearchRequest):
    from backend.modules.literature_search.service import LiteratureSearchService
    svc = LiteratureSearchService()
    result = await svc.search(req)
    return result

@app.post("/api/v1/literature/resolve")
async def literature_resolve(req: LiteratureResolveRequest):
    """按 DOI / 标题解析文献元数据与摘要（供手动输入 DOI 的入口补全数据）"""
    from backend.modules.literature_search.service import LiteratureSearchService
    svc = LiteratureSearchService()
    return await svc.resolve_papers(req)

@app.post("/api/v1/literature/dedup")
async def literature_dedup(papers: List[Dict[str, Any]], threshold: float = 0.85):
    from backend.modules.literature_search.service import LiteratureSearchService
    svc = LiteratureSearchService()
    return await svc.deduplicate(papers, threshold)

# ============================================================
# R005: 论文阅读理解
# ============================================================

@app.post("/api/v1/paper/read")
async def paper_read(req: PaperReadRequest):
    from backend.modules.paper_reading.service import PaperReadingService
    svc = PaperReadingService()
    return await svc.read(req)

@app.post("/api/v1/paper/upload")
async def paper_upload(file: UploadFile = File(...)):
    from backend.modules.paper_reading.service import PaperReadingService
    svc = PaperReadingService()
    return await svc.upload_and_parse(file)


# ============================================================
# 研究数据上传与统计分析（CSR 前置）
# ============================================================
def _load_project_info(project_id: Any, user_id: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """
    按项目 ID 取项目字典（含 name / description / specialty / study_type）。

    路径参数是字符串，而 Project.id 是整型主键，必须显式转换后再查，
    否则依赖数据库的隐式类型转换，换库即失效。

    user_id 为 None 表示不限制归属（管理员或内部调用）；传入具体 id 时
    只能取到该用户自己的项目，取不到即视为不存在。
    """
    from backend.modules.project_management.service import get_project_service
    # DEPRECATED: 直接 SessionLocal() 未注册到 connection_manager 统一管理，
    # 推荐改为 Depends(get_db) 依赖注入或使用 conn_manager 跟踪的会话包装器。
    from backend.database.connection import SessionLocal

    try:
        pid = int(project_id)
    except (TypeError, ValueError):
        return None

    db = SessionLocal()
    try:
        return get_project_service().get_project(db, pid, user_id=user_id)
    finally:
        db.close()


def _require_project_info(project_id: Any, user) -> Dict[str, Any]:
    """
    项目归属守卫：取项目并校验当前用户有权访问，否则 404。

    路径参数为字符串型 project_id 的旧端点（study-data / auto-complete 等）
    没有 db 依赖，统一走这里，避免各端点重复写隔离逻辑。
    越权与不存在都返回 404，不泄露项目是否存在。
    """
    from backend.modules.auth.deps import scope_user_id

    info = _load_project_info(project_id, user_id=scope_user_id(user))
    if not info:
        raise HTTPException(status_code=404, detail="项目不存在")
    return info


async def _project_design_baseline(
    project_info: Optional[Dict[str, Any]],
    timeout: Optional[float] = None,
) -> Dict[str, Any]:
    """
    建立该项目的研究设计基线，返回 dict（统计分析与数据核查的入参）。

    基线是「先建立、再拼进上下文」，不是从上下文反向解析：
    `parse_baseline_from_context` 只认 `【主要终点】` 这类方括号标记，
    而项目上下文里根本没有这些标记，因此那条路解析不出任何东西。
    正解与 AutoCompleteService 一致：`build_baseline()` → `to_dict()`。

    LLM 不可用或超时时，`build_baseline(info, None)` 走规则回退，
    仍会给出带可匹配关键词的终点与分组，不会退化成空字典。

    :param timeout: 挂钟超时（秒）。None = 取消原 240s 硬闸门，
                    允许 build_baseline 内部按 LLMService 断链自动重连+续跑机制跑完。
    """
    if not project_info:
        return {}

    from backend.modules.study_baseline import build_baseline
    from backend.core.llm_service import LLMService

    llm = None
    try:
        # 按当前请求用户解析其私有活跃模型（无个人模型时为内置维塔，恒可用）
        llm = LLMService()
    except Exception as exc:
        # 不静默：模型配置读不出来会直接决定后面走规则回退，必须留痕
        print(f"[baseline] 活跃模型配置不可用，将走规则回退: {type(exc).__name__}: {exc}")
        llm = None

    try:
        # timeout 为 None（默认）：不套 wait_for 硬闸门，让 LLMService 内部
        # 的重试/故障转移/断点续跑机制接管，真正做到「跑完为止」。
        # 如调用方显式传了 timeout > 20s，仍留 10s 余量给 LLM 层主动收尾。
        _budget: Optional[float]
        if timeout is None:
            _budget = None
            bl = await build_baseline(project_info, llm, budget=None)
        else:
            _budget = timeout - 10.0 if timeout > 20.0 else timeout
            bl = await asyncio.wait_for(
                build_baseline(project_info, llm, budget=_budget), timeout=timeout)
    except Exception as exc:
        # 超时或 LLM 报错都退到规则分支，绝不返回空基线。
        # 但原因必须打出来：此处曾裸吞 180s asyncio.TimeoutError，
        # 使「LLM 推理端挂起」与「LLM 返回内容不合格」在日志上无法区分，
        # 排查统计分析 400 时白绕了一大圈。本模块无 logger，故用 print。
        print(
            f"[baseline] build_baseline 失败/超时（timeout={timeout!r}s），"
            f"回退规则分支: {type(exc).__name__}: {exc}"
        )
        try:
            bl = await build_baseline(project_info, None)
        except Exception as exc2:
            print(f"[baseline] 规则回退亦失败，返回空基线: {type(exc2).__name__}: {exc2}")
            return {}

    return bl.to_dict() if hasattr(bl, "to_dict") else dict(bl)


@app.post("/api/v1/projects/{project_id}/study-data/upload")
async def upload_study_data(
    project_id: str,
    file: UploadFile = File(...),
    user=Depends(get_optional_user),
):
    """
    上传研究数据（CSV / Excel），落盘后立即执行数据核查。

    CSR 阶段依赖本接口上传的数据执行统计分析。
    """
    from backend.modules.study_data.service import (
        project_data_dir, audit_data, format_audit_report, SUPPORTED_SUFFIX,
        preview_data,
    )
    from pathlib import Path as _P

    suffix = _P(file.filename or "").suffix.lower()
    if suffix not in SUPPORTED_SUFFIX:
        raise HTTPException(
            status_code=400,
            detail=f"不支持的文件格式 {suffix}，请上传 CSV 或 Excel 文件",
        )

    # 取项目名用于确定存放目录；同时校验项目归属（越权 404）
    project_info = _require_project_info(project_id, user)
    project_name = (project_info or {}).get("name") or f"project_{project_id}"

    d = project_data_dir(project_name, project_id)
    from datetime import datetime as _dtnow
    dest = d / f"研究数据_{_dtnow.now().strftime('%Y%m%d_%H%M%S')}{suffix}"
    try:
        content = await file.read()
        dest.write_bytes(content)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"文件保存失败: {exc}")

    # 建立该项目设计基线，用于核查分组列与终点列是否齐备
    baseline = await _project_design_baseline(project_info)

    rep = audit_data(str(dest), None, baseline)
    # 行级预览：前端数据管理表格需要 columns + records 才能渲染，
    # audit_data 只有聚合统计，故额外读取一次数据行。
    prev = preview_data(str(dest))
    return {
        "file_name": dest.name,
        "file_path": str(dest),
        "size_kb": round(len(content) / 1024, 1),
        "audit": rep,
        "audit_markdown": format_audit_report(rep),
        "columns": prev.get("columns") or [],
        "records": prev.get("records") or [],
        "row_count": prev.get("n_total") or 0,
        "truncated": bool(prev.get("truncated")),
        "preview_error": prev.get("error") or "",
        "message": (
            "数据上传成功，核查通过，可输入「继续生成CSR」"
            if rep.get("ok")
            else "数据已上传，但核查发现问题，请修正后重新上传"
        ),
    }


@app.get("/api/v1/projects/{project_id}/study-data/status")
async def study_data_status(project_id: str, user=Depends(get_optional_user)):
    """查询该项目是否已上传研究数据"""
    from backend.modules.study_data.service import find_uploaded_data
    from pathlib import Path as _P

    project_info = _require_project_info(project_id, user)
    project_name = (project_info or {}).get("name") or f"project_{project_id}"

    f = find_uploaded_data(project_name, project_id)
    return {
        "has_data": f is not None,
        "file_name": _P(f).name if f else None,
        "file_path": f,
    }


@app.post("/api/v1/projects/{project_id}/study-data/analyze")
async def analyze_study_data(
    project_id: str,
    req: StudyDataAnalyzeRequest,
    user=Depends(get_optional_user),
):
    """
    对项目已上传的研究数据执行统计分析：产出统计表 + 统计图，并汇入一份文档。

    图表 PNG 与交付物落在同一个项目输出目录，因此统计 Markdown 里的图片
    用下载端点 URL 引用：前端可直接 <img> 显示，DOCX 渲染器按文件名回退到
    本地目录真嵌入，一份 Markdown 两处可用。
    """
    from backend.modules.statistical_analysis.service import (
        StatisticalAnalysisService, is_available,
    )
    from backend.modules.study_data.service import find_uploaded_data
    from backend.core.deliverable_storage import (
        get_project_output_dir, save_deliverable,
    )
    from pathlib import Path as _P

    if not is_available():
        raise HTTPException(
            status_code=503,
            detail="统计分析依赖未安装（需要 pandas / scipy / matplotlib）",
        )

    project_info = _require_project_info(project_id, user)
    project_name = (project_info or {}).get("name") or f"project_{project_id}"

    # 数据文件：显式指定优先，否则取该项目最新一次上传
    data_file = (req.data_file or "").strip() or find_uploaded_data(
        project_name, project_id)
    if not data_file:
        raise HTTPException(
            status_code=400,
            detail="该项目尚未上传研究数据，请先上传 CSV 或 Excel 数据文件",
        )
    if not _P(data_file).exists():
        raise HTTPException(
            status_code=404, detail=f"数据文件不存在：{_P(data_file).name}")

    # 设计基线：提供分组、主要终点、终点类型、次要终点，决定统计方法
    baseline = await _project_design_baseline(project_info)

    # 图表与交付物同目录，才能让 DOCX 按文件名找到 PNG
    out_dir = get_project_output_dir(project_name, project_id)

    stats = await StatisticalAnalysisService().run({
        "data_file": data_file,
        "baseline": baseline,
        "output_dir": out_dir,
        "sap_text": req.sap_text or "",
    })
    if stats.get("error"):
        raise HTTPException(status_code=400, detail=stats["error"])

    # 图片前缀指向下载端点：前端 <img> 可直接取，DOCX 按末段文件名回退嵌入
    url_prefix = f"/api/v1/deliverables/{project_id}/download/"
    stats_markdown = StatisticalAnalysisService.to_markdown(stats, url_prefix)

    doc_path = None
    docx_path = None
    if req.save_document:
        doc_path = save_deliverable(
            project_name=project_name,
            stage_name=req.stage_name or "统计分析报告",
            module="statistical_analysis",
            content=stats_markdown,
            project_id=project_id,
        )
        if doc_path:
            cand = _P(doc_path).with_suffix(".docx")
            docx_path = str(cand) if cand.exists() else None

    return {
        "data_file": data_file,
        "data_file_name": _P(data_file).name,
        "baseline_used": baseline,
        "n_total": stats.get("n_total"),
        "group_column": stats.get("group_column"),
        "groups": stats.get("groups"),
        "analysis_set": stats.get("analysis_set"),
        "analysis_type": stats.get("analysis_type"),
        "planned_method": stats.get("planned_method"),
        "method_deviation": stats.get("method_deviation") or [],
        "primary": stats.get("primary") or {},
        "secondary": stats.get("secondary") or [],
        "skipped_endpoints": stats.get("skipped_endpoints") or [],
        # 图表以文件名 + 可访问 URL 返回，前端无需拼路径
        "figures": [
            {
                "name": f.get("name"),
                "caption": f.get("caption"),
                "file_name": _P(f.get("path", "")).name,
                "url": url_prefix + _P(f.get("path", "")).name,
            }
            for f in (stats.get("figures") or [])
        ],
        "statistical_results_markdown": stats_markdown,
        "document_file": _P(doc_path).name if doc_path else None,
        "document_docx": _P(docx_path).name if docx_path else None,
        "message": (
            f"统计分析完成，共 {stats.get('n_total') or 0} 例，"
            f"生成 {len(stats.get('figures') or [])} 张统计图"
            + ("，已汇入文档" if doc_path else "")
        ),
    }


# ============================================================
# R006: 多论文对比
# ============================================================

@app.post("/api/v1/paper/compare")
async def paper_compare(req: PaperCompareRequest):
    from backend.modules.paper_comparison.service import PaperComparisonService
    svc = PaperComparisonService()
    return await svc.compare(req)


@app.post("/api/v1/paper/citation-graph")
async def paper_citation_graph(req: PaperCompareRequest):
    try:
        from backend.modules.paper_comparison.citation_graph import CitationGraphService
        svc = CitationGraphService()
        papers = req.papers if hasattr(req, "papers") else req.get("papers", [])
        result = await svc.build_for_papers(papers)
        try:
            await svc.close()
        except Exception:
            pass
        return result
    except Exception:
        return {"nodes": [], "edges": []}


@app.get("/api/v1/paper/citation-graph/by-doi/{doi:path}")
async def paper_citation_graph_by_doi(doi: str):
    try:
        from backend.modules.paper_comparison.citation_graph import CitationGraphService
        svc = CitationGraphService()
        fetch_res = await svc.fetch_citations_by_doi(doi)
        try:
            await svc.close()
        except Exception:
            pass
        papers = [{"doi": doi, "title": doi, "year": None}]
        citing = fetch_res.get("citing_papers") or [] if isinstance(fetch_res, dict) else []
        cited = fetch_res.get("cited_papers") or [] if isinstance(fetch_res, dict) else []
        if not citing and not cited:
            return svc.build_for_papers_offline(papers)
        try:
            graph_res = await svc.build_for_papers(papers)
            if isinstance(graph_res, dict) and (graph_res.get("nodes") or graph_res.get("edges")):
                return graph_res
        except Exception:
            pass
        return svc.build_for_papers_offline(papers)
    except Exception:
        return {"nodes": [], "edges": []}

# ============================================================
# R007: 研究方案设计
# ============================================================

@app.post("/api/v1/protocol/generate")
async def protocol_generate(req: ProtocolGenerateRequest):
    from backend.modules.protocol_generation.service import ProtocolGenerationService
    svc = ProtocolGenerationService()
    return await svc.generate(req)

# ============================================================
# R008: 样本量计算
# ============================================================

@app.post("/api/v1/sample-size/calculate")
async def sample_size_calculate(req: SampleSizeRequest):
    from backend.modules.sample_size.service import SampleSizeService
    svc = SampleSizeService()
    return svc.calculate(req)

# ============================================================
# R009: 课题标书撰写
# ============================================================

@app.post("/api/v1/proposal/write")
async def proposal_write(req: ProposalWriteRequest):
    from backend.modules.proposal_writing.service import ProposalWritingService
    svc = ProposalWritingService()
    return await svc.write(req)

# ============================================================
# R013: eCRF 设计
# ============================================================

@app.post("/api/v1/ecrf/design")
async def ecrf_design(req: ECRFDesignRequest):
    from backend.modules.ecrf_design.service import ECRFDesignService
    svc = ECRFDesignService()
    return await svc.design(req)

# ============================================================
# R014: 临床数据管理
# ============================================================

@app.post("/api/v1/data/manage")
async def data_manage(req: DataManageRequest):
    from backend.modules.data_management.service import DataManagementService
    svc = DataManagementService()
    return svc.handle(req)

# ============================================================
# R015: SAP 统计计划生成
# ============================================================

@app.post("/api/v1/sap/generate")
async def sap_generate(req: SAPGenerateRequest):
    from backend.modules.sap_generation.service import SAPGenerationService
    svc = SAPGenerationService()
    return await svc.generate(req)

# ============================================================
# R016: CSR 报告生成
# ============================================================

@app.post("/api/v1/csr/generate")
async def csr_generate(req: CSRGenerateRequest):
    from backend.modules.csr_generation.service import CSRGenerationService
    svc = CSRGenerationService()
    return await svc.generate(req)

# ============================================================
# 扩展管理：Skill 安装 + MCP 配置
# ============================================================

from backend.modules.extensions.service import get_extension_service

@app.get("/api/v1/extensions/skillhub/status")
async def skillhub_status():
    """检测 SkillHub CLI 状态（在线程池中运行避免阻塞）"""
    import asyncio
    svc = get_extension_service()
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, svc.check_skillhub_cli)

@app.get("/api/v1/extensions/status")
async def extensions_full_status():
    """获取完整的扩展环境状态（CLI + 运行时）"""
    import asyncio
    svc = get_extension_service()
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, svc.get_full_status)

@app.post("/api/v1/extensions/skillhub/install-cli")
async def skillhub_install_cli():
    """安装 SkillHub CLI（在线程池中运行避免阻塞）"""
    import asyncio
    svc = get_extension_service()
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, svc.install_skillhub_cli)

@app.get("/api/v1/extensions/skills")
async def skills_list():
    """列出已安装的技能"""
    svc = get_extension_service()
    return svc.list_installed_skills()

@app.post("/api/v1/extensions/skills/search")
async def skills_search(req: dict):
    """搜索 SkillHub 技能"""
    keyword = req.get("keyword", "")
    if not keyword:
        return {"success": False, "message": "请提供搜索关键词"}
    svc = get_extension_service()
    return await svc.search_skills(keyword, req.get("limit", 20))

@app.post("/api/v1/extensions/skills/install")
async def skills_install(req: dict):
    """安装指定技能"""
    skill_name = req.get("name", "")
    if not skill_name:
        return {"success": False, "message": "请提供技能名称"}
    svc = get_extension_service()
    return await svc.install_skill(skill_name)

@app.delete("/api/v1/extensions/skills/{skill_name}")
async def skills_uninstall(skill_name: str):
    """卸载技能"""
    svc = get_extension_service()
    return svc.uninstall_skill(skill_name)

@app.get("/api/v1/extensions/mcp")
async def mcp_list():
    """列出 MCP Server 配置"""
    svc = get_extension_service()
    return svc.list_mcp_servers()

@app.post("/api/v1/extensions/mcp")
async def mcp_add(req: dict):
    """添加 MCP Server 配置"""
    name = req.get("name", "")
    if not name:
        return {"success": False, "message": "请提供 MCP Server 名称"}
    svc = get_extension_service()
    return svc.add_mcp_server(name, req.get("config", {}))

@app.delete("/api/v1/extensions/mcp/{name}")
async def mcp_remove(name: str):
    """移除 MCP Server 配置（同时停止运行中的进程）"""
    svc = get_extension_service()
    return await svc.remove_mcp_server_async(name)

@app.post("/api/v1/extensions/mcp/{name}/toggle")
async def mcp_toggle(name: str, req: dict):
    """启用/禁用 MCP Server"""
    svc = get_extension_service()
    return svc.toggle_mcp_server(name, req.get("enabled", True))

@app.post("/api/v1/extensions/mcp/{name}/test")
async def mcp_test(name: str):
    """测试 MCP Server 连接（实际启动并验证）"""
    svc = get_extension_service()
    return await svc.test_mcp_server(name)

@app.post("/api/v1/extensions/mcp/{name}/start")
async def mcp_start(name: str):
    """启动 MCP Server 子进程"""
    svc = get_extension_service()
    return await svc.start_mcp_server(name)

@app.post("/api/v1/extensions/mcp/{name}/stop")
async def mcp_stop(name: str):
    """停止 MCP Server 子进程"""
    svc = get_extension_service()
    return await svc.stop_mcp_server(name)

@app.post("/api/v1/extensions/mcp/start-all")
async def mcp_start_all():
    """启动所有已启用的 MCP Server"""
    svc = get_extension_service()
    return await svc.start_all_mcp_servers()

@app.get("/api/v1/extensions/mcp/status")
async def mcp_status():
    """获取所有 MCP Server 运行状态"""
    svc = get_extension_service()
    return await svc.get_mcp_status()

@app.get("/api/v1/extensions/mcp/tools")
async def mcp_tools():
    """列出所有运行中的 MCP Server 提供的工具"""
    svc = get_extension_service()
    return await svc.list_mcp_tools()

@app.post("/api/v1/extensions/mcp/tools/call")
async def mcp_call_tool(req: dict):
    """调用 MCP 工具"""
    svc = get_extension_service()
    server_name = req.get("server", "")
    tool_name = req.get("tool", "")
    arguments = req.get("arguments", {})
    if not tool_name:
        return {"success": False, "message": "请提供工具名称"}
    if server_name:
        return await svc.call_mcp_tool(server_name, tool_name, arguments)
    else:
        return await svc.call_mcp_tool_auto(tool_name, arguments)

@app.post("/api/v1/extensions/skills/reload")
async def skills_reload():
    """重新加载所有技能"""
    svc = get_extension_service()
    return svc.reload_skills()

# ============================================================
# 项目管理
# ============================================================

from backend.database.models import Conversation, ConversationMessage
from backend.modules.project_management.service import get_project_service
# Session / get_db / get_optional_user / scope_user_id / owner_user_id
# 均已在文件上方导入（设置/模型路由在更早处即使用）。

class ProjectCreateRequest(BaseModel):
    name: str
    description: Optional[str] = ""
    specialty: Optional[str] = ""
    study_type: Optional[str] = ""

class ProjectUpdateRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    specialty: Optional[str] = None
    study_type: Optional[str] = None
    status: Optional[str] = None

@app.get("/api/v1/projects")
async def list_projects(db: Session = Depends(get_db), user=Depends(get_optional_user)):
    """获取所有项目列表（仅本人项目；管理员可见全部）"""
    svc = get_project_service()
    # 可见范围用 scope_user_id（管理员为 None 表示不过滤），
    # 活跃项目则一律记在自己名下（owner_user_id），两者口径不同不能混用。
    uid = scope_user_id(user)
    projects = svc.list_projects(db, user_id=uid)
    active_id = svc.get_active_project_id(active_scope_id(user))
    # 校验 active_project_id 是否真实存在：projects 表已空时残留 ID 会指向
    # 已删除的项目，前端拿到后传给导出接口必然 404「项目不存在」。
    if active_id is not None:
        exists = any(p.get("id") == active_id for p in projects)
        if not exists:
            active_id = None
    return {"success": True, "projects": projects,
            "active_project_id": active_id}

@app.post("/api/v1/projects")
async def create_project(req: ProjectCreateRequest, db: Session = Depends(get_db),
                         user=Depends(get_optional_user)):
    """创建新项目"""
    if not req.name or not req.name.strip():
        raise HTTPException(status_code=400, detail="项目名称不能为空")
    svc = get_project_service()
    project = svc.create_project(
        db,
        name=req.name,
        description=req.description or "",
        specialty=req.specialty or "",
        study_type=req.study_type or "",
        user_id=owner_user_id(user),
    )
    return {"success": True, "project": project, "message": f"项目「{project['name']}」已创建并设为当前项目"}

# 注意：静态路径 /active 必须在参数化路径 /{project_id} 之前定义
@app.get("/api/v1/projects/active")
async def get_active_project(db: Session = Depends(get_db), user=Depends(get_optional_user)):
    """获取当前活跃项目"""
    svc = get_project_service()
    uid = scope_user_id(user)
    active_id = svc.get_active_project_id(active_scope_id(user))
    if not active_id:
        return {"success": True, "project": None, "message": "当前无活跃项目"}
    project = svc.get_project(db, active_id, user_id=uid)
    return {"success": True, "project": project}

@app.get("/api/v1/projects/{project_id}")
async def get_project(project_id: int, db: Session = Depends(get_db),
                      user=Depends(get_optional_user)):
    """获取项目详情（含关联资源统计）"""
    svc = get_project_service()
    project = svc.get_project(db, project_id, user_id=scope_user_id(user))
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")
    return {"success": True, "project": project}

@app.put("/api/v1/projects/{project_id}")
async def update_project(project_id: int, req: ProjectUpdateRequest, db: Session = Depends(get_db),
                         user=Depends(get_optional_user)):
    """更新项目信息"""
    svc = get_project_service()
    updates = req.model_dump(exclude_none=True)
    project = svc.update_project(db, project_id, updates, user_id=scope_user_id(user))
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")
    return {"success": True, "project": project, "message": "项目已更新"}

@app.delete("/api/v1/projects/{project_id}")
async def delete_project(project_id: int, db: Session = Depends(get_db),
                         user=Depends(get_optional_user)):
    """删除项目（级联删除关联资源）"""
    svc = get_project_service()
    ok = svc.delete_project(db, project_id, user_id=scope_user_id(user))
    if not ok:
        raise HTTPException(status_code=404, detail="项目不存在")
    return {"success": True, "message": "项目已删除"}

@app.post("/api/v1/projects/{project_id}/activate")
async def activate_project(project_id: int, db: Session = Depends(get_db),
                           user=Depends(get_optional_user)):
    """设为当前活跃项目"""
    svc = get_project_service()
    uid = scope_user_id(user)
    project = svc.get_project(db, project_id, user_id=uid)
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")
    # 活跃项目一律按「谁在用记在谁名下」，管理员也不例外；匿名用哨兵键
    svc.set_active_project(project_id, active_scope_id(user))
    return {"success": True, "message": f"已切换到项目「{project['name']}」", "active_project_id": project_id}

# ============================================================
# 研究仪表盘
# ============================================================

from backend.modules.dashboard.service import get_dashboard_service

@app.get("/api/v1/dashboard")
async def get_global_dashboard(db: Session = Depends(get_db), user=Depends(get_optional_user)):
    """获取全局仪表盘数据（跨项目概览 + 当前活跃项目详情）"""
    svc = get_dashboard_service()
    # 仪表盘会回显项目名与各类资源数量，必须按可见范围收敛；
    # 活跃项目另用 active_scope_id（管理员也只看自己的活跃项目）
    data = svc.get_global_dashboard(
        db, user_id=scope_user_id(user), active_key=active_scope_id(user)
    )
    return {"success": True, "dashboard": data}

@app.get("/api/v1/dashboard/project/{project_id}")
async def get_project_dashboard(project_id: int, db: Session = Depends(get_db),
                                user=Depends(get_optional_user)):
    """获取指定项目的仪表盘数据"""
    svc = get_dashboard_service()
    data = svc.get_project_dashboard(
        db, project_id, user_id=scope_user_id(user), active_key=active_scope_id(user)
    )
    if not data:
        # 越权与不存在返回同一个 404，避免按 ID 探测他人项目
        raise HTTPException(status_code=404, detail="项目不存在")
    return {"success": True, "dashboard": data}

# ============================================================
# 会话管理（多会话）
# ============================================================

def _scope_owned(query, model, user_id: Optional[int]):
    """
    给「带 user_id 归属列」的资源查询附加范围过滤。

    语义与项目侧 _scope 保持一致：
      user_id 为 None  → 不限制（管理员或内部调用）
      其他值           → 只看自己名下的记录
    匿名请求由上层传入哨兵负数，永不匹配任何真实主键，因此天然查不到数据；
    加列之前的历史数据 user_id 为 NULL，也不会被任何普通用户匹配到（视为无主）。
    """
    if user_id is None:
        return query
    return query.filter(model.user_id == user_id)


def _require_conversation(db: Session, conv_id: int, user) -> Conversation:
    """会话归属守卫：越权与不存在都返回 404，不泄露会话是否存在"""
    conv = _scope_owned(
        db.query(Conversation).filter(Conversation.id == conv_id),
        Conversation,
        scope_user_id(user),
    ).first()
    if not conv:
        raise HTTPException(status_code=404, detail="会话不存在")
    return conv


@app.get("/api/v1/conversations")
async def list_conversations(db: Session = Depends(get_db), user=Depends(get_optional_user)):
    """获取所有会话列表（按更新时间倒序）"""
    convs = _scope_owned(
        db.query(Conversation).filter(Conversation.is_archived == False),
        Conversation,
        scope_user_id(user),
    ).order_by(Conversation.updated_at.desc()).all()
    return {
        "success": True,
        "conversations": [
            {
                "id": c.id,
                "title": c.title,
                "message_count": c.message_count,
                "created_at": c.created_at.isoformat() if c.created_at else None,
                "updated_at": c.updated_at.isoformat() if c.updated_at else None,
            }
            for c in convs
        ],
    }

@app.post("/api/v1/conversations")
async def create_conversation(db: Session = Depends(get_db), user=Depends(get_optional_user)):
    """创建新会话"""
    # 归属口径用 owner_user_id：管理员建的会话也归管理员自己，匿名则为 NULL
    conv = Conversation(title="新对话", message_count=0, user_id=owner_user_id(user))
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return {
        "success": True,
        "conversation": {
            "id": conv.id,
            "title": conv.title,
            "message_count": 0,
            "created_at": conv.created_at.isoformat() if conv.created_at else None,
            "updated_at": conv.updated_at.isoformat() if conv.updated_at else None,
        },
    }

@app.get("/api/v1/conversations/{conv_id}/messages")
async def get_conversation_messages(conv_id: int, db: Session = Depends(get_db),
                                    user=Depends(get_optional_user)):
    """获取指定会话的所有消息"""
    conv = _require_conversation(db, conv_id, user)
    msgs = db.query(ConversationMessage).filter(
        ConversationMessage.conversation_id == conv_id
    ).order_by(ConversationMessage.id.asc()).all()
    return {
        "success": True,
        "conversation": {
            "id": conv.id,
            "title": conv.title,
            "message_count": conv.message_count,
        },
        "messages": [
            {
                "id": m.id,
                "role": m.role,
                "content": m.content,
                "module": m.module,
                "suggestions": m.suggestions,
                "data": _message_render_data(m.meta),
                "created_at": m.created_at.isoformat() if m.created_at else None,
                "updated_at": m.updated_at.isoformat() if m.updated_at else None,
            }
            for m in msgs
        ],
    }

@app.put("/api/v1/conversations/{conv_id}")
async def rename_conversation(conv_id: int, req: dict, db: Session = Depends(get_db),
                              user=Depends(get_optional_user)):
    """重命名会话"""
    conv = _require_conversation(db, conv_id, user)
    title = req.get("title", "").strip()
    if title:
        conv.title = title[:255]
        db.commit()
        db.refresh(conv)
    return {"success": True, "conversation": {"id": conv.id, "title": conv.title}}

@app.delete("/api/v1/conversations/{conv_id}")
async def delete_conversation(conv_id: int, db: Session = Depends(get_db),
                              user=Depends(get_optional_user)):
    """删除会话及其所有消息"""
    conv = _require_conversation(db, conv_id, user)
    db.delete(conv)
    db.commit()
    return {"success": True, "message": "会话已删除"}


# ============================================================
# 输入框附件与引用（上传文件 / 截图 / 引用网页 / 添加文件 / 引用笔记 / 引用知识库 / 引用其他对话）
# ============================================================
from backend.database.models import ChatAttachment, Note, KnowledgeBase, KnowledgeDoc


class ScreenshotRequest(BaseModel):
    image_base64: str
    title: Optional[str] = None


class WebRefRequest(BaseModel):
    url: str


class FileRefRequest(BaseModel):
    path: str


class NoteUpsertRequest(BaseModel):
    title: Optional[str] = None
    content: Optional[str] = None
    tags: Optional[List[str]] = None
    project_id: Optional[int] = None
    is_pinned: Optional[bool] = None


class KbUpsertRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None


class KbSearchRequest(BaseModel):
    query: str
    top_k: Optional[int] = 5


def _note_brief(n: Note) -> Dict[str, Any]:
    preview = (n.content or "").strip().replace("\n", " ")
    return {
        "id": n.id,
        "title": n.title,
        "preview": preview[:120],
        "char_count": len(n.content or ""),
        "tags": n.tags or [],
        "is_pinned": bool(n.is_pinned),
        "project_id": n.project_id,
        "updated_at": n.updated_at.isoformat() if n.updated_at else None,
    }


# ---------- 0. 附件可见范围助手 ----------
def _visible_pids(db: Session, user) -> Optional[List[int]]:
    """
    当前用户可见的项目 id 列表，语义与仪表盘一致：
      None → 不限制（管理员/内部调用）
      []   → 一个项目都看不到
    附件的交付物列举与路径引用都靠它把范围收敛到目录白名单。
    """
    uid = scope_user_id(user)
    if uid is None:
        return None
    from backend.database.models import Project as _Project
    rows = db.query(_Project.id).filter(_Project.user_id == uid).all()
    return [r[0] for r in rows]


# ---------- 1. 上传文件 ----------
@app.post("/api/v1/attachments/upload")
async def attachment_upload(file: UploadFile = File(...), kind: str = "file",
                            user=Depends(get_optional_user)):
    """上传文件作为对话附件，自动提取正文（PDF/Word/Excel/CSV/文本/图片）"""
    from backend.modules.attachments.service import save_upload

    # 落盘目录按 owner 分区，让「历史上传」天然按用户收敛
    result = await save_upload(file, kind=kind, user_id=owner_user_id(user))
    if not result.get("success"):
        raise HTTPException(status_code=400, detail=result.get("message", "上传失败"))
    return result


# ---------- 2. 截图 ----------
@app.post("/api/v1/attachments/screenshot")
async def attachment_screenshot(req: ScreenshotRequest, user=Depends(get_optional_user)):
    """保存粘贴/捕获的截图为对话附件"""
    from backend.modules.attachments.service import save_screenshot

    result = save_screenshot(req.image_base64, req.title, user_id=owner_user_id(user))
    if not result.get("success"):
        raise HTTPException(status_code=400, detail=result.get("message", "截图保存失败"))
    return result


# ---------- 3. 引用网页 ----------
@app.post("/api/v1/attachments/webpage")
async def attachment_webpage(req: WebRefRequest):
    """抓取网页正文作为对话附件"""
    from backend.modules.attachments.service import fetch_webpage

    result = await fetch_webpage(req.url)
    if not result.get("success"):
        raise HTTPException(status_code=400, detail=result.get("message", "抓取失败"))
    return result


# ---------- 4. 添加文件（工作区已有文件） ----------
@app.get("/api/v1/attachments/workspace-files")
async def attachment_workspace_files(project_id: Optional[int] = None,
                                     db: Session = Depends(get_db),
                                     user=Depends(get_optional_user)):
    """列出可引用的既有文件（交付物 / 历史上传）"""
    from backend.modules.attachments.service import list_workspace_files

    return list_workspace_files(
        project_id,
        user_id=owner_user_id(user),
        visible_project_ids=_visible_pids(db, user),
    )


@app.post("/api/v1/attachments/file-ref")
async def attachment_file_ref(req: FileRefRequest, db: Session = Depends(get_db),
                              user=Depends(get_optional_user)):
    """把工作区内既有文件转为对话附件"""
    from backend.modules.attachments.service import build_file_reference

    # 越权与不存在统一返回「文件不存在」，不泄露他人文件是否存在
    result = build_file_reference(
        req.path,
        user_id=owner_user_id(user),
        visible_project_ids=_visible_pids(db, user),
    )
    if not result.get("success"):
        raise HTTPException(status_code=400, detail=result.get("message", "引用失败"))
    return result


# ---------- 5. 引用笔记 ----------
@app.get("/api/v1/notes")
async def list_notes(project_id: Optional[int] = None, q: Optional[str] = None,
                     db: Session = Depends(get_db), user=Depends(get_optional_user)):
    """笔记列表（支持项目过滤与关键词搜索）"""
    query = _scope_owned(db.query(Note), Note, scope_user_id(user))
    if project_id:
        query = query.filter(Note.project_id == project_id)
    if q:
        like = f"%{q}%"
        query = query.filter((Note.title.like(like)) | (Note.content.like(like)))
    notes = query.order_by(Note.is_pinned.desc(), Note.updated_at.desc()).limit(200).all()
    return {"success": True, "notes": [_note_brief(n) for n in notes], "total": len(notes)}


def _require_note(db: Session, note_id: int, user) -> Note:
    """笔记归属守卫：越权与不存在都返回 404"""
    note = _scope_owned(
        db.query(Note).filter(Note.id == note_id), Note, scope_user_id(user)
    ).first()
    if not note:
        raise HTTPException(status_code=404, detail="笔记不存在")
    return note


@app.post("/api/v1/notes")
async def create_note(req: NoteUpsertRequest, db: Session = Depends(get_db),
                      user=Depends(get_optional_user)):
    """新建笔记"""
    note = Note(
        title=(req.title or "未命名笔记")[:255],
        content=req.content or "",
        tags=req.tags,
        project_id=req.project_id,
        is_pinned=bool(req.is_pinned),
        user_id=owner_user_id(user),
    )
    db.add(note)
    db.commit()
    db.refresh(note)
    return {"success": True, "note": _note_brief(note), "message": "笔记已创建"}


@app.get("/api/v1/notes/{note_id}")
async def get_note(note_id: int, db: Session = Depends(get_db),
                   user=Depends(get_optional_user)):
    """笔记详情"""
    note = _require_note(db, note_id, user)
    data = _note_brief(note)
    data["content"] = note.content or ""
    return {"success": True, "note": data}


@app.put("/api/v1/notes/{note_id}")
async def update_note(note_id: int, req: NoteUpsertRequest, db: Session = Depends(get_db),
                      user=Depends(get_optional_user)):
    """更新笔记"""
    note = _require_note(db, note_id, user)
    if req.title is not None:
        note.title = req.title[:255] or "未命名笔记"
    if req.content is not None:
        note.content = req.content
    if req.tags is not None:
        note.tags = req.tags
    if req.is_pinned is not None:
        note.is_pinned = bool(req.is_pinned)
    if req.project_id is not None:
        note.project_id = req.project_id
    db.commit()
    return {"success": True, "note": _note_brief(note), "message": "笔记已更新"}


@app.delete("/api/v1/notes/{note_id}")
async def delete_note(note_id: int, db: Session = Depends(get_db),
                      user=Depends(get_optional_user)):
    """删除笔记"""
    note = _require_note(db, note_id, user)
    db.delete(note)
    db.commit()
    return {"success": True, "message": "笔记已删除"}


@app.post("/api/v1/notes/{note_id}/ref")
async def note_ref(note_id: int, db: Session = Depends(get_db),
                   user=Depends(get_optional_user)):
    """把笔记转为对话附件"""
    note = _require_note(db, note_id, user)
    content = note.content or ""
    return {
        "success": True,
        "attachment": {
            "kind": "note",
            "title": note.title,
            "source": f"note:{note.id}",
            "content": content,
            "char_count": len(content),
            "meta": {"note_id": note.id},
        },
        "message": f"已引用笔记「{note.title}」，{len(content)} 字",
    }


# ---------- 6. 引用知识库 ----------
def _require_kb(db: Session, kb_id: int, user) -> KnowledgeBase:
    """知识库归属守卫：越权与不存在都返回 404，不泄露知识库是否存在"""
    kb = _scope_owned(
        db.query(KnowledgeBase).filter(KnowledgeBase.id == kb_id),
        KnowledgeBase,
        scope_user_id(user),
    ).first()
    if not kb:
        raise HTTPException(status_code=404, detail="知识库不存在")
    return kb


@app.get("/api/v1/knowledge-bases")
async def list_knowledge_bases(db: Session = Depends(get_db),
                               user=Depends(get_optional_user)):
    """知识库列表"""
    kbs = _scope_owned(
        db.query(KnowledgeBase), KnowledgeBase, scope_user_id(user)
    ).order_by(KnowledgeBase.updated_at.desc()).all()
    return {
        "success": True,
        "knowledge_bases": [
            {
                "id": k.id,
                "name": k.name,
                "description": k.description,
                "doc_count": k.doc_count,
                "updated_at": k.updated_at.isoformat() if k.updated_at else None,
            }
            for k in kbs
        ],
    }


@app.post("/api/v1/knowledge-bases")
async def create_knowledge_base(req: KbUpsertRequest, db: Session = Depends(get_db),
                                user=Depends(get_optional_user)):
    """新建知识库"""
    if not (req.name or "").strip():
        raise HTTPException(status_code=400, detail="知识库名称不能为空")
    kb = KnowledgeBase(name=req.name.strip()[:255], description=req.description, doc_count=0,
                       user_id=owner_user_id(user))
    db.add(kb)
    db.commit()
    db.refresh(kb)
    return {"success": True, "knowledge_base": {"id": kb.id, "name": kb.name, "doc_count": 0},
            "message": "知识库已创建"}


@app.delete("/api/v1/knowledge-bases/{kb_id}")
async def delete_knowledge_base(kb_id: int, db: Session = Depends(get_db),
                                user=Depends(get_optional_user)):
    """删除知识库及其文档"""
    kb = _require_kb(db, kb_id, user)
    db.delete(kb)
    db.commit()
    return {"success": True, "message": "知识库已删除"}


@app.get("/api/v1/knowledge-bases/{kb_id}/docs")
async def list_knowledge_docs(kb_id: int, db: Session = Depends(get_db),
                              user=Depends(get_optional_user)):
    """知识库文档列表"""
    kb = _require_kb(db, kb_id, user)
    docs = db.query(KnowledgeDoc).filter(KnowledgeDoc.kb_id == kb_id).order_by(KnowledgeDoc.id.desc()).all()
    return {
        "success": True,
        "kb": {"id": kb.id, "name": kb.name},
        "docs": [
            {
                "id": d.id,
                "title": d.title,
                "source": d.source,
                "char_count": d.char_count,
                "preview": (d.content or "")[:120].replace("\n", " "),
            }
            for d in docs
        ],
    }


@app.post("/api/v1/knowledge-bases/{kb_id}/docs/upload")
async def upload_knowledge_doc(kb_id: int, file: UploadFile = File(...), db: Session = Depends(get_db),
                               user=Depends(get_optional_user)):
    """上传文档入库（自动提取正文）"""
    from backend.modules.attachments.service import save_upload

    # 归属校验必须在落盘之前，避免越权请求先把文件写进磁盘
    kb = _require_kb(db, kb_id, user)

    result = await save_upload(file, user_id=owner_user_id(user))
    if not result.get("success"):
        raise HTTPException(status_code=400, detail=result.get("message", "上传失败"))
    att = result["attachment"]
    if not (att.get("content") or "").strip():
        raise HTTPException(status_code=400, detail="该文件未能提取到可检索文本，无法入库")

    doc = KnowledgeDoc(
        kb_id=kb_id,
        title=att["title"][:512],
        source=att.get("source"),
        file_path=att.get("file_path"),
        content=att["content"],
        char_count=att["char_count"],
    )
    db.add(doc)
    kb.doc_count = (kb.doc_count or 0) + 1
    db.commit()
    db.refresh(doc)
    return {
        "success": True,
        "doc": {"id": doc.id, "title": doc.title, "char_count": doc.char_count},
        "message": f"已入库「{doc.title}」，{doc.char_count} 字",
    }


@app.delete("/api/v1/knowledge-bases/{kb_id}/docs/{doc_id}")
async def delete_knowledge_doc(kb_id: int, doc_id: int, db: Session = Depends(get_db),
                               user=Depends(get_optional_user)):
    """删除知识库文档"""
    kb = _require_kb(db, kb_id, user)
    doc = db.query(KnowledgeDoc).filter(KnowledgeDoc.id == doc_id, KnowledgeDoc.kb_id == kb_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="文档不存在")
    db.delete(doc)
    kb.doc_count = max(0, (kb.doc_count or 1) - 1)
    db.commit()
    return {"success": True, "message": "文档已删除"}


@app.post("/api/v1/knowledge-bases/{kb_id}/search")
async def search_knowledge_base(kb_id: int, req: KbSearchRequest, db: Session = Depends(get_db),
                                user=Depends(get_optional_user)):
    """在知识库内检索相关片段"""
    from backend.modules.attachments.service import search_knowledge

    kb = _require_kb(db, kb_id, user)
    docs = db.query(KnowledgeDoc).filter(KnowledgeDoc.kb_id == kb_id).all()
    hits = search_knowledge(docs, req.query, req.top_k or 5)
    return {"success": True, "kb": {"id": kb.id, "name": kb.name}, "hits": hits, "total": len(hits)}


@app.post("/api/v1/knowledge-bases/{kb_id}/docs/{doc_id}/ref")
async def knowledge_doc_ref(kb_id: int, doc_id: int, db: Session = Depends(get_db),
                            user=Depends(get_optional_user)):
    """把知识库文档转为对话附件"""
    kb = _require_kb(db, kb_id, user)
    doc = db.query(KnowledgeDoc).filter(KnowledgeDoc.id == doc_id, KnowledgeDoc.kb_id == kb_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="文档不存在")
    kb_name = kb.name if kb else ""
    return {
        "success": True,
        "attachment": {
            "kind": "knowledge",
            "title": (f"{kb_name}/" if kb_name else "") + doc.title,
            "source": f"kb:{kb_id}/doc:{doc.id}",
            "content": doc.content or "",
            "char_count": doc.char_count,
            "meta": {"kb_id": kb_id, "doc_id": doc.id},
        },
        "message": f"已引用知识库文档「{doc.title}」",
    }


# ---------- 7. 引用其他对话 ----------
@app.post("/api/v1/conversations/{conv_id}/ref")
async def conversation_ref(conv_id: int, db: Session = Depends(get_db),
                           user=Depends(get_optional_user)):
    """把指定对话压成摘要作为附件引用"""
    from backend.modules.attachments.service import build_conversation_digest

    # 引用即读取全文，必须走归属守卫，否则可按 ID 拖走他人对话内容
    conv = _require_conversation(db, conv_id, user)
    msgs = db.query(ConversationMessage).filter(
        ConversationMessage.conversation_id == conv_id
    ).order_by(ConversationMessage.id.asc()).all()
    if not msgs:
        raise HTTPException(status_code=400, detail="该对话暂无消息，无法引用")
    return build_conversation_digest(conv, msgs)


# ============================================================
# AI 对话 (核心交互入口)
# ============================================================

def _json_safe(value: Any) -> Any:
    try:
        return json.loads(json.dumps(value, ensure_ascii=False, default=str))
    except Exception:
        return None


def _message_render_data(meta: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(meta, dict):
        return None
    render = meta.get("render")
    merged = dict(render) if isinstance(render, dict) else {}
    if isinstance(meta.get("revision"), dict):
        merged["revision"] = meta["revision"]
    return merged or None


def _inject_history_pairs_into_request(pairs: List[Any], req: "ChatRequest") -> None:
    if not pairs:
        return
    try:
        from backend.modules.attachments.service import build_history_messages

        hist = build_history_messages(pairs)
        if hist:
            ctx = dict(req.context or {})
            ctx["_history_messages"] = hist
            req.context = ctx
    except Exception as e:  # noqa: BLE001 - 历史注入绝不阻断主流程
        print(f"[chat] 历史注入失败: {e}")


_ATTACHMENT_NOTE_RE = re.compile(r"(?:\n\s*\n)?>\s*📎\s*本次附带资料：([^\n]+)")


def _strip_attachment_note(content: Any) -> str:
    text = str(content or "")
    return _ATTACHMENT_NOTE_RE.sub("", text).strip()


def _extract_attachment_titles(meta: Any, content: Any) -> List[str]:
    titles: List[str] = []

    def _push(raw: Any) -> None:
        name = Path(str(raw or "").strip()).name
        if name and name not in titles:
            titles.append(name)

    if isinstance(meta, dict):
        for item in meta.get("attachments") or []:
            if isinstance(item, dict):
                _push(item.get("title") or item.get("source"))
        note = str(meta.get("attachment_note") or "")
        m = _ATTACHMENT_NOTE_RE.search(note)
        if m:
            for part in re.split(r"[、,，；;]\s*", m.group(1).strip()):
                _push(part)

    m = _ATTACHMENT_NOTE_RE.search(str(content or ""))
    if m:
        for part in re.split(r"[、,，；;]\s*", m.group(1).strip()):
            _push(part)

    return titles


def _attachment_file_ts(path: Path) -> float:
    try:
        prefix = path.name.split("_", 2)
        if len(prefix) >= 2:
            stamp = time.strptime(prefix[0] + "_" + prefix[1], "%Y%m%d_%H%M%S")
            return time.mktime(stamp)
    except Exception:
        pass
    try:
        return path.stat().st_mtime
    except Exception:
        return 0.0


def _restore_legacy_attachments(user_id: Optional[int], titles: List[str], ref_ts: Optional[float]) -> List[Dict[str, Any]]:
    if user_id is None or not titles:
        return []
    try:
        from backend.modules.attachments.service import attachment_dir, extract_text_from_path, IMAGE_SUFFIXES

        base = attachment_dir(user_id)
        restored: List[Dict[str, Any]] = []
        seen_paths = set()
        for title in titles:
            safe_title = Path(title).name
            matches = [p for p in base.glob(f"*_{safe_title}") if p.is_file()]
            if not matches:
                continue

            def _score(p: Path) -> tuple:
                pts = _attachment_file_ts(p)
                if ref_ts:
                    return (0 if pts <= ref_ts else 1, abs((ref_ts or 0.0) - pts))
                return (0, -pts)

            path = sorted(matches, key=_score)[0]
            if str(path) in seen_paths:
                continue
            seen_paths.add(str(path))

            suffix = path.suffix.lower()
            is_image = suffix in IMAGE_SUFFIXES
            text = extract_text_from_path(path)
            restored.append({
                "kind": "image" if is_image else "file",
                "title": safe_title,
                "source": safe_title,
                "file_path": str(path),
                "mime_type": None,
                "size": path.stat().st_size,
                "content": text,
                "char_count": len(text),
                "meta": {"suffix": suffix, "restored_from_legacy_message": True, "extracted": bool(text)},
            })
        return restored
    except Exception as e:  # noqa: BLE001 - 旧附件恢复失败只降级
        logger.warning("恢复旧消息附件失败: %s", e)
        return []

def _inject_history_into_request(db: Session, req: "ChatRequest") -> None:
    """
    把指定会话最近的历史消息（经 token 压缩）注入 req.context['_history_messages']，
    供多轮对话在 LLM 侧获得上下文。Fail-Safe：任何异常仅告警，不阻断请求。
    """
    if not req.conversation_id:
        return
    try:
        from backend.modules.attachments.service import HISTORY_FETCH_LIMIT

        recent = (
            db.query(ConversationMessage)
            .filter(ConversationMessage.conversation_id == req.conversation_id)
            .order_by(ConversationMessage.id.desc())
            .limit(HISTORY_FETCH_LIMIT)
            .all()
        )
        pairs = [(m.role, m.content) for m in reversed(recent)]
        _inject_history_pairs_into_request(pairs, req)
    except Exception as e:  # noqa: BLE001 - 历史注入绝不阻断主流程
        print(f"[chat] 历史注入失败: {e}")


def _build_fast_sample_size_reference(attachments: Optional[List[Dict[str, Any]]]) -> Optional[Dict[str, str]]:
    """
    为样本量快速通道直接拼接文本附件，避免走 LLM 语义压缩。
    仅使用已抽取出的文本内容；若附件没有可读文本，则返回 None 交由常规流程处理。
    """
    if not attachments:
        return None

    blocks: List[str] = []
    labels: List[str] = []
    for idx, item in enumerate(attachments, start=1):
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or item.get("source") or f"附件{idx}")[:120]
        content = item.get("content")
        if not isinstance(content, str):
            continue
        text = content.strip()
        if not text:
            continue
        if len(text) > 120000:
            text = text[:120000].rstrip() + "\n\n[以下附件内容过长，已截断]"
        labels.append(title)
        blocks.append(f"### 资料 {len(blocks) + 1}｜引用文件：{title}\n{text}")

    if not blocks:
        return None

    return {
        "message_prefix": (
            "以下是用户随本次提问附带的参考资料，请优先基于资料内容作答：\n\n"
            + "\n\n".join(blocks)
        ),
        "attachment_note": "\n\n> 📎 本次附带资料：" + "、".join(labels),
    }


async def _try_fast_sample_size_chat(req: "ChatRequest") -> Optional[Dict[str, Any]]:
    """
    样本量请求优先走本地解析与计算，避免绕过重型 Agent / LLM 链路导致长时间等待。
    若参数不足或附件不可读，则返回 None，交由常规流程兜底。
    """
    original_message = req.message or ""
    try:
        from backend.core.agents.research_agent import ResearchAgent

        agent = ResearchAgent(module=req.module or "general")
        await agent.perceive(original_message, context=req.context or {}, module=req.module or "general")
        if agent._perceived.get("module") != "sample_size":
            return None

        attachment_note = ""
        fast_ref = _build_fast_sample_size_reference(req.attachments or [])
        if fast_ref:
            req.message = fast_ref["message_prefix"] + "\n【用户问题】\n" + (
                original_message or "请基于以上资料进行样本量计算"
            )
            attachment_note = fast_ref["attachment_note"]

        await agent.perceive(req.message or "", context=req.context or {}, module="sample_size")
        ss_result = agent._handle_sample_size_action(req.message or "")
        if not ss_result:
            # 未产出结果（如用户要求「二次推算」被放行给 LLM）：
            # 回滚上面替换过的 message，否则常规流程会再注入一次附件，正文重复。
            req.message = original_message
            return None

        data = dict(ss_result.get("data") or {})
        data.setdefault("render_type", "deliverable")
        data["fast_path"] = "sample_size"
        return {
            "reply": ss_result.get("reply", ""),
            "suggestions": list(agent._get_knowledge("sample_size").get("suggestions", []) or []),
            "data": data,
            "module": "sample_size",
            "_attachment_note": attachment_note,
        }
    except Exception as e:  # noqa: BLE001 - 快速通道失败只降级
        req.message = original_message
        logger.warning("样本量快速通道失败，回退常规流程: %s", e)
        return None


async def _inject_attachments_into_request(req: "ChatRequest", engine) -> str:
    """
    把本次请求的附件注入到 req（HTTP 与 WS 两个入口共用）：

      - 文本/文档类资料 → build_reference_block 压缩后拼到 req.message 之前；
      - 图片           → 按当前模型能力二选一：
            支持视觉 → 转多模态 parts 存入 req.context['_vision_parts']，
                       由 Agent 构造 messages 时挂载，真正把图交给模型看；
            不支持   → 调 OCR 微服务识别成文本，并入参考资料块。

    返回「本次附带资料」标注（供落库的用户消息使用）。

    Fail-Safe：任何异常仅告警并降级，绝不阻断对话主流程。
    """
    if not getattr(req, "attachments", None):
        return ""
    note = ""
    try:
        from backend.modules.attachments.service import (
            build_reference_block,
            build_vision_parts,
            collect_image_items,
            is_image_attachment,
            ocr_image_items,
        )

        attachments = list(req.attachments)
        image_items = collect_image_items(attachments)
        # 图片已单独处理，不能再交给 build_reference_block——否则会落成
        # 「图片附件，未提取文本」占位，反而让模型误判为「用户没上传」。
        text_attachments = [a for a in attachments if not is_image_attachment(a)]

        ref_block = ""
        if text_attachments:
            ref_block = await build_reference_block(
                text_attachments, llm_service=engine.llm_service
            ) or ""

        image_block = ""
        vision_parts: List[Dict[str, Any]] = []
        if image_items:
            supports_vision = False
            try:
                supports_vision = bool(engine.llm_service.supports_vision())
            except Exception:  # noqa: BLE001 - 判定失败按不支持处理
                supports_vision = False

            if supports_vision:
                vision_parts = build_vision_parts(image_items)

            if vision_parts:
                image_block = (
                    f"【图片附件】本次问题附带 {len(vision_parts)} 张图片，"
                    "图片已直接提供给模型，请结合图像内容作答。"
                )
            else:
                ocr_texts = await ocr_image_items(image_items)
                rendered = [
                    (it.get("title") or it.get("path") or "图片", ocr_texts[it["path"]])
                    for it in image_items
                    if ocr_texts.get(it.get("path") or "")
                ]
                if rendered:
                    image_block = "【图片附件（OCR 识别结果）】\n" + "\n\n".join(
                        f"—— 图片：{title} ——\n{txt}" for title, txt in rendered
                    )
                else:
                    # 两条通道都不可用时，如实说明，避免模型臆测「没有附件」
                    image_block = (
                        f"【图片附件】本次问题附带 {len(image_items)} 张图片，"
                        "但当前模型不支持图像理解且 OCR 识别不可用，无法读取图片内容。"
                        "请改用文本方式提供资料，或在设置中切换为具备视觉能力的模型后重试。"
                    )

        if vision_parts:
            ctx = dict(req.context or {})
            ctx["_vision_parts"] = vision_parts
            req.context = ctx

        merged = "\n\n".join(b for b in (ref_block, image_block) if b)
        if merged:
            req.message = merged + "\n【用户问题】\n" + (
                req.message or "请基于以上资料进行分析"
            )

        labels = [
            str(a.get("title") or a.get("source") or "附件")[:60] for a in attachments
        ]
        note = "\n\n> 📎 本次附带资料：" + "、".join(labels)
    except Exception as e:  # noqa: BLE001 - 附件注入绝不阻断主流程
        print(f"[chat] 附件注入失败: {e}")
    return note


# 正在运行的聊天生成任务登记表：key=conversation_id 字符串，value={"task","canceled"}。
# 仅用于「停止」按钮：前端 abort 只断开连接，不会取消后端任务，必须由
# /api/v1/chat/cancel 显式取消正在跑的 asyncio task，否则后端仍会烧 token 跑完。
_chat_running_tasks: Dict[str, Dict[str, Any]] = {}


def _save_user_message_only(db: Session, req: "ChatRequest", original_message: str,
                            attachment_note: str) -> None:
    """停止聊天时仅落盘用户提问：保留问题、不写 AI 回复。

    会话切换时前端会用服务端消息覆盖本地缓存，故用户提问必须在服务端留下，
    否则「停止后切换会话再回来」会丢失这条提问。
    """
    conv = db.query(Conversation).filter(Conversation.id == req.conversation_id).first()
    if not conv:
        return
    user_msg = ConversationMessage(
        conversation_id=req.conversation_id,
        role="user",
        content=(original_message or "") + (attachment_note or ""),
        module="general",
        meta={
            "original_message": original_message or "",
            "attachments": _json_safe(req.attachments or []),
            "attachment_note": attachment_note or "",
            "stopped": True,
        },
    )
    db.add(user_msg)
    db.flush()
    conv.message_count += 1
    if conv.title == "新对话" and original_message:
        conv.title = original_message[:30] + ("..." if len(original_message) > 30 else "")
    db.commit()


@app.post("/api/v1/chat/cancel")
async def cancel_chat(req: CancelChatRequest, db: Session = Depends(get_db),
                      user=Depends(get_optional_user)):
    """停止指定会话正在运行的聊天生成任务（前端「停止」按钮调用）。"""
    # 归属校验先行：会话不存在或非本人一律 404（与其它会话端点口径一致），
    # 避免用「有没有任务在跑」反推他人会话的存在性。
    _require_conversation(db, req.conversation_id, user)

    key = str(req.conversation_id)
    entry = _chat_running_tasks.get(key)
    if not entry:
        # 任务已结束或从未登记：视为已停止，前端无需区分（幂等）。
        return {"success": True, "canceled": False, "message": "no running task"}

    entry["canceled"] = True
    task = entry.get("task")
    if task is not None and not task.done():
        task.cancel()
        logger.info("[chat.cancel] conversation_id=%s task_canceled=true", req.conversation_id)
        return {"success": True, "canceled": True}

    logger.info("[chat.cancel] conversation_id=%s task_canceled=false (already done)", req.conversation_id)
    return {"success": True, "canceled": False, "message": "task already finished"}


@app.post("/api/v1/chat")
async def chat(req: ChatRequest, db: Session = Depends(get_db),
               user=Depends(get_optional_user)):
    trace_id = ""
    try:
        raw_trace_id = None
        if isinstance(req.context, dict):
            raw_trace_id = req.context.get("trace_id") or req.context.get("request_id")
        trace_id = str(raw_trace_id).strip() if raw_trace_id else uuid.uuid4().hex[:12]
    except Exception:
        trace_id = uuid.uuid4().hex[:12]
    started_at = time.perf_counter()
    logger.info(
        "[chat.trace.start] trace_id=%s module=%s conversation_id=%s model_id=%s user_id=%s attachments=%s message_len=%s",
        trace_id,
        req.module or "general",
        req.conversation_id,
        req.model_id,
        getattr(user, "id", None),
        len(req.attachments or []),
        len(req.message or ""),
    )

    # 登记本会话正在运行的任务，供 /api/v1/chat/cancel 取消。
    # 无 conversation_id 的一次性调用无法被停止，也无需登记。
    _conv_key = str(req.conversation_id) if req.conversation_id else None
    original_message = req.message
    attachment_note = ""
    if _conv_key:
        _chat_running_tasks[_conv_key] = {"task": asyncio.current_task(), "canceled": False}

    try:
        # 归属校验放在跑引擎之前：越权请求不该白白消耗一次模型调用，
        # 也不该在他人会话里落下任何消息（越权与不存在统一 404）
        if req.conversation_id:
            _require_conversation(db, req.conversation_id, user)

        # ---- 身份注入：让 Agent 内部的模块处理器按调用者归属收敛 ----
        # Agent 内部（GRADE/Meta/仪表盘等处理器）直接读服务层，绕过了端点层的
        # scope_user_id/active_scope_id 注入，默认参数 None 会走「不过滤」分支，
        # 等于在聊天通道里拿到跨用户读权限。这里把两个口径塞进 context，
        # 由处理器自行取用（context 是按具体键读取的，不会整体拼进提示词）。
        _ctx = dict(req.context or {})
        _ctx["_scope_user_id"] = scope_user_id(user)
        _ctx["_active_scope_id"] = active_scope_id(user)
        # 新建数据的归属口径与可见范围不同：管理员建的项目也要落到自己名下，
        # 不能像 scope_user_id 那样为 None（否则会写成无主项目）。
        _ctx["_owner_user_id"] = owner_user_id(user)
        _ctx["trace_id"] = trace_id
        req.context = _ctx

        # ---- 多轮历史注入：取该会话最近消息，经 token 压缩后供 LLM 使用 ----
        _inject_history_into_request(db, req)

        # ---- 附件/引用注入：文本资料并入参考资料块；图片按模型能力走视觉直传或 OCR ----
        result = await _try_fast_sample_size_chat(req)
        if result:
            attachment_note = str(result.pop("_attachment_note", "") or "")
            logger.info(
                "[chat.trace.fast_path] trace_id=%s module=%s conversation_id=%s fast_path=%s",
                trace_id,
                "sample_size",
                req.conversation_id,
                "sample_size",
            )
        else:
            from backend.core.engine import HookLoopEngine

            # 先建引擎：后续附件压缩需要复用其 LLM 服务做语义摘要（超长资料才触发），
            # 图片通道也依赖它判定「当前模型是否支持视觉」。
            engine = HookLoopEngine(
                model_id=req.model_id, user_id=user.id if user else None,
                interactive=True,
            )
            attachment_note = await _inject_attachments_into_request(req, engine)
            result = await engine.process(req)

        if not isinstance(result.get("data"), dict):
            result["data"] = {}
        result["data"]["trace_id"] = trace_id

        # 如果指定了 conversation_id，自动保存消息到数据库
        if req.conversation_id:
            conv = db.query(Conversation).filter(Conversation.id == req.conversation_id).first()
            if conv:
                # 保存用户消息（存原始问题 + 附件标注，不存整段注入正文）
                user_msg = ConversationMessage(
                    conversation_id=req.conversation_id,
                    role="user",
                    content=(original_message or "") + attachment_note,
                    module=result.get("module", "general"),
                    meta={
                        "original_message": original_message or "",
                        "attachments": _json_safe(req.attachments or []),
                        "attachment_note": attachment_note,
                    },
                )
                db.add(user_msg)
                db.flush()

                # 保存 AI 回复
                ai_msg = ConversationMessage(
                    conversation_id=req.conversation_id,
                    role="ai",
                    content=result.get("reply", ""),
                    module=result.get("module", "general"),
                    suggestions=result.get("suggestions"),
                    meta={
                        "render": _json_safe(result.get("data") or {}),
                        "source_user_message_id": user_msg.id,
                    },
                )
                db.add(ai_msg)
                db.flush()
                result["data"]["conversation_message_id"] = ai_msg.id
                result["data"]["source_user_message_id"] = user_msg.id

                # 更新会话元数据
                conv.message_count += 2
                # 第一条消息时自动生成标题（取用户消息前 30 字）
                if conv.title == "新对话" and original_message:
                    conv.title = original_message[:30] + ("..." if len(original_message) > 30 else "")
                db.commit()

        elapsed_ms = int((time.perf_counter() - started_at) * 1000)
        logger.info(
            "[chat.trace.done] trace_id=%s module=%s final_module=%s conversation_id=%s elapsed_ms=%s reply_len=%s",
            trace_id,
            req.module or "general",
            result.get("module", "general"),
            req.conversation_id,
            elapsed_ms,
            len(result.get("reply", "") or ""),
        )
        return result
    except asyncio.CancelledError:
        # 用户点了「停止」：保留用户提问（写库）、不落 AI 回复。
        # 这里不再向上抛 CancelledError：抛出会让 ASGI 层在客户端已断开的情况下
        # 再尝试回一个 500（日志噪音、语义也不对）。此协程到此结束，取消已达成。
        elapsed_ms = int((time.perf_counter() - started_at) * 1000)
        logger.info(
            "[chat.trace.canceled] trace_id=%s module=%s conversation_id=%s elapsed_ms=%s",
            trace_id,
            req.module or "general",
            req.conversation_id,
            elapsed_ms,
        )
        if req.conversation_id:
            try:
                _save_user_message_only(db, req, original_message, attachment_note)
            except Exception:
                logger.exception(
                    "[chat.trace.canceled.save_failed] trace_id=%s conversation_id=%s",
                    trace_id,
                    req.conversation_id,
                )
        return {
            "reply": "",
            "module": req.module or "general",
            "suggestions": [],
            "data": {"trace_id": trace_id, "canceled": True},
        }
    except Exception:
        elapsed_ms = int((time.perf_counter() - started_at) * 1000)
        logger.exception(
            "[chat.trace.error] trace_id=%s module=%s conversation_id=%s elapsed_ms=%s",
            trace_id,
            req.module or "general",
            req.conversation_id,
            elapsed_ms,
        )
        raise
    finally:
        if _conv_key:
            _chat_running_tasks.pop(_conv_key, None)


@app.post("/api/v1/conversations/{conv_id}/messages/{msg_id}/regenerate")
async def regenerate_conversation_message(
    conv_id: int,
    msg_id: int,
    req: RegenerateMessageRequest,
    db: Session = Depends(get_db),
    user=Depends(get_optional_user),
):
    """重新生成并覆盖指定 AI 消息，复用原始问题与附件。"""
    from backend.core.engine import HookLoopEngine

    conv = _require_conversation(db, conv_id, user)
    target = (
        db.query(ConversationMessage)
        .filter(
            ConversationMessage.id == msg_id,
            ConversationMessage.conversation_id == conv.id,
        )
        .first()
    )
    if not target:
        raise HTTPException(status_code=404, detail="未找到指定消息")
    if target.role != "ai":
        raise HTTPException(status_code=400, detail="只能重新生成 AI 回复")

    source_user = (
        db.query(ConversationMessage)
        .filter(
            ConversationMessage.conversation_id == conv.id,
            ConversationMessage.role == "user",
            ConversationMessage.id < target.id,
        )
        .order_by(ConversationMessage.id.desc())
        .first()
    )
    if not source_user:
        raise HTTPException(status_code=400, detail="未找到该回复对应的原始用户问题")

    conv_db_id = int(conv.id)
    target_id = int(target.id)
    source_user_id = int(source_user.id)
    target_module = target.module or "general"
    source_user_module = source_user.module or "general"
    source_meta = source_user.meta if isinstance(source_user.meta, dict) else {}
    original_message = str(source_meta.get("original_message") or _strip_attachment_note(source_user.content) or "").strip()
    attachments = source_meta.get("attachments") or []
    restored_source_meta = None
    if not attachments:
        recovered_titles = _extract_attachment_titles(source_meta, source_user.content)
        ref_ts = None
        if source_user.created_at:
            try:
                ref_ts = source_user.created_at.timestamp()
            except Exception:
                ref_ts = None
        attachments = _restore_legacy_attachments(owner_user_id(user), recovered_titles, ref_ts)
        if attachments:
            restored_source_meta = {
                "original_message": original_message,
                "attachments": _json_safe(attachments),
                "attachment_note": "\n\n> 📎 本次附带资料：" + "、".join(recovered_titles),
                "restored_from_legacy_message": True,
            }
    attachment_titles = [
        str(item.get("title") or item.get("source") or "附件")[:80]
        for item in attachments
        if isinstance(item, dict)
    ]

    trace_id = uuid.uuid4().hex[:12]
    started_at = time.perf_counter()
    logger.info(
        "[chat.trace.start] trace_id=%s module=%s conversation_id=%s model_id=%s user_id=%s attachments=%s message_len=%s regenerate_msg_id=%s",
        trace_id,
        target_module,
        conv_db_id,
        req.model_id,
        getattr(user, "id", None),
        len(attachments),
        len(original_message),
        target_id,
    )

    chat_req = ChatRequest(
        message=original_message,
        module=target_module or source_user_module or "general",
        context=dict(req.context or {}),
        model_id=req.model_id,
        conversation_id=None,
        attachments=attachments,
    )
    _ctx = dict(chat_req.context or {})
    _ctx["_scope_user_id"] = scope_user_id(user)
    _ctx["_active_scope_id"] = active_scope_id(user)
    _ctx["_owner_user_id"] = owner_user_id(user)
    _ctx["trace_id"] = trace_id
    chat_req.context = _ctx

    try:
        from backend.modules.attachments.service import HISTORY_FETCH_LIMIT

        recent = (
            db.query(ConversationMessage)
            .filter(
                ConversationMessage.conversation_id == conv_db_id,
                ConversationMessage.id < source_user_id,
            )
            .order_by(ConversationMessage.id.desc())
            .limit(HISTORY_FETCH_LIMIT)
            .all()
        )
        pairs = [(m.role, m.content) for m in reversed(recent)]
        _inject_history_pairs_into_request(pairs, chat_req)
    except Exception as e:  # noqa: BLE001
        print(f"[chat] 重生成历史注入失败: {e}")

    previous_content = target.content or ""
    previous_updated_at = target.updated_at.isoformat() if target.updated_at else None

    try:
        engine = HookLoopEngine(
            model_id=chat_req.model_id, user_id=user.id if user else None,
            interactive=True,
        )
        await _inject_attachments_into_request(chat_req, engine)
        result = await engine.process(chat_req)
        if not isinstance(result.get("data"), dict):
            result["data"] = {}
        result["data"]["trace_id"] = trace_id

        revision = {
            "type": "regenerated_overwrite",
            "regenerated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "trace_id": trace_id,
            "source_user_message_id": source_user_id,
            "attachment_titles": attachment_titles,
            "previous_updated_at": previous_updated_at,
            "previous_excerpt": previous_content[:200],
        }

        target_meta = {
            "render": _json_safe(result.get("data") or {}),
            "source_user_message_id": source_user_id,
            "revision": revision,
        }
        if restored_source_meta is not None:
            db.query(ConversationMessage).filter(
                ConversationMessage.id == source_user_id,
                ConversationMessage.conversation_id == conv_db_id,
                ConversationMessage.role == "user",
            ).update(
                {
                    ConversationMessage.meta: _json_safe(restored_source_meta),
                    ConversationMessage.updated_at: datetime.utcnow(),
                },
                synchronize_session=False,
            )

        updated_rows = db.query(ConversationMessage).filter(
            ConversationMessage.id == target_id,
            ConversationMessage.conversation_id == conv_db_id,
            ConversationMessage.role == "ai",
        ).update(
            {
                ConversationMessage.content: result.get("reply", ""),
                ConversationMessage.module: result.get("module", target_module),
                ConversationMessage.suggestions: result.get("suggestions"),
                ConversationMessage.meta: _json_safe(target_meta),
                ConversationMessage.updated_at: datetime.utcnow(),
            },
            synchronize_session=False,
        )
        if updated_rows != 1:
            db.rollback()
            raise HTTPException(status_code=409, detail="这条消息在重生成过程中已被更新或删除，请刷新会话后重试")
        db.commit()
        refreshed_target = (
            db.query(ConversationMessage)
            .filter(
                ConversationMessage.id == target_id,
                ConversationMessage.conversation_id == conv_db_id,
            )
            .first()
        )
        if not refreshed_target:
            raise HTTPException(status_code=404, detail="重生成完成前，这条消息已不存在")

        result["data"]["conversation_message_id"] = target_id
        result["data"]["source_user_message_id"] = source_user_id
        result["data"]["revision"] = revision
        result["data"]["updated_at"] = refreshed_target.updated_at.isoformat() if refreshed_target.updated_at else None

        elapsed_ms = int((time.perf_counter() - started_at) * 1000)
        logger.info(
            "[chat.trace.done] trace_id=%s module=%s final_module=%s conversation_id=%s elapsed_ms=%s reply_len=%s regenerate_msg_id=%s",
            trace_id,
            chat_req.module or "general",
            result.get("module", chat_req.module or "general"),
            conv_db_id,
            elapsed_ms,
            len(result.get("reply", "") or ""),
            target_id,
        )
        return result
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        elapsed_ms = int((time.perf_counter() - started_at) * 1000)
        logger.exception(
            "[chat.trace.error] trace_id=%s module=%s conversation_id=%s elapsed_ms=%s regenerate_msg_id=%s",
            trace_id,
            chat_req.module or "general",
            conv_db_id,
            elapsed_ms,
            target_id,
        )
        raise

@app.websocket("/api/v1/ws")
async def websocket_endpoint(ws: WebSocket):
    # WebSocket 不经过 http 中间件，门禁必须在此单独做一遍。
    # 浏览器 WebSocket 无法自定义请求头，故令牌走 ?token= 查询参数。
    # DEPRECATED: 直接 SessionLocal() 未注册到 connection_manager 统一管理，
    # 推荐改为 Depends(get_db) 依赖注入或使用 conn_manager 跟踪的会话包装器。
    from backend.database.connection import SessionLocal
    _db = SessionLocal()
    try:
        _user = get_request_user(ws, _db)
    finally:
        _db.close()
    if _user is None:
        # 1008 = Policy Violation，前端据此提示重新登录
        await ws.close(code=1008, reason="未登录或登录已过期，请先登录")
        return

    await ws.accept()
    # 整条 WS 连接对应同一个已鉴权用户：绑定一次，连接结束时复位。
    _ws_ctx_token = bind_user_id(_user.id)
    try:
        while True:
            data = await ws.receive_text()
            msg = json.loads(data)
            from backend.core.engine import HookLoopEngine
            req = ChatRequest(**msg)
            _inject_history_into_request(_db, req)
            engine = HookLoopEngine(
                model_id=req.model_id, user_id=_user.id, interactive=True
            )
            # WS 入口同样做附件注入（含图片视觉/OCR 通道），与 HTTP 保持一致
            await _inject_attachments_into_request(req, engine)
            result = await engine.process(req)
            await ws.send_text(json.dumps(result, ensure_ascii=False))
    except WebSocketDisconnect:
        pass
    except Exception as e:
        await ws.send_text(json.dumps({"error": str(e)}, ensure_ascii=False))
    finally:
        reset_user_id(_ws_ctx_token)


# ============================================================
# 个人文献库
# ============================================================

class LibraryFolderCreateRequest(BaseModel):
    name: str
    parent_id: Optional[int] = None
    description: Optional[str] = None
    color: Optional[str] = None


class LibraryFolderRenameRequest(BaseModel):
    name: str
    description: Optional[str] = None
    color: Optional[str] = None


class LibraryPaperToggleRequest(BaseModel):
    paper_dict: Dict[str, Any]
    folder_id: Optional[int] = None
    tags: Optional[List[str]] = None


class LibraryMovePapersRequest(BaseModel):
    ids: List[int]
    target_folder_id: Optional[int] = None


class LibraryExportRequest(BaseModel):
    format: str = "md"
    folder_id: Optional[int] = None
    ids: Optional[List[int]] = None
    tag: Optional[str] = None
    keyword: Optional[str] = None


class LibraryChatMessage(BaseModel):
    role: str
    content: str


class LibraryChatRequest(BaseModel):
    messages: List[LibraryChatMessage]
    papers: List[Dict[str, Any]] = []
    folder_id: Optional[int] = None
    mode: Optional[str] = "strict"


@app.get("/api/v1/library/folders")
async def list_library_folders(request: Request):
    # DEPRECATED: 直接 SessionLocal() 未注册到 connection_manager 统一管理，
    # 推荐改为 Depends(get_db) 依赖注入或使用 conn_manager 跟踪的会话包装器。
    from backend.database.connection import SessionLocal
    from backend.modules.library.service import LibraryService
    user_id = request.state.user.id
    db = SessionLocal()
    try:
        folders = LibraryService.list_folders(db, user_id)
        return {"success": True, "folders": folders}
    finally:
        db.close()


@app.post("/api/v1/library/folders")
async def create_library_folder(req: LibraryFolderCreateRequest, request: Request):
    # DEPRECATED: 直接 SessionLocal() 未注册到 connection_manager 统一管理，
    # 推荐改为 Depends(get_db) 依赖注入或使用 conn_manager 跟踪的会话包装器。
    from backend.database.connection import SessionLocal
    from backend.modules.library.service import LibraryService
    user_id = request.state.user.id
    db = SessionLocal()
    try:
        folder = LibraryService.create_folder(
            db, user_id, req.name, req.parent_id, req.description, req.color
        )
        return {"success": True, "folder": folder}
    finally:
        db.close()


@app.delete("/api/v1/library/folders/{folder_id}")
async def delete_library_folder(folder_id: int, request: Request):
    from backend.database.connection import SessionLocal
    from backend.modules.library.service import LibraryService
    user_id = request.state.user.id
    db = SessionLocal()
    try:
        ok = LibraryService.delete_folder(db, user_id, folder_id)
        return {"success": ok, "message": "删除成功" if ok else "文件夹不存在"}
    finally:
        db.close()


@app.put("/api/v1/library/folders/{folder_id}")
async def rename_library_folder(folder_id: int, req: LibraryFolderRenameRequest, request: Request):
    from backend.database.connection import SessionLocal
    from backend.modules.library.service import LibraryService
    user_id = request.state.user.id
    db = SessionLocal()
    try:
        folder = LibraryService.rename_folder(
            db, user_id, folder_id, req.name, req.description, req.color
        )
        if not folder:
            return {"success": False, "message": "文件夹不存在或名称为空"}
        return {"success": True, "folder": folder}
    finally:
        db.close()


@app.post("/api/v1/library/export")
async def export_library_papers(req: LibraryExportRequest, request: Request):
    from backend.database.connection import SessionLocal
    from backend.modules.library.service import LibraryService
    user_id = request.state.user.id
    db = SessionLocal()
    try:
        papers = LibraryService.list_papers(
            db, user_id, folder_id=req.folder_id, tag=req.tag, keyword=req.keyword
        )
        if req.ids:
            id_set = set(req.ids)
            papers = [p for p in papers if p.get("id") in id_set]
        result = LibraryService.export_papers(papers, req.format)
        return {"success": True, **result}
    except ValueError as e:
        return {"success": False, "message": str(e)}
    finally:
        db.close()


def _rfc5987_filename(fn: str) -> str:
    import urllib.parse as _q
    ascii_safe = _q.quote(fn, safe="")
    return f"filename*=UTF-8''{ascii_safe}"


_FORMAT_MIMES = {
    "md": ("text/markdown", True),
    "csv": ("text/csv", True),
    "bibtex": ("application/x-bibtex", True),
    "endnote": ("application/x-endnote-refer", True),
}


@app.get("/api/v1/library/export/download")
async def download_library_export(
    request: Request,
    fmt: str = "md",
    folder_id: Optional[int] = None,
    tag: Optional[str] = None,
    keyword: Optional[str] = None,
):
    # DEPRECATED: 直接 SessionLocal() 未注册到 connection_manager 统一管理，
    # 推荐改为 Depends(get_db) 依赖注入或使用 conn_manager 跟踪的会话包装器。
    from backend.database.connection import SessionLocal
    from backend.modules.library.service import LibraryService
    from fastapi.responses import PlainTextResponse, Response
    user_id = request.state.user.id
    db = SessionLocal()
    try:
        papers = LibraryService.list_papers(db, user_id, folder_id=folder_id, tag=tag, keyword=keyword)
        result = LibraryService.export_papers(papers, fmt)
        fmt_l = (result.get("format") or fmt).lower()
        mime, add_charset = _FORMAT_MIMES.get(fmt_l, ("application/octet-stream", True))
        charset = "; charset=utf-8" if add_charset else ""
        content = result.get("content") or ""
        filename = result.get("filename") or f"library_export.{fmt_l}"
        headers = {
            "Content-Disposition": f"attachment; {_rfc5987_filename(filename)}",
            "Cache-Control": "no-store",
        }
        return Response(content=content, media_type=f"{mime}{charset}", headers=headers)
    except ValueError as e:
        return PlainTextResponse(str(e), status_code=400)
    finally:
        db.close()


@app.get("/api/v1/library/papers")
async def list_library_papers(
    request: Request,
    folder_id: Optional[int] = None,
    tag: Optional[str] = None,
    keyword: Optional[str] = None,
):
    from backend.database.connection import SessionLocal
    from backend.modules.library.service import LibraryService
    user_id = request.state.user.id
    db = SessionLocal()
    try:
        papers = LibraryService.list_papers(db, user_id, folder_id=folder_id, tag=tag, keyword=keyword)
        return {"success": True, "papers": papers, "count": len(papers)}
    finally:
        db.close()


@app.post("/api/v1/library/papers/toggle")
async def toggle_library_paper(req: LibraryPaperToggleRequest, request: Request):
    from backend.database.connection import SessionLocal
    from backend.modules.library.service import LibraryService
    user_id = request.state.user.id
    db = SessionLocal()
    try:
        result = LibraryService.toggle_paper(
            db, user_id, req.paper_dict, folder_id=req.folder_id, tags=req.tags
        )
        return {"success": True, **result}
    finally:
        db.close()


@app.delete("/api/v1/library/papers/{library_paper_id}")
async def remove_library_paper(library_paper_id: int, request: Request):
    from backend.database.connection import SessionLocal
    from backend.modules.library.service import LibraryService
    user_id = request.state.user.id
    db = SessionLocal()
    try:
        ok = LibraryService.remove_paper(db, user_id, library_paper_id)
        return {"success": ok, "message": "已取消收藏" if ok else "记录不存在"}
    finally:
        db.close()


@app.post("/api/v1/library/papers/move")
async def move_library_papers(req: LibraryMovePapersRequest, request: Request):
    # DEPRECATED: 直接 SessionLocal() 未注册到 connection_manager 统一管理，
    # 推荐改为 Depends(get_db) 依赖注入或使用 conn_manager 跟踪的会话包装器。
    from backend.database.connection import SessionLocal
    from backend.modules.library.service import LibraryService
    user_id = request.state.user.id
    db = SessionLocal()
    try:
        count = LibraryService.move_papers(db, user_id, req.ids, req.target_folder_id)
        return {"success": True, "moved": count}
    finally:
        db.close()


@app.post("/api/v1/library/chat")
async def library_chat(req: LibraryChatRequest):
    from backend.modules.paper_comparison.service import PaperComparisonService
    svc = PaperComparisonService()
    messages = [{"role": m.role, "content": m.content} for m in req.messages]
    result = await svc.chat_with_library(
        messages,
        list(req.papers or []),
        mode=req.mode or "strict",
    )
    return {"success": True, **result}


# ============================================================
# GRADE 证据评价
# ============================================================

from backend.modules.grade_assessment.service import get_grade_service

class GradeAssessmentRequest(BaseModel):
    project_id: Optional[int] = None
    paper_id: Optional[int] = None
    title: Optional[str] = None
    outcome: Optional[str] = None
    study_type: Optional[str] = "RCT"
    risk_of_bias: Optional[str] = "none"
    inconsistency: Optional[str] = "none"
    indirectness: Optional[str] = "none"
    imprecision: Optional[str] = "none"
    publication_bias: Optional[str] = "none"
    large_effect: Optional[bool] = False
    dose_response: Optional[bool] = False
    plausible_confounding: Optional[bool] = False
    effect_estimate: Optional[str] = None
    confidence_interval: Optional[str] = None
    notes: Optional[str] = None

class GradeUpdateRequest(BaseModel):
    title: Optional[str] = None
    outcome: Optional[str] = None
    study_type: Optional[str] = None
    risk_of_bias: Optional[str] = None
    inconsistency: Optional[str] = None
    indirectness: Optional[str] = None
    imprecision: Optional[str] = None
    publication_bias: Optional[str] = None
    large_effect: Optional[bool] = None
    dose_response: Optional[bool] = None
    plausible_confounding: Optional[bool] = None
    effect_estimate: Optional[str] = None
    confidence_interval: Optional[str] = None
    notes: Optional[str] = None

@app.get("/api/v1/grade/definitions")
async def get_grade_definitions():
    """获取 GRADE 因素定义（供前端渲染表单）"""
    svc = get_grade_service()
    return {"success": True, "definitions": svc.get_factor_definitions()}

@app.get("/api/v1/grade/assessments")
async def list_grade_assessments(
    project_id: Optional[int] = None,
    paper_id: Optional[int] = None,
    db: Session = Depends(get_db),
    user=Depends(get_optional_user),
):
    """列出 GRADE 评价记录"""
    svc = get_grade_service()
    results = svc.list_assessments(db, project_id=project_id, paper_id=paper_id,
                                   user_id=scope_user_id(user))
    return {"success": True, "assessments": results, "count": len(results)}

@app.post("/api/v1/grade/assessments")
async def create_grade_assessment(req: GradeAssessmentRequest, db: Session = Depends(get_db),
                                  user=Depends(get_optional_user)):
    """创建 GRADE 评价记录"""
    svc = get_grade_service()
    data = req.model_dump(exclude_none=True)
    result = svc.create_assessment(db, data, user_id=owner_user_id(user))
    return {"success": True, "assessment": result}

@app.get("/api/v1/grade/assessments/{assessment_id}")
async def get_grade_assessment(assessment_id: int, db: Session = Depends(get_db),
                               user=Depends(get_optional_user)):
    """获取单条 GRADE 评价"""
    svc = get_grade_service()
    result = svc.get_assessment(db, assessment_id, user_id=scope_user_id(user))
    if not result:
        raise HTTPException(status_code=404, detail="GRADE 评价记录不存在")
    return {"success": True, "assessment": result}

@app.put("/api/v1/grade/assessments/{assessment_id}")
async def update_grade_assessment(assessment_id: int, req: GradeUpdateRequest,
                                  db: Session = Depends(get_db),
                                  user=Depends(get_optional_user)):
    """更新 GRADE 评价"""
    svc = get_grade_service()
    updates = req.model_dump(exclude_none=True)
    result = svc.update_assessment(db, assessment_id, updates, user_id=scope_user_id(user))
    if not result:
        raise HTTPException(status_code=404, detail="GRADE 评价记录不存在")
    return {"success": True, "assessment": result}

@app.delete("/api/v1/grade/assessments/{assessment_id}")
async def delete_grade_assessment(assessment_id: int, db: Session = Depends(get_db),
                                  user=Depends(get_optional_user)):
    """删除 GRADE 评价"""
    svc = get_grade_service()
    success = svc.delete_assessment(db, assessment_id, user_id=scope_user_id(user))
    if not success:
        raise HTTPException(status_code=404, detail="GRADE 评价记录不存在")
    return {"success": True, "message": "已删除"}

@app.get("/api/v1/grade/sof-table")
async def get_grade_sof_table(
    project_id: Optional[int] = None,
    db: Session = Depends(get_db),
    user=Depends(get_optional_user),
):
    """生成 GRADE 证据概要表 (Summary of Findings)"""
    svc = get_grade_service()
    sof = svc.generate_sof_table(db, project_id=project_id, user_id=scope_user_id(user))
    return {"success": True, "sof_table": sof}

@app.post("/api/v1/grade/calculate")
async def calculate_grade_quality(req: GradeAssessmentRequest):
    """计算 GRADE 证据等级（不保存，仅预览）"""
    svc = get_grade_service()
    result = svc.calculate_quality(
        study_type=req.study_type or "RCT",
        risk_of_bias=req.risk_of_bias or "none",
        inconsistency=req.inconsistency or "none",
        indirectness=req.indirectness or "none",
        imprecision=req.imprecision or "none",
        publication_bias=req.publication_bias or "none",
        large_effect=req.large_effect or False,
        dose_response=req.dose_response or False,
        plausible_confounding=req.plausible_confounding or False,
    )
    return {"success": True, "result": result}

# ============================================================
# 论文质量诊断与期刊推荐
# ============================================================

from backend.modules.paper_diagnosis.service import get_paper_diagnosis_service

class PaperDiagnosisRequest(BaseModel):
    project_id: Optional[int] = None
    paper_id: Optional[int] = None
    title: Optional[str] = None
    study_type: Optional[str] = None
    text: str = ""
    save: Optional[bool] = True
    # 离线/无网络环境可关闭期刊联网检索；默认开启
    fetch_journals: Optional[bool] = True

@app.get("/api/v1/paper-diagnosis/rubric")
async def get_paper_diagnosis_rubric():
    """获取六维评分量表与等级阈值（供前端展示评分说明）"""
    svc = get_paper_diagnosis_service()
    return {"success": True, "rubric": svc.get_rubric()}

@app.post("/api/v1/paper-diagnosis/diagnose")
async def diagnose_paper(req: PaperDiagnosisRequest, db: Session = Depends(get_db),
                         user=Depends(get_optional_user)):
    """执行论文质量诊断（评分 + 原句证据 + 改进建议 + 联网期刊推荐）

    save=True 时同时落库；正文过短返回 422 业务错误。
    """
    svc = get_paper_diagnosis_service()
    try:
        result = await svc.diagnose(
            text=req.text or "",
            title=req.title or "",
            study_type=req.study_type or "",
            fetch_journals=bool(req.fetch_journals),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    saved = None
    if req.save:
        row = svc.create_report(db, {
            "user_id": owner_user_id(user),
            "project_id": req.project_id,
            "paper_id": req.paper_id,
            "title": result.get("title"),
            "overall_score": result.get("overall_score"),
            "overall_grade": result.get("overall_grade"),
            "llm_assessed": result.get("llm_assessed", False),
            "result": result,
            "meta": {
                "text_length": result.get("text_length"),
                "study_type": result.get("study_type"),
                "journal_sources": (result.get("journal_recommendations") or {}).get("sources", []),
            },
        })
        saved = {"id": row.id, "created_at": row.created_at.isoformat() if row.created_at else None}
    return {"success": True, "result": result, "saved": saved}

@app.get("/api/v1/paper-diagnosis/reports")
async def list_paper_diagnosis_reports(
    project_id: Optional[int] = None,
    paper_id: Optional[int] = None,
    db: Session = Depends(get_db),
    user=Depends(get_optional_user),
):
    """列出论文诊断报告（历史记录）"""
    svc = get_paper_diagnosis_service()
    results = svc.list_reports(db, project_id=project_id, paper_id=paper_id,
                               user_id=scope_user_id(user))
    return {"success": True, "reports": results, "count": len(results)}

@app.get("/api/v1/paper-diagnosis/reports/{report_id}")
async def get_paper_diagnosis_report(report_id: int, db: Session = Depends(get_db),
                                     user=Depends(get_optional_user)):
    """获取单条论文诊断报告"""
    svc = get_paper_diagnosis_service()
    result = svc.get_report(db, report_id, user_id=scope_user_id(user))
    if not result:
        raise HTTPException(status_code=404, detail="论文诊断报告不存在")
    return {"success": True, "report": result}

@app.delete("/api/v1/paper-diagnosis/reports/{report_id}")
async def delete_paper_diagnosis_report(report_id: int, db: Session = Depends(get_db),
                                        user=Depends(get_optional_user)):
    """删除论文诊断报告"""
    svc = get_paper_diagnosis_service()
    success = svc.delete_report(db, report_id, user_id=scope_user_id(user))
    if not success:
        raise HTTPException(status_code=404, detail="论文诊断报告不存在")
    return {"success": True, "message": "已删除"}

# ============================================================
# Meta 分析
# ============================================================

from backend.modules.meta_analysis.service import get_meta_service

class MetaStudyData(BaseModel):
    label: Optional[str] = None
    study_label: Optional[str] = None
    year: Optional[int] = None
    events_exp: Optional[int] = None
    total_exp: Optional[int] = None
    events_ctrl: Optional[int] = None
    total_ctrl: Optional[int] = None
    mean_exp: Optional[float] = None
    sd_exp: Optional[float] = None
    n_exp: Optional[int] = None
    mean_ctrl: Optional[float] = None
    sd_ctrl: Optional[float] = None
    n_ctrl: Optional[int] = None

class MetaAnalysisRequest(BaseModel):
    # model_type 与 Pydantic v2 保护命名空间 "model_" 冲突，字段名为前端既有契约不可改。
    model_config = ConfigDict(protected_namespaces=())

    studies: List[MetaStudyData]
    effect_measure: Optional[str] = "OR"
    model_type: Optional[str] = "random"
    confidence_level: Optional[float] = 0.95

class MetaAnalysisCreateRequest(BaseModel):
    # 同上，关闭 "model_" 保护命名空间检查。
    model_config = ConfigDict(protected_namespaces=())

    title: Optional[str] = None
    outcome: Optional[str] = None
    project_id: Optional[int] = None
    grade_assessment_id: Optional[int] = None
    effect_measure: Optional[str] = "OR"
    model_type: Optional[str] = "random"
    studies: List[Dict[str, Any]] = []
    notes: Optional[str] = None

@app.post("/api/v1/meta-analysis/calculate")
async def calculate_meta_analysis(req: MetaAnalysisRequest):
    """计算 Meta 分析（不保存）"""
    svc = get_meta_service()
    result = svc.run_meta_analysis(
        studies=[s.model_dump() for s in req.studies],
        effect_measure=req.effect_measure or "OR",
        model_type=req.model_type or "random",
        confidence_level=req.confidence_level or 0.95,
    )
    return {"success": True, "result": result}

@app.get("/api/v1/meta-analysis")
async def list_meta_analyses(
    project_id: Optional[int] = None,
    db: Session = Depends(get_db),
    user=Depends(get_optional_user),
):
    """列出 Meta 分析记录"""
    svc = get_meta_service()
    results = svc.list_analyses(db, project_id=project_id, user_id=scope_user_id(user))
    return {"success": True, "analyses": results, "count": len(results)}

@app.post("/api/v1/meta-analysis")
async def create_meta_analysis(req: MetaAnalysisCreateRequest, db: Session = Depends(get_db),
                               user=Depends(get_optional_user)):
    """创建 Meta 分析记录（含研究结果）"""
    svc = get_meta_service()
    data = req.model_dump(exclude_none=True)
    result = svc.create_analysis(db, data, user_id=owner_user_id(user))
    return {"success": True, "result": result}

@app.get("/api/v1/meta-analysis/{analysis_id}")
async def get_meta_analysis(analysis_id: int, db: Session = Depends(get_db),
                            user=Depends(get_optional_user)):
    """获取单条 Meta 分析"""
    svc = get_meta_service()
    result = svc.get_analysis(db, analysis_id, user_id=scope_user_id(user))
    if not result:
        raise HTTPException(status_code=404, detail="Meta 分析记录不存在")
    return {"success": True, "result": result}

@app.delete("/api/v1/meta-analysis/{analysis_id}")
async def delete_meta_analysis(analysis_id: int, db: Session = Depends(get_db),
                               user=Depends(get_optional_user)):
    """删除 Meta 分析"""
    svc = get_meta_service()
    deleted = svc.delete_analysis(db, analysis_id, user_id=scope_user_id(user))
    if not deleted:
        raise HTTPException(status_code=404, detail="Meta 分析记录不存在")
    return {"success": True, "message": "已删除"}

# ============================================================
# 交付物质量检查 Loop + 项目自动完成
# ============================================================

class LoopCheckRequest(BaseModel):
    content: str
    module: str = "general"
    project_context: str = ""


@app.post("/api/v1/loop-check")
async def loop_check(req: LoopCheckRequest):
    """对交付物内容执行质量检查Loop"""
    from backend.core.loop_checker import LoopChecker
    from backend.core.llm_service import LLMService

    # 注入当前请求用户的私有活跃模型（无个人模型时为内置维塔，恒可用），
    # 让第 9 项 llm_supplement_check 真正执行：登录门禁中间件已 bind 了
    # ContextVar，无参构造即可解析出该用户自己的模型，保证用户间配置隔离。
    # 传 None 的后果并不是「回填 score=100 把 total_score 抬成假满分」——被跳过的
    # 该项不计入权重（见 loop_checker._calculate_total_score 的 check["skipped"] 分支），
    # 总分照样可信；真正的损失是静默少一个维度的覆盖，且下面的 budget 透传会
    # 因该项提前返回而失效。
    _llm = None
    try:
        _llm = LLMService()
    except Exception as exc:
        # 不静默：LLM 拿不到会直接决定第 9 项被跳过，必须留痕。
        # 本模块无 logger（见 :517 同样的处置），故用 print。
        print(
            f"[loop-check] 构造 LLMService 失败，第 9 项将跳过: "
            f"{type(exc).__name__}: {exc}"
        )
        _llm = None

    checker = LoopChecker(llm_service=_llm)
    # budget=None = 取消客户端 240s 匹配的 230s 子预算，允许 LLMService 断链重连+续跑。
    # 说明：本端点自身不设 asyncio.wait_for 网关，超时控制完全交给前端（前端 api.js 已改为不超时），
    # 让 LoopChecker 内的 LLM 补充检查可按重试/失败转移跑完。
    result = await checker.check(
        req.content, req.module, req.project_context, budget=None
    )
    return result


@app.get("/api/v1/deliverables/supplement-progress")
async def get_deliverable_supplement_progress(
    task_key: str,
    user=Depends(get_optional_user),
):
    """获取「对话单篇交付物补到满分」后台任务的实时进度（前端轮询用）。

    对话链路生成单篇交付物后，若首次质检未达满分，会在后台起一个
    asyncio 任务继续补充迭代；本端点按 task_key 返回该任务的当前状态。
    """
    from backend.core.agents.research_agent import ResearchAgent
    task = ResearchAgent._deliverable_supplement_tasks.get(str(task_key))
    if not task:
        return {"status": "idle", "task_key": task_key}
    return task


class AutoCompleteRequest(BaseModel):
    project_id: str
    stages: Optional[List[str]] = None
    # 截断模式：执行到该 module 为止，其后阶段记为 skipped。
    # 不传（None）时按需求取默认值 sap_generation（RCT/RWE 均跑到
    # SAP 统计分析计划为止）；显式传空串 "" 表示要跑完整条流水线。
    stop_after_module: Optional[str] = None


@app.post("/api/v1/projects/{project_id}/auto-complete")
async def auto_complete_project(
    project_id: str,
    req: AutoCompleteRequest,
    user=Depends(get_optional_user),
):
    """自动完成科研项目，生成全流程交付物并执行Loop检查"""
    from backend.modules.project_management.auto_complete import (
        ProjectAutoComplete,
        DEFAULT_STOP_AFTER_MODULE,
    )
    _require_project_info(project_id, user)  # 归属校验：越权 404
    svc = ProjectAutoComplete(user_id=user.id if user else None)
    # 默认截断只作用于「全流程」请求（stages 未指定）。
    # 若调用方显式点名了阶段（例如前端单独重生成 CSR 研究报告），
    # 再叠加默认截断会与之取交集后清空执行清单，导致 CSR 永远无法生成——
    # 那属于把默认策略变成硬性禁止，不是本需求要的效果。
    if req.stop_after_module is None:
        stop_after = DEFAULT_STOP_AFTER_MODULE if req.stages is None else None
    else:
        # 空串是「显式要求跑完整条流水线」的转义写法
        stop_after = req.stop_after_module or None
    result = await svc.auto_complete(
        project_id, req.stages, stop_after_module=stop_after,
    )
    return result


@app.get("/api/v1/projects/{project_id}/auto-complete/progress")
async def get_auto_complete_progress(project_id: str, user=Depends(get_optional_user)):
    """获取自动完成任务的实时进度（前端轮询用）"""
    from backend.core.agents.research_agent import ResearchAgent
    _require_project_info(project_id, user)  # 归属校验：越权 404
    task = ResearchAgent._auto_complete_tasks.get(str(project_id))
    if task:
        #region debug-point acp-spinner-stuck-unresponsive: stale running upgrade
        # 已知卡点：in-memory task 仍标记为 running，但其内嵌 progress.updated_at 已
        # 长时间停滞（超过 LONG_DOC_TIMEOUT=900s 的安全冗余 1200s = 20 min），说明
        # 对应 asyncio task 已实际卡死/被同步操作阻塞/LLM 无限重试未被上层 cancel
        # 捕获——用户会看到 spinner 永久转动（今天的真实症状）。
        #
        # Fail-Safe：只升级 STATUS=running 的任务，避免对已完成/已失败/已取消状态
        # 做任何修改；且只读 updated_at，不直接写入文件，不会破坏下游落盘逻辑。
        # 取消条件：status in (running, started, awaiting_data) 且 updated_at 停滞
        # 超过 STALE_RUNNING_CANCEL_S = 1200 秒。
        import datetime as _stale_dt
        STALE_RUNNING_CANCEL_S = 1200
        _raw = str(task.get("status") or "").strip().lower()
        if _raw in ("running", "started", "awaiting_data"):
            _prog = task.get("progress") or {}
            _stale = None
            try:
                _upd_raw = None
                if isinstance(_prog, dict):
                    _upd_raw = _prog.get("updated_at")
                if _upd_raw is None:
                    _upd_raw = task.get("updated_at")
                if _upd_raw:
                    if isinstance(_upd_raw, str):
                        # 允许带/不带 Z/毫秒的 ISO 8601
                        _s = str(_upd_raw).replace("Z", "+00:00")
                        try:
                            _stale = _stale_dt.datetime.fromisoformat(_s)
                        except Exception:
                            pass
                    elif isinstance(_upd_raw, (int, float)):
                        try:
                            _stale = _stale_dt.datetime.fromtimestamp(float(_upd_raw))
                        except Exception:
                            pass
                if _stale is None:
                    # 取不到 updated_at 时按 created_at/started_at 降级
                    for _k in ("started_at", "created_at"):
                        _v = task.get(_k)
                        if _v:
                            try:
                                _s = str(_v).replace("Z", "+00:00")
                                _stale = _stale_dt.datetime.fromisoformat(_s)
                                break
                            except Exception:
                                pass
                if _stale is not None:
                    # 一律按 UTC/naive 比较：把带时区的去 tzinfo 后转 naive
                    _now = _stale_dt.datetime.now()
                    if _stale.tzinfo is not None:
                        _stale = _stale.astimezone(_stale_dt.timezone.utc).replace(tzinfo=None)
                        _now = _stale_dt.datetime.utcnow()
                    _delta_s = (_now - _stale).total_seconds()
                    if _delta_s > STALE_RUNNING_CANCEL_S:
                        _cancel_msg = (
                            "任务长时间无进度更新（已超过 "
                            f"{STALE_RUNNING_CANCEL_S // 60} 分钟），"
                            "已自动中止，请重新启动自动完成。"
                        )
                        # 更新 in-memory task，下次轮询直接返回 cancel，不再二次判定
                        task["status"] = "cancel"
                        if not task.get("error"):
                            task["error"] = _cancel_msg
                        if isinstance(_prog, dict):
                            _prog_new = dict(_prog)
                            _prog_new["status"] = "canceled"
                            _prog_new["current_status"] = "canceled"
                            _prog_new["message"] = _cancel_msg
                            task["progress"] = _prog_new
                        # 同步写入 lifecycle 文件，保证容器重启后的 fallback 也能读到 cancel
                        try:
                            import json as _sj
                            from pathlib import Path as _sP
                            from backend.config import settings as _sS
                            _sdir = _sP(_sS.DATA_DIR) / "auto_complete_lifecycle"
                            _sdir.mkdir(parents=True, exist_ok=True)
                            _sfp = _sdir / f"pid_{project_id}.json"
                            if _sfp.exists() and _sfp.is_file():
                                try:
                                    _sd = _sj.loads(_sfp.read_text(encoding="utf-8"))
                                    _sd["status"] = "cancel"
                                    if not _sd.get("error"):
                                        _sd["error"] = _cancel_msg
                                    _sdp = _sd.get("progress")
                                    if isinstance(_sdp, dict):
                                        _sdp = dict(_sdp)
                                        _sdp["status"] = "canceled"
                                        _sdp["current_status"] = "canceled"
                                        _sdp["message"] = _cancel_msg
                                        _sd["progress"] = _sdp
                                    import tempfile as _stf
                                    import os as _so
                                    _tmpdir = _sP(_stf.gettempdir())
                                    with _stf.NamedTemporaryFile(
                                        mode="w", encoding="utf-8",
                                        dir=str(_tmpdir), delete=False,
                                        suffix=".json", prefix=f"pid_{project_id}_",
                                    ) as _ftmp:
                                        _sj.dump(_sd, _ftmp, ensure_ascii=False, indent=2)
                                        _tmp = _ftmp.name
                                    _so.replace(_tmp, str(_sfp))
                                except Exception:
                                    pass
                        except Exception:
                            pass
                        return {
                            "status": "cancel",
                            "progress": task.get("progress"),
                            "result": task.get("result"),
                            "error": task.get("error"),
                            "_stale_sec": int(_delta_s),
                        }
            except Exception:
                # Fail-Safe：任何异常都不得污染正常返回；原行为不变
                pass
        #endregion
        return {
            "status": task.get("status", "idle"),
            "progress": task.get("progress", {}),
            "result": task.get("result"),
            "error": task.get("error"),
        }
    #region debug-point medag-service-stuck-stall: fallback JSON lifecycle snapshot survives worker restart
    try:
        import json as _dbg_json
        from pathlib import Path as _dbg_Path
        from backend.config import settings as _dbg_s
        _fp = _dbg_Path(_dbg_s.DATA_DIR) / "auto_complete_lifecycle" / f"pid_{project_id}.json"
        if _fp.exists() and _fp.is_file():
            try:
                _snap = _dbg_json.loads(_fp.read_text(encoding="utf-8"))
                # Running state means the worker died mid-run (SIGTERM / OOM / restart).
                # Upgrade to status=cancel so the frontend shows a clear error instead of stuck 0.0% spinner.
                # In-progress running snapshots get status='running' → but if in-memory task is gone, it's dead.
                _raw_status = str(_snap.get("status") or "").strip().lower()
                if _raw_status in ("running", "started", "awaiting_data", "idle"):
                    _final_status = "cancel"
                    _msg = "后台执行任务已中断（工作进程重启或崩溃），请重新启动自动完成。"
                    # patch progress message for user clarity
                    _prog = _snap.get("progress") or {}
                    if isinstance(_prog, dict):
                        _prog = dict(_prog)
                        _prog["status"] = "canceled"
                        _prog["message"] = _msg
                        _prog["current_status"] = "canceled"
                        _snap["progress"] = _prog
                    _snap["status"] = _final_status
                    if not _snap.get("error"):
                        _snap["error"] = _msg
                return {
                    "status": _snap.get("status", "cancel"),
                    "progress": _snap.get("progress"),
                    "result": _snap.get("result"),
                    "error": _snap.get("error"),
                    "_lifecycle_file": str(_fp),   # dev-only metadata, frontend will ignore
                }
            except Exception:
                pass
    except Exception:
        pass
    #endregion
    return {"status": "idle", "message": "暂无自动完成任务", "progress": None, "result": None}


@app.get("/api/v1/loop-check/stages")
async def get_auto_complete_stages(study_type: str = ""):
    """
    获取自动完成的阶段列表。

    第 5 步按研究类型分流：RCT 为数据管理计划，RWE 为数据治理计划。
    可通过 study_type 查询参数指定研究类型；不传时按 RCT 返回。
    """
    from backend.modules.project_management.auto_complete import resolve_stages
    return {
        "study_type": study_type or "RCT",
        "stages": [
            {"stage": s["stage"], "module": s["module"], "required": s["required"]}
            for s in resolve_stages(study_type)
        ]
    }


# ============================================================
# 交付物文件管理
# ============================================================

@app.get("/api/v1/deliverables/{project_id}")
async def list_deliverables(project_id: str, user=Depends(get_optional_user)):
    """列出指定项目的所有交付物文件"""
    from backend.core.deliverable_storage import list_deliverables as _list, get_project_output_dir

    try:
        int(project_id)
    except (ValueError, TypeError):
        return {"error": "项目 ID 格式无效", "files": []}

    # 交付物是项目正文，越权读取等于泄露全文，必须走归属守卫（越权 404）
    proj = _require_project_info(project_id, user)

    proj_name = proj.get("name", "")
    files = _list(proj_name, project_id)
    return {
        "project_id": project_id,
        "project_name": proj_name,
        "output_dir": get_project_output_dir(proj_name, project_id),
        "files": files,
        "count": len(files),
    }


@app.get("/api/v1/deliverables/{project_id}/download/{filename}")
async def download_deliverable(project_id: str, filename: str, user=Depends(get_optional_user)):
    """下载指定的交付物文件"""
    from backend.core.deliverable_storage import list_deliverables as _list, _sanitize_filename
    from fastapi.responses import FileResponse
    from pathlib import Path
    from backend.config import settings

    try:
        int(project_id)
    except (ValueError, TypeError):
        return {"error": "项目 ID 格式无效"}

    # 归属守卫：越权与不存在一律 404，避免按 ID 遍历下载他人交付物
    proj = _require_project_info(project_id, user)

    proj_name = proj.get("name", "")
    safe_proj = _sanitize_filename(proj_name) if proj_name else "未命名项目"
    safe_proj = f"{safe_proj}_P{project_id}"

    filepath = settings.OUTPUT_DIR / safe_proj / filename
    if not filepath.exists() or not filepath.is_file():
        # 必须抛 404 而不是 return {"error": ...}：后者被 FastAPI 序列化为
        # 200 + JSON 体，前端 <img src> 与 fetch 都会当成成功，从而把
        # 「图表文件缺失」伪装成「图片损坏」，实测阴性对照因此拿到 200。
        raise HTTPException(status_code=404, detail=f"文件「{filename}」不存在")

    # 按扩展名返回正确的 MIME 类型
    _MEDIA_TYPES = {
        ".md": "text/markdown",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".pdf": "application/pdf",
        ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".csv": "text/csv",
        ".json": "application/json",
        # 统计图表 PNG 需被前端 <img> 直接引用
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".svg": "image/svg+xml",
    }
    suffix = filepath.suffix.lower()
    media_type = _MEDIA_TYPES.get(suffix, "application/octet-stream")

    # 图片以内联方式返回（不带 attachment），供页面直接显示
    if suffix in (".png", ".jpg", ".jpeg", ".svg"):
        return FileResponse(path=str(filepath), media_type=media_type)

    return FileResponse(
        path=str(filepath),
        filename=filename,
        media_type=media_type,
    )


class LLMSupplementRegenerateRequest(BaseModel):
    """基于 LLM补充条目重生成交付物"""
    # 待处理的已落盘交付物文件名（仅支持 .md）
    filename: str
    # 是否同时生成 Word 版本
    also_docx: bool = True
    # 是否把提取出的独立内容集合落盘为 JSON
    persist_collection: bool = True


@app.post("/api/v1/deliverables/{project_id}/llm-supplement/regenerate")
async def regenerate_from_llm_supplement(
    project_id: str,
    req: LLMSupplementRegenerateRequest,
    user=Depends(get_optional_user),
):
    """
    提取交付物中全部「LLM补充」条目建立独立内容集合，并按交付物规范增量修订、
    重新生成一份新的完整交付物。

    过程中完成：提取准确性校验、内容完整性核验，以及对重新生成交付物的质量检测
    （LoopChecker 复检，并对比复检前后 LLM补充条目的消除情况）。
    """
    from backend.core.llm_supplement_pipeline import run_llm_supplement_pipeline
    from backend.core.llm_service import LLMService

    try:
        int(project_id)
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="项目 ID 格式无效")

    # 交付物是项目正文，越权读取等于泄露全文，必须走归属守卫（越权 404）
    proj = _require_project_info(project_id, user)

    # 构建项目上下文（与 auto_complete / ResearchAgent 的键一致），
    # 供修订提示词与 LoopChecker 的逻辑维度检查使用。
    _ctx_parts = []
    if proj.get("name"):
        _ctx_parts.append(f"项目名称: {proj['name']}")
    if proj.get("description"):
        _ctx_parts.append(f"项目描述: {proj['description']}")
    if proj.get("specialty"):
        _ctx_parts.append(f"所属专科: {proj['specialty']}")
    if proj.get("study_type"):
        _ctx_parts.append(f"研究类型: {proj['study_type']}")
    project_context = "\n".join(_ctx_parts)

    # 注入当前请求用户的私有活跃模型（无个人模型时为内置维塔，恒可用）
    _llm = None
    try:
        _llm = LLMService()
    except Exception as exc:
        # 本模块无 logger（见 loop-check 端点同样的处置），故用 print。
        print(
            f"[llm-supplement] 构造 LLMService 失败，将无法执行增量修订: "
            f"{type(exc).__name__}: {exc}"
        )
        _llm = None

    result = await run_llm_supplement_pipeline(
        project_name=proj.get("name", ""),
        project_id=project_id,
        filename=req.filename,
        project_context=project_context,
        llm_service=_llm,
        also_docx=req.also_docx,
        persist_collection=req.persist_collection,
    )
    if not result.get("success"):
        raise HTTPException(status_code=400, detail=result.get("error") or "流水线执行失败")
    return result


class ComplianceFixRequest(BaseModel):
    """对已落盘交付物执行幻觉/合规风险内容修正"""
    # 待处理的已落盘交付物文件名（仅支持 .md）
    filename: str
    # 是否同时重新生成 Word 版本
    also_docx: bool = True
    # 是否把「幻觉/合规检测报告」落盘为 JSON
    persist_report: bool = True
    # 是否执行 LLM 定点修订（关闭后仅做确定性规则替换，不调用 LLM）
    run_llm_revision: bool = True


@app.post("/api/v1/deliverables/{project_id}/compliance-fix")
async def compliance_fix_deliverable(
    project_id: str,
    req: ComplianceFixRequest,
    user=Depends(get_optional_user),
):
    """
    对交付物执行标准化的幻觉/合规风险内容修正流水线：

    1. 风险定位与整理：从质检附录（幻觉检测 / LLM补充）并结合正文复扫，定位全部高风险
       违规内容——①绝对化断言类表述；②由 LLM 自动生成补充的非原始真实内容，逐条以 ⚠
       标注，产出「幻觉/合规检测报告」；
    2. 合规化改写与补全：绝对化断言走确定性规则替换，LLM补充条目走 LLM 定点修订，
       修正后的内容同步回填到原文件对应位置；
    3. 复检闭环：重新执行幻觉检测校验，确认违规内容清除、且原有核心业务逻辑与信息完整性
       未被破坏；
    4. **覆盖原文件**落盘（保留原文件名），并同步重新生成 Word 版本。
    """
    from backend.core.hallucination_compliance_pipeline import run_compliance_fix_pipeline
    from backend.core.llm_service import LLMService

    try:
        int(project_id)
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="项目 ID 格式无效")

    # 交付物是项目正文，越权读取等于泄露全文，必须走归属守卫（越权 404）
    proj = _require_project_info(project_id, user)

    # 构建项目上下文（与 auto_complete / ResearchAgent 的键一致），
    # 供修订提示词与 LoopChecker 的逻辑维度检查使用。
    _ctx_parts = []
    if proj.get("name"):
        _ctx_parts.append(f"项目名称: {proj['name']}")
    if proj.get("description"):
        _ctx_parts.append(f"项目描述: {proj['description']}")
    if proj.get("specialty"):
        _ctx_parts.append(f"所属专科: {proj['specialty']}")
    if proj.get("study_type"):
        _ctx_parts.append(f"研究类型: {proj['study_type']}")
    project_context = "\n".join(_ctx_parts)

    # 注入当前请求用户的私有活跃模型（无个人模型时为内置维塔，恒可用）
    _llm = None
    try:
        _llm = LLMService()
    except Exception as exc:
        # 本模块无 logger（与 llm-supplement 端点同样的处置），故用 print。
        print(
            f"[compliance-fix] 构造 LLMService 失败，将仅执行确定性规则替换: "
            f"{type(exc).__name__}: {exc}"
        )
        _llm = None

    result = await run_compliance_fix_pipeline(
        project_name=proj.get("name", ""),
        project_id=project_id,
        filename=req.filename,
        project_context=project_context,
        llm_service=_llm,
        also_docx=req.also_docx,
        persist_report=req.persist_report,
        run_llm_revision=req.run_llm_revision,
    )
    if not result.get("success"):
        raise HTTPException(status_code=400, detail=result.get("error") or "流水线执行失败")
    return result


class LLMSupplementIntegrateRequest(BaseModel):
    """对已落盘交付物执行「LLM补充内容分类整合」"""
    # 待处理的已落盘交付物文件名（仅支持 .md）
    filename: str
    # 是否同时重新生成 Word 版本
    also_docx: bool = True
    # 是否把「LLM补充整合报告」落盘为 JSON
    persist_report: bool = True


@app.post("/api/v1/deliverables/{project_id}/llm-supplement/integrate")
async def integrate_llm_supplement_deliverable(
    project_id: str,
    req: LLMSupplementIntegrateRequest,
    user=Depends(get_optional_user),
):
    """
    在 LOOP 工作流质检结论之上，对交付物执行「LLM补充内容分类整合」：

    1. 分类整理：从质检附录「LLM补充」维度提取条目，逐条判定目标章节（依据交付物
       文档结构规范）与关联技能（依据技能 trigger 关键词匹配 + 模块默认技能兜底）；
    2. 技能化补充：按「目标章节 + 关联技能」归类，调用对应 Skill 提示词约束 LLM
       生成规范化补充正文；
    3. 精准插入：按文档结构规范将补充内容追加到对应目标一级章节末尾；
    4. 同步校验：内容格式统一校验 + 章节上下文衔接性检查；
    5. 全量二次核验：LoopChecker 复检并逐条确认所有 LLM补充内容已集成至目标章节；
    6. **覆盖原文件**落盘（保留原文件名），并同步重新生成 Word 版本。
    """
    from backend.core.llm_supplement_integration_pipeline import (
        run_llm_supplement_integration_pipeline,
    )
    from backend.core.llm_service import LLMService

    try:
        int(project_id)
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="项目 ID 格式无效")

    # 交付物是项目正文，越权读取等于泄露全文，必须走归属守卫（越权 404）
    proj = _require_project_info(project_id, user)

    # 构建项目上下文（与 auto_complete / ResearchAgent 的键一致），
    # 供补充生成提示词、章节归位与 LoopChecker 的逻辑维度检查使用。
    _ctx_parts = []
    if proj.get("name"):
        _ctx_parts.append(f"项目名称: {proj['name']}")
    if proj.get("description"):
        _ctx_parts.append(f"项目描述: {proj['description']}")
    if proj.get("specialty"):
        _ctx_parts.append(f"所属专科: {proj['specialty']}")
    if proj.get("study_type"):
        _ctx_parts.append(f"研究类型: {proj['study_type']}")
    project_context = "\n".join(_ctx_parts)

    # 注入当前请求用户的私有活跃模型（无个人模型时为内置维塔，恒可用）
    _llm = None
    try:
        _llm = LLMService()
    except Exception as exc:
        # 本模块无 logger（与 llm-supplement / compliance-fix 端点同样的处置），故用 print。
        print(
            f"[llm-supplement-integrate] 构造 LLMService 失败，将无法生成补充内容: "
            f"{type(exc).__name__}: {exc}"
        )
        _llm = None

    result = await run_llm_supplement_integration_pipeline(
        project_name=proj.get("name", ""),
        project_id=project_id,
        filename=req.filename,
        project_context=project_context,
        llm_service=_llm,
        also_docx=req.also_docx,
        persist_report=req.persist_report,
    )
    if not result.get("success"):
        raise HTTPException(status_code=400, detail=result.get("error") or "流水线执行失败")
    return result


# ============================================================
# 聊天内容任务编排
#
# 与既有「项目自动完成」(/projects/{id}/auto-complete) 的区别：
#   后者是项目级、固定阶段、不可编辑的线性流水线；
#   本节是从**聊天会话内容**解析出的、用户可增删改与配置依赖的任务流。
# 两者共用底层生成能力：任务节点通过 module 字段复用同一批模块处理器。
# ============================================================


def _build_project_context(project_id: Optional[Any], user) -> str:
    """按项目 ID 组装上下文文本（用于提取提示词）；无权限/无项目返回空串。"""
    if not project_id:
        return ""
    try:
        info = _load_project_info(project_id, user_id=scope_user_id(user))
    except Exception:
        info = None
    if not info:
        return ""
    parts = []
    if info.get("name"):
        parts.append(f"项目名称: {info['name']}")
    if info.get("description"):
        parts.append(f"项目描述: {info['description']}")
    if info.get("specialty"):
        parts.append(f"所属专科: {info['specialty']}")
    if info.get("study_type"):
        parts.append(f"研究类型: {info['study_type']}")
    return "\n".join(parts)


def _llm_or_none() -> Any:
    """构造 LLMService；失败返回 None（提取自动回退规则通道）。"""
    try:
        from backend.core.llm_service import LLMService

        return LLMService()
    except Exception as exc:  # noqa: BLE001
        print(f"[task-orchestration] 构造 LLMService 失败，将回退规则提取: {type(exc).__name__}: {exc}")
        return None


class ExtractTasksRequest(BaseModel):
    message_ids: Optional[List[int]] = None   # 指定消息范围；为空则取最近 limit 条
    limit: Optional[int] = 40                 # 自动通道默认扫描最近 N 条消息
    use_llm: bool = True                      # 关闭则仅走确定性规则通道
    project_id: Optional[str] = None          # 可选：补充项目背景，提升提取准确率
    include_assistant: bool = True            # 是否把助手消息纳入扫描


class CreateTaskFlowRequest(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = ""
    project_id: Optional[str] = None
    tasks: Optional[List[Dict[str, Any]]] = None   # 传入则直接落流；为空则先解析会话
    limit: Optional[int] = 40
    use_llm: bool = True


class TaskNodeRequest(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    assignee: Optional[str] = None
    due_text: Optional[str] = None
    due_at: Optional[str] = None
    priority: Optional[str] = None
    status: Optional[str] = None
    module: Optional[str] = None
    order_index: Optional[int] = None
    depends_on: Optional[List[int]] = None
    meta: Optional[Dict[str, Any]] = None


class UpdateTaskFlowRequest(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    status: Optional[str] = None
    meta: Optional[Dict[str, Any]] = None


class ReorderTasksRequest(BaseModel):
    ordered_ids: List[int]


async def _collect_conversation_messages(
    db: Session, conv_id: int, *, message_ids: Optional[List[int]],
    limit: int, include_assistant: bool,
) -> List[Dict[str, Any]]:
    """取会话消息用于提取：指定 message_ids 则按 id 取，否则取最近 limit 条。"""
    q = db.query(ConversationMessage).filter(ConversationMessage.conversation_id == conv_id)
    if message_ids:
        q = q.filter(ConversationMessage.id.in_([int(m) for m in message_ids]))
    if not include_assistant:
        q = q.filter(ConversationMessage.role == "user")
    msgs = q.order_by(ConversationMessage.id.desc()).limit(max(1, min(int(limit or 40), 200))).all()
    msgs.reverse()  # 还原为时间正序
    return [{"id": m.id, "role": m.role, "content": m.content, "module": m.module} for m in msgs]


@app.post("/api/v1/conversations/{conv_id}/extract-tasks")
async def extract_tasks_from_conversation(
    conv_id: int,
    req: ExtractTasksRequest,
    db: Session = Depends(get_db),
    user=Depends(get_optional_user),
):
    """从会话聊天内容中提取任务要素（标题/执行人/截止时间/优先级/模块/来源消息）。

    自动通道：打开任务面板时按最近 N 条消息整体扫描；
    手动通道：指定 message_ids 只解析某几条消息（「转为任务」按钮）。
    本接口只返回候选，不落库；落库走 POST /conversations/{id}/task-flows。
    """
    from backend.modules.task_orchestration.chat_task_extractor import extract_tasks

    _require_conversation(db, conv_id, user)
    msgs = await _collect_conversation_messages(
        db, conv_id,
        message_ids=req.message_ids,
        limit=req.limit or 40,
        include_assistant=req.include_assistant,
    )
    project_context = _build_project_context(req.project_id, user)
    result = await extract_tasks(
        msgs,
        llm_service=_llm_or_none() if req.use_llm else None,
        project_context=project_context,
        use_llm=req.use_llm,
    )
    return {"success": True, "conversation_id": conv_id, **result}


@app.post("/api/v1/conversations/{conv_id}/task-flows")
async def create_task_flow_from_conversation(
    conv_id: int,
    req: CreateTaskFlowRequest,
    db: Session = Depends(get_db),
    user=Depends(get_optional_user),
):
    """把会话内容转成任务流：未提供 tasks 时先解析会话，再落库为可执行任务流。"""
    from backend.modules.task_orchestration.chat_task_extractor import extract_tasks
    from backend.modules.task_orchestration.service import (
        TaskOrchestrationError,
        get_task_orchestration_service,
    )

    conv = _require_conversation(db, conv_id, user)
    project_context = _build_project_context(req.project_id, user)
    method = "provided"
    tasks = req.tasks

    if not tasks:
        msgs = await _collect_conversation_messages(
            db, conv_id, message_ids=None, limit=req.limit or 40, include_assistant=True,
        )
        extracted = await extract_tasks(
            msgs,
            llm_service=_llm_or_none() if req.use_llm else None,
            project_context=project_context,
            use_llm=req.use_llm,
        )
        tasks = extracted.get("tasks") or []
        method = extracted.get("method", "rule")
        if not tasks:
            raise HTTPException(status_code=400, detail="未从该会话中识别出可执行任务")

    svc = get_task_orchestration_service()
    try:
        flow = svc.create_flow_from_extraction(
            db,
            user_id=owner_user_id(user),
            conversation_id=conv.id,
            extracted=tasks,
            title=req.title or f"{conv.title or '会话'} · 任务流",
            description=req.description or "",
            project_id=int(req.project_id) if req.project_id else None,
            method=method,
        )
    except TaskOrchestrationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"success": True, "flow": flow}


@app.get("/api/v1/task-flows")
async def list_task_flows(
    project_id: Optional[int] = None,
    conversation_id: Optional[int] = None,
    status: Optional[str] = None,
    db: Session = Depends(get_db),
    user=Depends(get_optional_user),
):
    """任务流列表（默认只返回本人可见的任务流）。"""
    from backend.modules.task_orchestration.service import get_task_orchestration_service

    flows = get_task_orchestration_service().list_flows(
        db, user_id=scope_user_id(user), project_id=project_id,
        conversation_id=conversation_id, status=status,
    )
    return {"success": True, "flows": flows, "total": len(flows)}


@app.post("/api/v1/task-flows")
async def create_task_flow(
    req: CreateTaskFlowRequest,
    db: Session = Depends(get_db),
    user=Depends(get_optional_user),
):
    """手工创建任务流（可同时提交初始节点，节点内可用 depends_on_index 声明依赖）。"""
    from backend.modules.task_orchestration.service import (
        TaskOrchestrationError,
        get_task_orchestration_service,
    )

    svc = get_task_orchestration_service()
    try:
        flow = svc.create_flow(
            db,
            user_id=owner_user_id(user),
            title=req.title or "未命名任务流",
            description=req.description or "",
            project_id=int(req.project_id) if req.project_id else None,
            tasks=req.tasks or [],
            meta={"source": "manual"},
        )
    except TaskOrchestrationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"success": True, "flow": flow}


@app.get("/api/v1/task-flows/{flow_id}")
async def get_task_flow(
    flow_id: int,
    db: Session = Depends(get_db),
    user=Depends(get_optional_user),
):
    """任务流详情：含节点、依赖、就绪态与拓扑执行顺序。"""
    from backend.modules.task_orchestration.service import get_task_orchestration_service

    flow = get_task_orchestration_service().get_flow(db, flow_id, user_id=scope_user_id(user))
    if not flow:
        raise HTTPException(status_code=404, detail="任务流不存在")
    return {"success": True, "flow": flow}


@app.put("/api/v1/task-flows/{flow_id}")
async def update_task_flow(
    flow_id: int,
    req: UpdateTaskFlowRequest,
    db: Session = Depends(get_db),
    user=Depends(get_optional_user),
):
    """更新任务流基本信息或状态。"""
    from backend.modules.task_orchestration.service import get_task_orchestration_service

    flow = get_task_orchestration_service().update_flow(
        db, flow_id, req.model_dump(exclude_unset=True), user_id=scope_user_id(user),
    )
    if not flow:
        raise HTTPException(status_code=404, detail="任务流不存在")
    return {"success": True, "flow": flow}


@app.delete("/api/v1/task-flows/{flow_id}")
async def delete_task_flow(
    flow_id: int,
    db: Session = Depends(get_db),
    user=Depends(get_optional_user),
):
    """删除任务流（连同其全部节点）。"""
    from backend.modules.task_orchestration.service import get_task_orchestration_service

    ok = get_task_orchestration_service().delete_flow(db, flow_id, user_id=scope_user_id(user))
    if not ok:
        raise HTTPException(status_code=404, detail="任务流不存在")
    return {"success": True}


@app.post("/api/v1/task-flows/{flow_id}/tasks")
async def add_task_node(
    flow_id: int,
    req: TaskNodeRequest,
    db: Session = Depends(get_db),
    user=Depends(get_optional_user),
):
    """新增任务节点（支持 depends_on 指定前置节点）。"""
    from backend.modules.task_orchestration.service import (
        TaskOrchestrationError,
        get_task_orchestration_service,
    )

    try:
        flow = get_task_orchestration_service().add_task(
            db, flow_id, req.model_dump(exclude_unset=True), user_id=scope_user_id(user),
        )
    except TaskOrchestrationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"success": True, "flow": flow}


@app.put("/api/v1/task-flows/{flow_id}/tasks/{task_id}")
async def update_task_node(
    flow_id: int,
    task_id: int,
    req: TaskNodeRequest,
    db: Session = Depends(get_db),
    user=Depends(get_optional_user),
):
    """调整任务节点：标题/执行人/截止时间/优先级/状态/模块/依赖等。"""
    from backend.modules.task_orchestration.service import (
        TaskOrchestrationError,
        get_task_orchestration_service,
    )

    try:
        flow = get_task_orchestration_service().update_task(
            db, flow_id, task_id, req.model_dump(exclude_unset=True), user_id=scope_user_id(user),
        )
    except TaskOrchestrationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"success": True, "flow": flow}


@app.delete("/api/v1/task-flows/{flow_id}/tasks/{task_id}")
async def delete_task_node(
    flow_id: int,
    task_id: int,
    db: Session = Depends(get_db),
    user=Depends(get_optional_user),
):
    """删除任务节点，并摘除其它节点对它的依赖。"""
    from backend.modules.task_orchestration.service import (
        TaskOrchestrationError,
        get_task_orchestration_service,
    )

    try:
        flow = get_task_orchestration_service().delete_task(
            db, flow_id, task_id, user_id=scope_user_id(user),
        )
    except TaskOrchestrationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"success": True, "flow": flow}


@app.post("/api/v1/task-flows/{flow_id}/reorder")
async def reorder_task_nodes(
    flow_id: int,
    req: ReorderTasksRequest,
    db: Session = Depends(get_db),
    user=Depends(get_optional_user),
):
    """按给定顺序重排节点。"""
    from backend.modules.task_orchestration.service import (
        TaskOrchestrationError,
        get_task_orchestration_service,
    )

    try:
        flow = get_task_orchestration_service().reorder_tasks(
            db, flow_id, req.ordered_ids, user_id=scope_user_id(user),
        )
    except TaskOrchestrationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"success": True, "flow": flow}


@app.get("/api/v1/tasks/{task_id}/context")
async def get_task_source_context(
    task_id: int,
    window: int = 6,
    db: Session = Depends(get_db),
    user=Depends(get_optional_user),
):
    """任务节点来源回溯：返回其原始聊天上下文，供任务管理界面查看。"""
    from backend.modules.task_orchestration.service import get_task_orchestration_service

    ctx = get_task_orchestration_service().get_task_context(
        db, task_id, user_id=scope_user_id(user), window=max(0, min(int(window or 6), 30)),
    )
    if not ctx:
        raise HTTPException(status_code=404, detail="任务节点不存在")
    return {"success": True, "context": ctx}


@app.post("/api/v1/tasks/{task_id}/execute")
async def execute_task_node(
    task_id: int,
    db: Session = Depends(get_db),
    user=Depends(get_optional_user),
):
    """执行任务节点：节点需关联模块且前置任务全部完成。"""
    from backend.database.models import TaskItem
    from backend.modules.task_orchestration.service import get_task_orchestration_service

    svc = get_task_orchestration_service()
    task = db.query(TaskItem).filter(TaskItem.id == task_id).first()
    if not task or (scope_user_id(user) is not None and task.user_id != scope_user_id(user)):
        raise HTTPException(status_code=404, detail="任务节点不存在")
    project_context = _build_project_context(task.flow.project_id if task.flow else None, user)
    result = await svc.execute_task(
        db, task_id, user_id=owner_user_id(user), project_context=project_context,
    )
    if not result.get("success"):
        raise HTTPException(status_code=400, detail=result.get("error") or "任务执行失败")
    return {"success": True, **result}


# ============================================================
# 文档导出：Markdown → DOCX
# ============================================================

@app.post("/api/v1/export/docx")
async def export_docx(req: DocxExportRequest, user=Depends(get_optional_user)):
    """
    把前端已渲染的 Markdown 正文转成 DOCX 并直接下载。

    与 /download/{filename} 的区别：后者取的是流水线落盘的交付物，
    本接口面向「界面上刚生成、尚未入库」的内容（如 SAP / CSR 结果面板）。
    """
    import tempfile
    import shutil
    from fastapi.responses import FileResponse
    from starlette.background import BackgroundTask
    from backend.core.docx_writer import markdown_to_docx, is_docx_available
    from backend.core.deliverable_storage import (
        _sanitize_filename, get_project_output_dir,
    )

    md = (req.markdown or "").strip()
    if not md:
        raise HTTPException(status_code=400, detail="Markdown 内容为空，无法生成 DOCX")

    if not is_docx_available():
        raise HTTPException(
            status_code=503,
            detail="服务端未安装 python-docx，无法生成 DOCX（pip install python-docx）",
        )

    safe_name = _sanitize_filename(req.filename or "文档") or "文档"
    tmp_dir = tempfile.mkdtemp(prefix="docx_export_")
    out_path = str(Path(tmp_dir) / f"{safe_name}.docx")

    # 图片基准目录：正文里的图表以「交付物下载 URL」形式书写，
    # DOCX 渲染器不发 HTTP 请求，只能按文件名去本地目录找同名 PNG。
    # 故传入该项目的交付物输出目录（统计图表与交付物同目录落盘）。
    base_dir = None
    if req.project_id:
        # 归属校验放在 try 之外：越权必须 404，不能被下面的兜底 except 吞掉
        # 而降级成「照样导出、只是图片丢失」。
        _info = _require_project_info(req.project_id, user)
        try:
            _pname = (_info or {}).get("name") or f"project_{req.project_id}"
            base_dir = get_project_output_dir(_pname, req.project_id)
        except Exception as exc:  # 目录求解失败不应挡住导出，只是图片会降级
            # 本模块无 logger（见 :522 同样的处置），故用 print。
            print(
                f"[export_docx] 未能解析项目目录（图片将降级为文字行）: "
                f"{type(exc).__name__}: {exc}"
            )

    result = markdown_to_docx(
        md,
        out_path,
        doc_title=req.doc_title or safe_name,
        module=req.module or "",
        stage_name=req.doc_title or safe_name,
        base_dir=base_dir,
    )
    if not result or not Path(result).exists():
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise HTTPException(status_code=500, detail="DOCX 生成失败，请查看服务端日志")

    return FileResponse(
        path=result,
        filename=f"{safe_name}.docx",
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        background=BackgroundTask(shutil.rmtree, tmp_dir, ignore_errors=True),
    )


# ============================================================
# 桌面客户端安装包分发
#
# 产物目录由 settings.DOWNLOADS_DIR 决定（默认 <仓库根>/downloads，
# 可用 MEDAG_DOWNLOADS_DIR 覆盖）。目录内的 manifest.json 声明要展示
# 哪些平台包、各对应哪个文件名；文件是否就绪由接口实时判断，
# 因此「先上线下载入口、后补安装包」不会在页面上留下死链。
#
# 为什么这两个接口不需要登录：客户端下载是页面上的 <a href> 直链，
# 浏览器不会附带 Authorization 头（令牌存在 localStorage，只有 fetch
# 才带得上），强制鉴权会让点击下载必定 401。入口本身仍只对登录用户展示。
# ============================================================

downloads_dir = settings.DOWNLOADS_DIR


def _read_release_manifest() -> Dict[str, Any]:
    """
    读取安装包清单。

    清单缺失或损坏时返回空字典，由前端展示「暂无可下载版本」，
    而不是让接口 500——入口是否可用不该取决于一个可选文件。
    """
    manifest_file = downloads_dir / "manifest.json"
    if not manifest_file.is_file():
        return {}
    try:
        with manifest_file.open(encoding="utf-8") as fp:
            data = json.load(fp)
    except Exception as exc:
        print(f"[desktop_releases] 安装包清单解析失败: {type(exc).__name__}: {exc}")
        return {}
    return data if isinstance(data, dict) else {}


@app.get("/api/v1/desktop/releases")
async def desktop_releases():
    """桌面客户端可下载版本清单（含各文件是否已就绪）。"""
    data = _read_release_manifest()
    items: List[Dict[str, Any]] = []
    for raw in (data.get("items") or []):
        if not isinstance(raw, dict):
            continue
        item_id = str(raw.get("id") or "").strip()
        filename = str(raw.get("file") or "").strip()
        if not item_id or not filename:
            continue
        # 只接受纯文件名：清单虽属本地文件，仍要挡住 ../ 之类的路径穿越
        if Path(filename).name != filename:
            print(f"[desktop_releases] 忽略非法文件名: {filename!r}")
            continue
        file_path = downloads_dir / filename
        ready = file_path.is_file()
        items.append({
            "id": item_id,
            "os": raw.get("os") or "",
            "os_label": raw.get("os_label") or "",
            "label": raw.get("label") or filename,
            "arch": raw.get("arch") or "",
            "hint": raw.get("hint") or "",
            "recommended": bool(raw.get("recommended")),
            "file": filename,
            "available": ready,
            "size": file_path.stat().st_size if ready else 0,
            "sha256": raw.get("sha256") or "",
        })
    return {
        "version": data.get("version") or "",
        "release_date": data.get("release_date") or "",
        "items": items,
    }


@app.get("/api/v1/desktop/download/{item_id}")
async def desktop_download(item_id: str):
    """
    下载指定平台的安装包。

    文件未就绪时返回 404 + 明确文案，而不是让浏览器收到一个 0 字节文件——
    后者会被当成「下载成功」，用户拿到坏包才发现。
    """
    data = _read_release_manifest()
    target = None
    for raw in (data.get("items") or []):
        if isinstance(raw, dict) and str(raw.get("id") or "") == item_id:
            target = raw
            break
    if target is None:
        raise HTTPException(status_code=404, detail=f"未找到该下载项: {item_id}")

    filename = str(target.get("file") or "").strip()
    if not filename or Path(filename).name != filename:
        raise HTTPException(status_code=404, detail="下载项配置有误，请联系管理员")

    file_path = downloads_dir / filename
    if not file_path.is_file():
        raise HTTPException(
            status_code=404,
            detail=f"该版本安装包尚未发布（{filename}），请稍后再试",
        )

    return FileResponse(
        path=str(file_path),
        filename=filename,
        media_type="application/octet-stream",
    )


# ============================================================
# 用户反馈（问题上报）
#
# 入口在页面右上角，仅登录后可见（显隐由前端 refreshUserUI 控制）。
# 全局登录门禁已保证本接口必然携带有效令牌，故这里不再重复鉴权，
# 只需取当前用户作为反馈归属，便于后续按人/按机构排查。
# ============================================================

FEEDBACK_CATEGORIES = ("bug", "suggestion", "content", "other")
FEEDBACK_MAX_CONTENT = 4000


class FeedbackSubmitRequest(BaseModel):
    category: Optional[str] = "bug"
    title: Optional[str] = None
    content: str
    contact: Optional[str] = None


@app.post("/api/v1/feedback")
async def submit_feedback(
    req: FeedbackSubmitRequest,
    request: Request,
    db: Session = Depends(get_db),
    user=Depends(get_optional_user),
):
    """提交问题反馈 / 建议。"""
    content = (req.content or "").strip()
    if not content:
        raise HTTPException(status_code=400, detail="问题描述不能为空")
    if len(content) > FEEDBACK_MAX_CONTENT:
        raise HTTPException(
            status_code=400,
            detail=f"问题描述过长，最多 {FEEDBACK_MAX_CONTENT} 字",
        )

    # 类型收敛到白名单，前端被绕过或版本不一致时不写脏数据
    category = (req.category or "bug").strip()
    if category not in FEEDBACK_CATEGORIES:
        category = "other"

    from backend.database.models import Feedback

    feedback = Feedback(
        user_id=getattr(user, "id", None),
        category=category,
        title=(req.title or "").strip()[:200] or None,
        content=content,
        contact=(req.contact or "").strip()[:128] or None,
        client_info=(request.headers.get("user-agent") or "")[:500] or None,
    )
    db.add(feedback)
    db.commit()
    db.refresh(feedback)

    return {
        "success": True,
        "id": feedback.id,
        "message": "反馈已提交，感谢你的反馈",
    }


# ============================================================
# 前端静态资源
# ============================================================

frontend_dir = settings.FRONTEND_DIR
if frontend_dir.exists():
    # 各静态子目录独立挂载：某个目录缺失（如打包时未携带 assets）
    # 不应抛 RuntimeError 拖垮整个后端启动。
    for _mount_path, _dir_name in (("/css", "css"), ("/js", "js"), ("/assets", "assets")):
        _static_dir = frontend_dir / _dir_name
        if _static_dir.is_dir():
            app.mount(_mount_path, StaticFiles(directory=str(_static_dir)), name=_dir_name.lstrip("/"))

    @app.get("/", response_class=HTMLResponse)
    async def index():
        return FileResponse(str(frontend_dir / "index.html"))

    @app.get("/{full_path:path}", response_class=HTMLResponse)
    async def catch_all(full_path: str):
        # API 路径不参与 SPA fallback：
        # 否则拼错或未注册的接口会返回 200 + index.html，
        # 调用方按 JSON 解析时只会得到一个费解的解析错误，
        # 真正的「接口不存在」被完全掩盖。此处显式返回 404 JSON。
        if full_path.startswith("api/"):
            return JSONResponse(
                status_code=404,
                content={
                    "detail": f"API 路径不存在: /{full_path}",
                    "hint": "请核对接口路径，可访问 /docs 查看全部已注册接口",
                },
            )
        # SPA fallback
        file_path = frontend_dir / full_path
        if file_path.is_file():
            return FileResponse(str(file_path))
        return FileResponse(str(frontend_dir / "index.html"))
else:
    @app.get("/", response_class=HTMLResponse)
    async def index():
        return "<h1>前端资源未找到，请检查 frontend/ 目录</h1>"
