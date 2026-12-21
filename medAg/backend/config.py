"""
应用配置
支持环境变量默认值 + JSON 配置文件动态覆盖
配置文件路径: data/settings.json
"""
import os
import sys
import json
import logging
from pathlib import Path
from typing import Any, Dict

from backend import runtime_paths as rp

logger = logging.getLogger(__name__)

# 仓库根目录（源码运行即项目根；仅用于日志/兼容参考）。
# 注意：需要区分「只读资源」与「可写用户数据」的场景请直接使用 runtime_paths，
# 不要继续假定数据一定位于仓库根目录下（打包后二者分离）。
BASE_DIR = rp.RESOURCE_ROOT if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent

# 配置文件路径（打包后位于用户可写数据目录）
SETTINGS_FILE = rp.SETTINGS_FILE


def _load_settings_file() -> Dict[str, Any]:
    """从 JSON 配置文件加载用户设置（不存在则返回空字典）"""
    try:
        if SETTINGS_FILE.exists():
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception as e:
        logger.warning("加载配置文件失败: %s", e)
    return {}


def _save_settings_file(data: Dict[str, Any]) -> None:
    """保存用户设置到 JSON 配置文件"""
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


class Settings:
    # 应用信息
    APP_NAME: str = "科研全流程 AI-Agent"
    APP_VERSION: str = "1.2.1"
    APP_DESCRIPTION: str = "临床科研智能助手 - 覆盖文献检索到论文发表全流程"

    # 服务器
    HOST: str = "127.0.0.1"
    PORT: int = 8765

    # ------------------------------------------------------------
    # 安全加固（SEC-08 / SEC-11）
    # 接口文档（/docs、/redoc、/openapi.json）会暴露全部接口清单，
    # 默认关闭，避免匿名遍历；需要时以 MEDAG_ENABLE_DOCS=1 显式开启。
    # CORS 不再使用通配符 "*"：默认仅允许本机同源访问，
    # 确需跨域时以 MEDAG_CORS_ORIGINS 逗号分隔列出白名单来源。
    # ------------------------------------------------------------
    ENABLE_DOCS: bool = os.getenv("MEDAG_ENABLE_DOCS", "").strip().lower() in (
        "1", "true", "yes", "on",
    )
    CORS_ORIGINS: list = [
        _o.strip() for _o in os.getenv(
            "MEDAG_CORS_ORIGINS",
            "http://127.0.0.1:8765,http://localhost:8765",
        ).split(",") if _o.strip()
    ]

    # ------------------------------------------------------------
    # 长任务超时上限（D3 / TC-PERF-09）
    # 历史上对话请求未设执行上限：当技能被误触发（例如含「研究方案」的
    # 改写请求被路由到方案生成）时会长时间不返回（实测 >240s），用户侧
    # 表现为系统卡死。这里给出统一上限，超时即返回降级结果，既避免对话
    # 请求无限期挂起，也避免单个长任务长期占用进程资源。
    # 可用 MEDAG_CHAT_TASK_TIMEOUT（秒）覆盖；<=0 表示不设上限（不建议）。
    # 默认 6000s（100 分钟）：300s 对「带多轮历史 + 大模型原生推理」的对话偏紧，
    # 实测会把仍在正常推理的请求提前掐断（维塔推理模型 reasoning 占满预算时尤甚）。
    # 抬高到 6000s 是为了容纳「对话内重交付物完整生成」——研究方案/SAP/CSR 等
    # 逐章生成本身就有 ~900s 预算，章节多（研究方案约 20 章）时整体耗时可达数十分钟，
    # 若此处过小，生成会被外层 wait_for 半途掐断。
    # ------------------------------------------------------------
    CHAT_TASK_TIMEOUT: float = float(os.getenv("MEDAG_CHAT_TASK_TIMEOUT", "6000") or "6000")

    # ------------------------------------------------------------
    # 对话内「重交付物完整生成」开关
    # 研究方案 / 课题标书 / SAP / CSR / eCRF 这类完整交付物，历史实现一律不在
    # 对话窗口内联生成（由 _try_heavy_deliverable_guard 引导至专用模块），原因是
    # 单 worker 被长时间占用且对话通道缺进度展示。现改为默认在对话内直接跑完整
    # 生成：SSE 下发章节级进度、复用「停止」按钮中断、产出照常落盘为交付物。
    # 置 False（MEDAG_CHAT_HEAVY_DELIVERABLE_INLINE=0）可恢复旧行为（改道专用模块）。
    # ------------------------------------------------------------
    CHAT_HEAVY_DELIVERABLE_INLINE: bool = os.getenv(
        "MEDAG_CHAT_HEAVY_DELIVERABLE_INLINE", "1"
    ).strip().lower() in ("1", "true", "yes", "on")

    # ------------------------------------------------------------
    # 交付物生成类「长任务」HTTP 超时上限（TC-PERF-09）
    # 研究方案 / SAP / CSR / 标书 / eCRF 等端点需要数分钟逐章生成。
    # 逐章生成器自身有 240s 总预算，但 HTTP 层此前**没有任何上界**：
    # 一旦底层的 LLM 调用长时间无响应，请求会一直挂着，占用单 worker
    # 的处理能力并触发网关 502（现象即「长任务期间全站接口不可用」）。
    # 这里给出统一的 HTTP 层上限，超时即返回结构化的超时降级响应，
    # 不再让请求无限期悬挂。可用 MEDAG_LONG_TASK_TIMEOUT（秒）覆盖。
    # ------------------------------------------------------------
    LONG_TASK_TIMEOUT: float = float(os.getenv("MEDAG_LONG_TASK_TIMEOUT", "420") or "420")

    # 数据库 (开发环境使用 SQLite；打包后位于用户可写数据目录)
    DATABASE_URL: str = rp.sqlite_url()

    # ------------------------------------------------------------
    # 认证与鉴权
    # 说明：环境未安装 python-jose / passlib，故不引入新依赖，
    # 采用标准库实现（PBKDF2-HMAC-SHA256 存密码 + HMAC-SHA256 签名令牌）。
    # SECRET_KEY 首次启动时自动生成并落盘到 data/settings.json，
    # 保证进程重启后已签发的令牌依旧有效。
    # ------------------------------------------------------------
    SECRET_KEY: str = os.getenv("MEDAG_SECRET_KEY", "")
    TOKEN_EXPIRE_HOURS: int = 24 * 7          # 令牌有效期（小时）
    PASSWORD_MIN_LENGTH: int = 6
    PBKDF2_ITERATIONS: int = 130000
    # 默认管理员（首次启动无任何用户时自动创建）
    DEFAULT_ADMIN_USERNAME: str = os.getenv("MEDAG_ADMIN_USER", "admin")
    DEFAULT_ADMIN_PASSWORD: str = os.getenv("MEDAG_ADMIN_PASSWORD", "admin123")

    # ------------------------------------------------------------
    # 会员套餐（三档，金额单位：元）
    # monthly      月度会员      168 元 / 30 天
    # monthly_auto 连续包月      158 元 / 30 天（自动续费）
    # yearly       包年会员     1280 元 / 365 天
    # ------------------------------------------------------------
    MEMBERSHIP_PLANS: list = [
        {
            "id": "monthly",
            "name": "月度会员",
            "price": 168.0,
            "period_days": 30,
            "auto_renew": False,
            "desc": "单次购买 30 天全功能权限",
            "highlight": False,
        },
        {
            "id": "monthly_auto",
            "name": "连续包月",
            "price": 158.0,
            "period_days": 30,
            "auto_renew": True,
            "desc": "每月自动续费，比月度会员立省 10 元",
            "highlight": True,
        },
        {
            "id": "yearly",
            "name": "包年会员",
            "price": 1280.0,
            "period_days": 365,
            "auto_renew": False,
            "desc": "一次购买 365 天，折合每月约 107 元",
            "highlight": False,
        },
    ]

    # LLM 配置 (OpenAI)
    LLM_PROVIDER: str = os.getenv("LLM_PROVIDER", "openai")
    LLM_API_KEY: str = os.getenv("LLM_API_KEY", "")
    LLM_BASE_URL: str = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1")
    LLM_MODEL: str = os.getenv("LLM_MODEL", "gpt-4o-mini")

    # DeepSeek
    DEEPSEEK_API_KEY: str = os.getenv("DEEPSEEK_API_KEY", "")
    DEEPSEEK_BASE_URL: str = "https://api.deepseek.com/v1"
    DEEPSEEK_MODEL: str = "deepseek-chat"

    # Qwen
    QWEN_API_KEY: str = os.getenv("QWEN_API_KEY", "")
    QWEN_BASE_URL: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    QWEN_MODEL: str = "qwen-plus"

    # 多 LLM 模型配置（存储在 settings.json 的 llm_models 字段）
    LLM_MODELS: list = []
    ACTIVE_MODEL_ID: str = None

    # 文献检索 API
    PUBMED_API_BASE: str = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
    CROSSREF_API_BASE: str = "https://api.crossref.org/works"
    # Embase (Elsevier) 检索 API。Embase 无免费开放接口：除 apiKey 外通常还需
    # 与 apiKey 配套的机构令牌 insttoken（用于校验机构订阅权益），二者缺一即 403。
    EMBASE_API_BASE: str = os.getenv(
        "EMBASE_API_BASE", "https://api.elsevier.com/content/embase/article"
    )
    EMBASE_API_KEY: str = os.getenv("EMBASE_API_KEY", "")
    EMBASE_INSTTOKEN: str = os.getenv("EMBASE_INSTTOKEN", "")
    # 中文DOI（ChinaDOI，中信所运营）解析页。中文期刊 DOI 与 Crossref 是两套
    # 注册机构（实测 10.19844/... 在 Crossref 返回 404，在 doi.org 302 到此页），
    # 因此 Crossref 未收录时回退到这里取书目信息。
    CHNDOI_RESOLVE_BASE: str = "https://www.chndoi.org/Resolution/Handler"

    # 图片附件处理：模型支持视觉时走多模态直传；否则回退 OCR 转文本
    # OCR 微服务地址（如 http://host.docker.internal:9080）；留空则不做 OCR 回退
    OCR_SERVICE_URL: str = os.getenv("OCR_SERVICE_URL", "").strip()
    OCR_TIMEOUT_SECONDS: float = float(os.getenv("OCR_TIMEOUT_SECONDS", "30") or "30")
    # 视觉模型识别规则（按模型名子串匹配，逗号分隔）；命中才启用多模态图片直传
    LLM_VISION_MODELS: str = os.getenv(
        "LLM_VISION_MODELS",
        "gpt-4o,gpt-4.1,gpt-4-turbo,gpt-5,o4-mini,qwen-vl,qwen2-vl,qwen2.5-vl,"
        "qwen3-vl,glm-4v,glm-4.1v,gemini,claude-3,claude-4,internvl,llava,"
        "minicpm-v,step-1v,ernie-4.5-vl",
    )

    # RAG 向量检索服务
    RAG_SERVICE_URL: str = os.getenv("RAG_SERVICE_URL", "http://127.0.0.1:8001")
    OPEN_CITATIONS_BASE: str = "https://opencitations.net/index/api/v2"

    # ------------------------------------------------------------
    # 附件理解增强（2026-11-27 设计）
    # 附件解析统一上限：超出即按「超限」类错误提示用户，不再静默截断落盘。
    # 解析在独立线程内执行并设看门狗超时，杜绝单个畸形文件拖死单 worker。
    # 相关性映射（方案 A）：把附件正文写入 RAG 服务中独立的 collection
    # （与医学语料库隔离），按 source 过滤取回最相关片段前插到注入块；
    # RAG 不可用/超时/空结果时降级为词法打分，不阻断主流程。
    # ------------------------------------------------------------
    MAX_ATTACHMENT_BYTES: int = int(os.getenv("MAX_ATTACHMENT_BYTES", str(50 * 1024 * 1024)) or str(50 * 1024 * 1024))
    PARSE_TIMEOUT_SECONDS: float = float(os.getenv("PARSE_TIMEOUT_SECONDS", "30") or "30")
    RAG_ATTACHMENT_COLLECTION: str = os.getenv("RAG_ATTACHMENT_COLLECTION", "medag_attachments").strip()
    ATTACHMENT_RELEVANCE_ENABLED: bool = os.getenv(
        "ATTACHMENT_RELEVANCE_ENABLED", "1"
    ).strip().lower() in ("1", "true", "yes", "on")
    ATTACHMENT_TOP_K: int = int(os.getenv("ATTACHMENT_TOP_K", "5") or "5")
    SEMANTIC_SCHOLAR_BASE: str = "https://api.semanticscholar.org/graph/v1"
    SEMANTIC_SCHOLAR_API_KEY: str = os.getenv("SEMANTIC_SCHOLAR_API_KEY", "")

    # 数据目录（可写；打包后位于用户应用数据目录）
    DATA_DIR: Path = rp.DATA_DIR
    UPLOAD_DIR: Path = rp.UPLOAD_DIR
    OUTPUT_DIR: Path = rp.OUTPUT_DIR

    # 前端目录（只读资源；打包后位于解包资源目录）
    FRONTEND_DIR: Path = rp.FRONTEND_DIR

    # 桌面客户端安装包目录（只读；可用 MEDAG_DOWNLOADS_DIR 覆盖）
    DOWNLOADS_DIR: Path = rp.DOWNLOADS_DIR

    def __init__(self):
        # 首次启动引导：创建可写目录、把随包默认技能/模板补缺复制到用户目录
        try:
            rp.bootstrap_user_data()
        except Exception as e:  # 引导失败不应阻断启动
            logger.warning("用户数据目录引导失败: %s", e)
        self.DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        self.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        # 从配置文件加载覆盖项
        self._file_settings = _load_settings_file()
        self._apply_file_settings()
        self._ensure_secret_key()

    def _ensure_secret_key(self) -> None:
        """
        保证 SECRET_KEY 存在且稳定。
        令牌签名依赖它，若每次启动随机生成，用户重启服务后全部掉线；
        故首次生成后写入 settings.json 长期复用。
        """
        if getattr(self, "SECRET_KEY", ""):
            return
        import secrets
        self.SECRET_KEY = secrets.token_urlsafe(48)
        try:
            data = _load_settings_file()
            data["secret_key"] = self.SECRET_KEY
            _save_settings_file(data)
            self._file_settings = data
        except Exception as e:
            # 写盘失败不阻断启动，但要提示（重启会导致旧令牌失效）
            logger.warning("SECRET_KEY 持久化失败，重启后已签发令牌将失效: %s", e)

    def _apply_file_settings(self) -> None:
        """将配置文件中的值应用到实例属性"""
        for key, val in self._file_settings.items():
            if hasattr(self, key.upper()) or key.upper() in (
                "LLM_PROVIDER", "LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL",
                "DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL", "DEEPSEEK_MODEL",
                "QWEN_API_KEY", "QWEN_BASE_URL", "QWEN_MODEL",
            ):
                setattr(self, key.upper(), val)
        # 加载多模型配置列表
        self.LLM_MODELS = self._file_settings.get("llm_models", []) or []
        self.ACTIVE_MODEL_ID = self._file_settings.get("active_model_id", None)

    def get_llm_config(self) -> Dict[str, Any]:
        """获取当前 LLM 配置（脱敏），根据当前 provider 返回对应配置"""
        providers_map = {
            "openai": ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL"),
            "deepseek": ("DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL", "DEEPSEEK_MODEL"),
            "qwen": ("QWEN_API_KEY", "QWEN_BASE_URL", "QWEN_MODEL"),
        }
        key_attr, url_attr, model_attr = providers_map.get(
            self.LLM_PROVIDER.lower(), providers_map["openai"]
        )
        api_key = getattr(self, key_attr, "")
        base_url = getattr(self, url_attr, "")
        model = getattr(self, model_attr, "")
        return {
            "provider": self.LLM_PROVIDER,
            "api_key_masked": _mask_key(api_key),
            "api_key_set": bool(api_key),
            "base_url": base_url,
            "model": model,
            "available": bool(api_key),
        }

    def get_all_providers_config(self) -> Dict[str, Any]:
        """获取所有提供商配置（脱敏）"""
        return {
            "openai": {
                "api_key_masked": _mask_key(self.LLM_API_KEY),
                "api_key_set": bool(self.LLM_API_KEY),
                "base_url": self.LLM_BASE_URL,
                "model": self.LLM_MODEL,
            },
            "deepseek": {
                "api_key_masked": _mask_key(self.DEEPSEEK_API_KEY),
                "api_key_set": bool(self.DEEPSEEK_API_KEY),
                "base_url": self.DEEPSEEK_BASE_URL,
                "model": self.DEEPSEEK_MODEL,
            },
            "qwen": {
                "api_key_masked": _mask_key(self.QWEN_API_KEY),
                "api_key_set": bool(self.QWEN_API_KEY),
                "base_url": self.QWEN_BASE_URL,
                "model": self.QWEN_MODEL,
            },
        }

    def update_settings(self, updates: Dict[str, Any]) -> Dict[str, Any]:
        """更新配置并持久化到文件"""
        # 更新内存中的值
        key_map = {
            "llm_provider": "LLM_PROVIDER",
            "llm_api_key": "LLM_API_KEY",
            "llm_base_url": "LLM_BASE_URL",
            "llm_model": "LLM_MODEL",
            "deepseek_api_key": "DEEPSEEK_API_KEY",
            "deepseek_base_url": "DEEPSEEK_BASE_URL",
            "deepseek_model": "DEEPSEEK_MODEL",
            "qwen_api_key": "QWEN_API_KEY",
            "qwen_base_url": "QWEN_BASE_URL",
            "qwen_model": "QWEN_MODEL",
        }
        changed = []
        for k, v in updates.items():
            attr = key_map.get(k.lower())
            if attr:
                # 空字符串或 None 时跳过（不覆盖已有值），除非明确传空字符串
                if v is not None:
                    setattr(self, attr, v)
                    self._file_settings[k.lower()] = v
                    changed.append(k)

        if changed:
            _save_settings_file(self._file_settings)
            logger.info("配置已更新: %s", ", ".join(changed))

        return {"changed": changed, "total": len(changed)}

    # ============================================================
    # 多 LLM 模型管理
    # ============================================================
    def _persist_llm_models(self) -> None:
        """将当前 LLM_MODELS 与 ACTIVE_MODEL_ID 持久化到配置文件"""
        self._file_settings["llm_models"] = self.LLM_MODELS
        self._file_settings["active_model_id"] = self.ACTIVE_MODEL_ID
        _save_settings_file(self._file_settings)

    def get_llm_models(self) -> list:
        """返回所有模型配置列表（api_key 脱敏）"""
        masked = []
        for cfg in self.LLM_MODELS:
            item = dict(cfg)
            item["api_key"] = _mask_key(item.get("api_key", ""))
            item["api_key_set"] = bool(cfg.get("api_key"))
            item["is_active"] = (cfg.get("id") == self.ACTIVE_MODEL_ID)
            masked.append(item)
        return masked

    def get_llm_model(self, model_id: str) -> Dict[str, Any]:
        """返回单个模型配置（api_key 脱敏）"""
        for cfg in self.LLM_MODELS:
            if cfg.get("id") == model_id:
                item = dict(cfg)
                item["api_key"] = _mask_key(item.get("api_key", ""))
                item["api_key_set"] = bool(cfg.get("api_key"))
                item["is_active"] = (cfg.get("id") == self.ACTIVE_MODEL_ID)
                return item
        return None

    def get_llm_model_raw(self, model_id: str) -> Dict[str, Any]:
        """返回单个模型配置（含真实 api_key，供内部使用）"""
        for cfg in self.LLM_MODELS:
            if cfg.get("id") == model_id:
                return dict(cfg)
        return None

    def add_llm_model(self, config: Dict[str, Any]) -> Dict[str, Any]:
        """添加新模型配置；未提供 id 时自动生成 UUID"""
        import uuid
        new_cfg = {
            "id": config.get("id") or str(uuid.uuid4()),
            "name": config.get("name", "未命名模型"),
            "provider": (config.get("provider") or "custom").lower(),
            "api_key": config.get("api_key", "") or "",
            "base_url": config.get("base_url", "") or "",
            "model": config.get("model", "") or "",
            "enabled": bool(config.get("enabled", True)),
        }
        self.LLM_MODELS.append(new_cfg)
        self._persist_llm_models()
        logger.info("新增 LLM 模型: id=%s, name=%s", new_cfg["id"], new_cfg["name"])
        return {
            "success": True,
            "model": self.get_llm_model(new_cfg["id"]),
            "message": f"模型 {new_cfg['name']} 已添加",
        }

    def update_llm_model(self, model_id: str, updates: Dict[str, Any]) -> Dict[str, Any]:
        """更新指定模型配置"""
        for cfg in self.LLM_MODELS:
            if cfg.get("id") == model_id:
                # 仅更新允许的字段；空字符串视为清空 api_key
                for field in ("name", "provider", "api_key", "base_url", "model", "enabled"):
                    if field in updates:
                        cfg[field] = updates[field]
                self._persist_llm_models()
                logger.info("更新 LLM 模型: id=%s", model_id)
                return {
                    "success": True,
                    "model": self.get_llm_model(model_id),
                    "message": "模型配置已更新",
                }
        return {"success": False, "message": f"未找到模型: {model_id}"}

    def delete_llm_model(self, model_id: str) -> Dict[str, Any]:
        """删除指定模型配置；若删除的是当前活跃模型，重置 active_model_id"""
        before = len(self.LLM_MODELS)
        self.LLM_MODELS = [c for c in self.LLM_MODELS if c.get("id") != model_id]
        if len(self.LLM_MODELS) == before:
            return {"success": False, "message": f"未找到模型: {model_id}"}
        # 删除的是活跃模型则重置
        if self.ACTIVE_MODEL_ID == model_id:
            self.ACTIVE_MODEL_ID = None
        self._persist_llm_models()
        logger.info("删除 LLM 模型: id=%s", model_id)
        return {"success": True, "message": "模型已删除"}

    def set_active_model(self, model_id: str) -> Dict[str, Any]:
        """设置当前活跃模型 id"""
        # 校验模型是否存在
        target = self.get_llm_model_raw(model_id)
        if not target:
            return {"success": False, "message": f"未找到模型: {model_id}"}
        self.ACTIVE_MODEL_ID = model_id
        self._persist_llm_models()
        logger.info("活跃模型已设置为: id=%s, name=%s", model_id, target.get("name"))
        return {
            "success": True,
            "active_model_id": model_id,
            "message": f"已切换活跃模型为 {target.get('name', model_id)}",
        }

    def get_active_model_config(self) -> Dict[str, Any]:
        """返回当前活跃模型的完整配置（含真实 api_key）；未设置或不存在时返回 None"""
        if not self.ACTIVE_MODEL_ID:
            return None
        return self.get_llm_model_raw(self.ACTIVE_MODEL_ID)


def _mask_key(key: str) -> str:
    """对 API Key 进行脱敏处理"""
    if not key:
        return ""
    if len(key) <= 8:
        return key[:2] + "***"
    return key[:4] + "*" * (len(key) - 8) + key[-4:]


settings = Settings()
