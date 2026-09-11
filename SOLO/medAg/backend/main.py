"""
科研全流程 AI-Agent - FastAPI 后端主应用
提供 11 个功能模块的 API 接口 + 前端静态资源服务
"""
import os
import json
import asyncio
from pathlib import Path
from typing import Optional, List, Dict, Any

from fastapi import FastAPI, HTTPException, UploadFile, File, WebSocket, WebSocketDisconnect, Request, Depends
from fastapi.responses import HTMLResponse, FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict

from backend.config import settings

# ============================================================
# Pydantic 请求/响应模型
# ============================================================

class HealthResponse(BaseModel):
    status: str
    version: str
    modules: List[str]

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

class ChatResponse(BaseModel):
    reply: str
    module: str
    suggestions: List[str] = []
    data: Optional[Dict[str, Any]] = None

class LiteratureSearchRequest(BaseModel):
    query: str
    databases: Optional[List[str]] = ["pubmed"]
    max_results: Optional[int] = 20
    date_from: Optional[str] = None
    date_to: Optional[str] = None
    dedup_threshold: Optional[float] = 0.85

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

app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description=settings.APP_DESCRIPTION,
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
    if path in PUBLIC_API_PATHS:
        return await call_next(request)

    from backend.database.connection import SessionLocal
    db = SessionLocal()
    try:
        user = get_request_user(request, db)
        if user is None:
            return JSONResponse(
                status_code=401,
                content={"detail": "未登录或登录已过期，请先登录", "code": "auth_required"},
            )
        # 端点内可用 request.state.user 直接取，免去重复查库
        request.state.user = user
    finally:
        db.close()

    return await call_next(request)


# 启动时自动创建数据库表（新增表不会影响已有数据）
@app.on_event("startup")
def _startup_init_db():
    from backend.database.models import init_db
    init_db()

    # 首次启动（或用户表为空）时创建默认管理员，并认领历史无主项目，
    # 否则启用数据隔离后旧项目会对所有人不可见。
    try:
        from backend.database.connection import SessionLocal
        from backend.modules.auth.service import get_auth_service
        db = SessionLocal()
        try:
            msg = get_auth_service().ensure_default_admin(db)
            if msg:
                print(f"[auth] {msg}")
        finally:
            db.close()
    except Exception as e:
        print(f"[auth] 初始化管理员失败：{e}")

# 模块清单（21 个业务模块，口径与 README 核心功能表一致）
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
    # --- 高级分析模块 (3) ---
    {"id": "grade_assessment", "name": "GRADE 证据评价", "icon": "grade", "group": "analysis", "path": "/api/v1/grade/calculate"},
    {"id": "meta_analysis", "name": "Meta 分析", "icon": "forest", "group": "analysis", "path": "/api/v1/meta-analysis/calculate"},
    {"id": "statistical_analysis", "name": "统计分析引擎", "icon": "sigma", "group": "analysis", "path": "/api/v1/projects/{project_id}/study-data/analyze"},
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
    return HealthResponse(
        status="ok",
        version=settings.APP_VERSION,
        modules=[m["id"] for m in MODULES],
    )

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
async def get_settings():
    """获取当前应用设置（脱敏）"""
    return {
        "app_name": settings.APP_NAME,
        "app_version": settings.APP_VERSION,
        "app_description": settings.APP_DESCRIPTION,
        "current_llm": settings.get_llm_config(),
        "providers": settings.get_all_providers_config(),
        "llm_models": settings.get_llm_models(),
        "active_model_id": getattr(settings, "ACTIVE_MODEL_ID", None),
        "data_dir": str(settings.DATA_DIR),
        "upload_dir": str(settings.UPLOAD_DIR),
        "output_dir": str(settings.OUTPUT_DIR),
        "database_url": settings.DATABASE_URL.replace(
            settings.LLM_API_KEY, "***"
        ) if settings.LLM_API_KEY else settings.DATABASE_URL,
    }


@app.put("/api/v1/settings")
async def update_settings(req: SettingsUpdateRequest):
    """更新应用设置"""
    updates = req.model_dump(exclude_none=True)
    # 处理空字符串：允许清空 API Key
    raw = req.model_dump()
    for k, v in raw.items():
        if v == "" and k not in updates:
            updates[k] = ""

    result = settings.update_settings(updates)

    # 重新初始化 LLM 单例
    from backend.core.llm_service import LLMService
    import backend.core.llm_service as llm_module
    llm_module.llm_service = LLMService()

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
async def test_llm_connection():
    """测试当前 LLM 连接（优先使用多模型系统中的活跃模型）"""
    from backend.core.llm_service import LLMService

    # 优先使用多模型系统中的活跃模型
    active_config = settings.get_active_model_config()
    if active_config:
        llm = LLMService.from_config(active_config)
        model_name = active_config.get("name", active_config.get("model", ""))
    else:
        # 回退到旧版单提供商配置
        llm = LLMService()
        model_name = llm.default_model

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
            "model": llm.default_model,
            "reply": reply[:200],
            "message": f"连接成功 - {model_name}（提供商: {llm.provider}, 模型: {llm.default_model}）",
        }
    except Exception as e:
        return {
            "success": False,
            "available": True,
            "error": str(e),
            "message": f"连接失败: {str(e)}",
        }

# ============================================================
# 多 LLM 模型管理
# ============================================================

@app.get("/api/v1/models")
async def list_models():
    """列出所有已配置的模型"""
    return {
        "success": True,
        "models": settings.get_llm_models(),
        "active_model_id": getattr(settings, "ACTIVE_MODEL_ID", None),
    }

@app.post("/api/v1/models")
async def add_model(req: dict):
    """添加新模型配置"""
    # req contains: name, provider, api_key, base_url, model, enabled
    result = settings.add_llm_model(req)
    return result

@app.put("/api/v1/models/{model_id}")
async def update_model(model_id: str, req: dict):
    """更新模型配置"""
    result = settings.update_llm_model(model_id, req)
    return result

@app.delete("/api/v1/models/{model_id}")
async def delete_model(model_id: str):
    """删除模型配置"""
    result = settings.delete_llm_model(model_id)
    return result

@app.post("/api/v1/models/{model_id}/activate")
async def activate_model(model_id: str):
    """设为当前活跃模型"""
    result = settings.set_active_model(model_id)
    # 重新初始化全局 LLM 服务
    from backend.core.llm_service import LLMService
    import backend.core.llm_service as llm_module
    config = settings.get_active_model_config()
    if config:
        llm_module.llm_service = LLMService.from_config(config)
    return result

@app.get("/api/v1/models/active")
async def get_active_model():
    """获取当前活跃模型信息"""
    active_id = getattr(settings, "ACTIVE_MODEL_ID", None)
    if not active_id:
        return {"success": True, "active_model": None, "message": "未设置活跃模型"}
    return {"success": True, "active_model": settings.get_llm_model(active_id)}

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
    timeout: float = 240.0,
) -> Dict[str, Any]:
    """
    建立该项目的研究设计基线，返回 dict（统计分析与数据核查的入参）。

    基线是「先建立、再拼进上下文」，不是从上下文反向解析：
    `parse_baseline_from_context` 只认 `【主要终点】` 这类方括号标记，
    而项目上下文里根本没有这些标记，因此那条路解析不出任何东西。
    正解与 AutoCompleteService 一致：`build_baseline()` → `to_dict()`。

    LLM 不可用或超时时，`build_baseline(info, None)` 走规则回退，
    仍会给出带可匹配关键词的终点与分组，不会退化成空字典。
    """
    if not project_info:
        return {}

    from backend.modules.study_baseline import build_baseline
    from backend.core.llm_service import LLMService

    llm = None
    try:
        cfg = settings.get_active_model_config()
        llm = LLMService.from_config(cfg) if cfg else LLMService()
    except Exception as exc:
        # 不静默：模型配置读不出来会直接决定后面走规则回退，必须留痕
        print(f"[baseline] 活跃模型配置不可用，将走规则回退: {type(exc).__name__}: {exc}")
        llm = None

    try:
        # budget 比外层闸门略短：让 LLM 层在闸门触发之前主动收尾
        # （用完主模型窗口后还能走一轮跨模型故障转移），而不是被
        # wait_for 硬砍导致 llm_service 的故障转移分支永不执行。
        _budget = timeout - 10.0 if timeout > 20.0 else timeout
        bl = await asyncio.wait_for(
            build_baseline(project_info, llm, budget=_budget), timeout=timeout)
    except Exception as exc:
        # 超时或 LLM 报错都退到规则分支，绝不返回空基线。
        # 但原因必须打出来：此处曾裸吞 180s asyncio.TimeoutError，
        # 使「LLM 推理端挂起」与「LLM 返回内容不合格」在日志上无法区分，
        # 排查统计分析 400 时白绕了一大圈。本模块无 logger，故用 print。
        print(
            f"[baseline] build_baseline 失败/超时（timeout={timeout}s），"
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

from sqlalchemy.orm import Session
from backend.database.connection import get_db
from backend.database.models import Conversation, ConversationMessage
from backend.modules.project_management.service import get_project_service
# get_optional_user / scope_user_id / owner_user_id 已在文件上方（认证路由挂载处）导入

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
                "created_at": m.created_at.isoformat() if m.created_at else None,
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

@app.post("/api/v1/chat")
async def chat(req: ChatRequest, db: Session = Depends(get_db),
               user=Depends(get_optional_user)):
    from backend.core.engine import HookLoopEngine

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
    req.context = _ctx

    # ---- 附件/引用注入：把参考资料拼到用户问题之前 ----
    original_message = req.message
    attachment_note = ""
    if req.attachments:
        try:
            from backend.modules.attachments.service import build_reference_block

            ref_block = build_reference_block(req.attachments)
            if ref_block:
                req.message = ref_block + "\n【用户问题】\n" + (original_message or "请基于以上资料进行分析")
                labels = []
                for att in req.attachments:
                    t = att.get("title") or att.get("source") or "附件"
                    labels.append(str(t)[:60])
                attachment_note = "\n\n> 📎 本次附带资料：" + "、".join(labels)
        except Exception as e:
            print(f"[chat] 附件注入失败: {e}")

    engine = HookLoopEngine(model_id=req.model_id)
    result = await engine.process(req)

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
            )
            db.add(user_msg)

            # 保存 AI 回复
            ai_msg = ConversationMessage(
                conversation_id=req.conversation_id,
                role="ai",
                content=result.get("reply", ""),
                module=result.get("module", "general"),
                suggestions=result.get("suggestions"),
            )
            db.add(ai_msg)

            # 更新会话元数据
            conv.message_count += 2
            # 第一条消息时自动生成标题（取用户消息前 30 字）
            if conv.title == "新对话" and original_message:
                conv.title = original_message[:30] + ("..." if len(original_message) > 30 else "")
            db.commit()

    return result

@app.websocket("/api/v1/ws")
async def websocket_endpoint(ws: WebSocket):
    # WebSocket 不经过 http 中间件，门禁必须在此单独做一遍。
    # 浏览器 WebSocket 无法自定义请求头，故令牌走 ?token= 查询参数。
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
    try:
        while True:
            data = await ws.receive_text()
            msg = json.loads(data)
            from backend.core.engine import HookLoopEngine
            req = ChatRequest(**msg)
            engine = HookLoopEngine(model_id=req.model_id)
            result = await engine.process(req)
            await ws.send_text(json.dumps(result, ensure_ascii=False))
    except WebSocketDisconnect:
        pass
    except Exception as e:
        await ws.send_text(json.dumps({"error": str(e)}, ensure_ascii=False))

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

    # LoopChecker(llm_service=None) 会让第 7 项 llm_supplement_check 走
    # 「LLM 不可用，已跳过」分支并回填 score=100.0，把 total_score 抬成假满分，
    # 同时使下面的 budget 透传成为死代码。注入方式与 :495-500 的 baseline 通道
    # 一致：优先活跃模型配置，读不出来才回退旧版单提供商配置。
    # 注意：backend.core.llm_service 模块并没有可读的 llm_service 单例
    # （:305 / :399 的 llm_module.llm_service 是无人读取的死写入），
    # 所以这里必须自行构造，不能 import 一个不存在的单例。
    _llm = None
    try:
        _cfg = settings.get_active_model_config()
        _llm = LLMService.from_config(_cfg) if _cfg else LLMService()
    except Exception as exc:
        # 不静默：LLM 拿不到会直接决定第 7 项被跳过，必须留痕。
        # 本模块无 logger（见 :517 同样的处置），故用 print。
        print(
            f"[loop-check] 构造 LLMService 失败，第 7 项将跳过: "
            f"{type(exc).__name__}: {exc}"
        )
        _llm = None

    checker = LoopChecker(llm_service=_llm)
    # budget 比客户端闸门短 10s：前端 api.js 的 loopCheck() 未传 timeout，
    # 走 API_DEFAULT_TIMEOUT_MS = 240000（240s）。本端点自身没有 wait_for，
    # 超时完全由客户端 abort 决定，故让 LLM 层在闸门触发前主动收尾。
    result = await checker.check(
        req.content, req.module, req.project_context, budget=230.0
    )
    return result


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
    svc = ProjectAutoComplete()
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
    if not task:
        return {"status": "idle", "message": "暂无自动完成任务", "progress": None, "result": None}
    return {
        "status": task.get("status", "idle"),
        "progress": task.get("progress", {}),
        "result": task.get("result"),
        "error": task.get("error"),
    }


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
# 前端静态资源
# ============================================================

frontend_dir = settings.FRONTEND_DIR
if frontend_dir.exists():
    app.mount("/css", StaticFiles(directory=str(frontend_dir / "css")), name="css")
    app.mount("/js", StaticFiles(directory=str(frontend_dir / "js")), name="js")
    app.mount("/assets", StaticFiles(directory=str(frontend_dir / "assets")), name="assets")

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
