"""
用户级大模型配置服务

职责：
1. 提供系统内置、全员可用的「维塔大模型」（代码常量，非 OpenAI 协议，
   免 Key，任何用户都能看到与使用，但不可编辑/删除）；
2. 管理 user_llm_models 表中每个用户私有的 OpenAI 兼容模型配置，
   所有读写都强制按 user_id 过滤，实现用户之间的大模型设置隔离；
3. 为 LLMService / HookLoopEngine 提供「按用户解析可用配置」的统一入口，
   并校验客户端传入的 config_uid 属主，防止越权使用他人模型。

配置字典（内部流转，含真实 key）与旧 settings 多模型结构保持兼容：
    {id, name, provider, api_key, base_url, model, enabled,
     builtin, owned_by, is_active, use_rag, retrieval_methods}
列表接口返回前统一经 mask_config() 脱敏，绝不外显真实 key。
"""
import logging
import os
import uuid
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from backend.database.models import UserLlmModel

logger = logging.getLogger(__name__)


# ============================================================
# 系统内置：维塔大模型
# ============================================================
# 固定 uid：前端/客户端用它激活维塔；不以自增 id 出现，避免与个人配置混淆。
VITA_MODEL_UID = "builtin-vita"
VITA_PROVIDER = "vita"
# 默认走本机 vLLM 推理服务（compose 网络内的服务名 llm_service，见 docker-compose.yml，
# 由 trainQwen3VL_3.5/deploy_vl_vllm.py 提供 /generate 接口）。
# 如需切回原「维塔」服务，设环境变量 VITA_BASE_URL=http://192.168.0.214:8802/clinical_trial
VITA_BASE_URL = os.getenv("VITA_BASE_URL", "http://llm_service:9013/generate")
VITA_RETRIEVAL_METHODS = ["clinicaltrials", "pubmed"]


def vita_config() -> Dict[str, Any]:
    """返回维塔大模型的内部配置字典（无 api_key；标记 builtin）。"""
    return {
        "id": VITA_MODEL_UID,
        "name": "维塔大模型",
        "provider": VITA_PROVIDER,
        "api_key": "",
        "base_url": VITA_BASE_URL,
        "model": "",
        "enabled": True,
        "builtin": True,
        "owned_by": None,
        "is_active": False,  # 由调用方按当前用户活跃状态覆盖
        "use_rag": True,
        "retrieval_methods": list(VITA_RETRIEVAL_METHODS),
    }


def is_builtin_uid(config_uid: Optional[str]) -> bool:
    """是否为内置模型标识（内置模型不可改/删）"""
    return config_uid == VITA_MODEL_UID


def _mask_key(key: Optional[str]) -> str:
    """对 API Key 脱敏（与 config._mask_key 口径一致）"""
    key = key or ""
    if not key:
        return ""
    if len(key) <= 8:
        return key[:2] + "***"
    return key[:4] + "*" * (len(key) - 8) + key[-4:]


def _row_to_dict(row: UserLlmModel, *, raw: bool = False) -> Dict[str, Any]:
    """ORM 行 → 配置字典。raw=False 时脱敏 api_key。"""
    cfg: Dict[str, Any] = {
        "id": row.config_uid,
        "name": row.name,
        "provider": (row.provider or "custom").lower(),
        "api_key": row.api_key or "",
        "base_url": row.base_url or "",
        "model": row.model or "",
        "enabled": bool(row.enabled),
        "builtin": False,
        "owned_by": int(row.user_id),
        "is_active": bool(row.is_active),
        "use_rag": False,
        "retrieval_methods": [],
    }
    if not raw:
        cfg["api_key"] = _mask_key(cfg["api_key"])
        cfg["api_key_set"] = bool(row.api_key)
    return cfg


def mask_config(cfg: Dict[str, Any], *, is_active: Optional[bool] = None) -> Dict[str, Any]:
    """把内部配置字典脱敏为可下发给前端的形态。"""
    item = dict(cfg)
    raw_key = item.get("api_key") or ""
    item["api_key_set"] = bool(raw_key) or item.get("provider") == VITA_PROVIDER
    item["api_key"] = _mask_key(raw_key)
    item["builtin"] = bool(item.get("builtin"))
    if is_active is not None:
        item["is_active"] = bool(is_active)
    return item


# ============================================================
# 用户级模型服务
# ============================================================
class UserModelService:
    """按用户隔离的大模型配置读写。每次请求用一个 db Session 构造。"""

    def __init__(self, db: Session, user_id: int):
        self.db = db
        self.user_id = int(user_id)

    # ---------- 查询 ----------
    def _own_query(self):
        return self.db.query(UserLlmModel).filter(UserLlmModel.user_id == self.user_id)

    def _get_raw_row(self, config_uid: str) -> Optional[UserLlmModel]:
        """按 uid 取本人配置行；非本人 / 不存在一律 None（不区分以避免探测）"""
        if not config_uid or is_builtin_uid(config_uid):
            return None
        return (
            self._own_query()
            .filter(UserLlmModel.config_uid == config_uid)
            .first()
        )

    def get_active_row(self) -> Optional[UserLlmModel]:
        """取本人当前活跃的个人模型行（至多一行）"""
        return (
            self._own_query()
            .filter(UserLlmModel.is_active.is_(True))
            .first()
        )

    def active_config_uid(self) -> Optional[str]:
        row = self.get_active_row()
        return row.config_uid if row else None

    def list_configs(self) -> List[Dict[str, Any]]:
        """列出本人私有模型（脱敏），不含内置维塔（维塔由 list_all 单独拼接）。"""
        rows = (
            self._own_query()
            .order_by(UserLlmModel.created_at.asc(), UserLlmModel.id.asc())
            .all()
        )
        return [_row_to_dict(r, raw=False) for r in rows]

    def list_all(self) -> List[Dict[str, Any]]:
        """列出当前用户可见的全部模型：内置维塔 + 本人私有配置（均脱敏）。

        维塔始终排在最前；维塔的 is_active 取决于该用户是否有个人活跃模型——
        没有任何个人活跃模型时，维塔视为其当前活跃（默认）模型。
        """
        personal = self.list_configs()
        active_uid = self.active_config_uid()
        vita = vita_config()
        vita["is_active"] = active_uid is None  # 无个人活跃 → 默认维塔
        result = [mask_config(vita)]
        for cfg in personal:
            cfg["is_active"] = (cfg.get("id") == active_uid)
            result.append(cfg)
        return result

    def get_config_masked(self, config_uid: str) -> Optional[Dict[str, Any]]:
        """取单个模型的脱敏视图（含内置维塔）。非本人/不存在 → None。"""
        if is_builtin_uid(config_uid):
            vita = vita_config()
            vita["is_active"] = self.active_config_uid() is None
            return mask_config(vita)
        row = self._get_raw_row(config_uid)
        if not row:
            return None
        return _row_to_dict(row, raw=False)

    def get_config_raw(self, config_uid: str) -> Optional[Dict[str, Any]]:
        """取单个模型的内部配置（含真实 key），供 LLMService 使用。

        内置维塔返回常量字典；个人配置强制 user_id 过滤，越权返回 None。
        """
        if is_builtin_uid(config_uid):
            return vita_config()
        row = self._get_raw_row(config_uid)
        if not row:
            return None
        return _row_to_dict(row, raw=True)

    def get_active_config(self) -> Dict[str, Any]:
        """解析当前用户的活跃模型内部配置（含真实 key / 维塔常量）。

        优先级：本人标记为活跃的个人模型 → 内置维塔大模型（默认）。
        任何用户即使从未配置过个人模型，也始终有维塔可用。
        """
        row = self.get_active_row()
        if row and row.enabled:
            return _row_to_dict(row, raw=True)
        if row and not row.enabled:
            logger.warning("用户 %s 的活跃模型已禁用，回退维塔", self.user_id)
        return vita_config()

    def list_failover_configs(self, exclude_uid: Optional[str]) -> List[Dict[str, Any]]:
        """当前用户可用的故障转移候选（含真实 key），排除当前模型。

        候选范围严格限定为：本人启用的私有模型 + 系统内置维塔。
        绝不会包含其他用户的模型。
        """
        candidates: List[Dict[str, Any]] = []
        rows = (
            self._own_query()
            .filter(UserLlmModel.enabled.is_(True))
            .all()
        )
        for row in rows:
            if row.config_uid == exclude_uid:
                continue
            # OpenAI 兼容模型必须有 key 才能作为候选
            if not (row.api_key or "").strip():
                continue
            candidates.append(_row_to_dict(row, raw=True))
        # 维塔作为兜底候选（免 key），除非当前用的就是维塔
        if exclude_uid != VITA_MODEL_UID:
            candidates.append(vita_config())
        return candidates

    # ---------- 写入 ----------
    def create_config(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """新增本人私有模型。返回 {success, message, model}。"""
        name = (payload.get("name") or "").strip()
        if not name:
            return {"success": False, "message": "模型显示名称不能为空"}
        provider = (payload.get("provider") or "custom").lower()
        if provider == VITA_PROVIDER:
            # 不允许用户自建 provider=vita 的模型，维塔只能是内置那一个
            provider = "custom"
        base_url = (payload.get("base_url") or "").strip()
        model = (payload.get("model") or "").strip()
        api_key = payload.get("api_key") or ""
        enabled = bool(payload.get("enabled", True))

        # 同名冲突（每用户内唯一）
        exists = self._own_query().filter(UserLlmModel.name == name).first()
        if exists:
            return {"success": False, "message": f"已存在同名模型：{name}"}

        row = UserLlmModel(
            config_uid=str(uuid.uuid4()),
            user_id=self.user_id,
            name=name,
            provider=provider,
            api_key=api_key,
            base_url=base_url,
            model=model,
            enabled=enabled,
            is_active=False,
        )
        self.db.add(row)
        # 第一个个人模型：不自动抢占活跃（默认仍是维塔），由用户显式激活
        self.db.commit()
        self.db.refresh(row)
        logger.info("用户 %s 新增模型 %s(%s)", self.user_id, row.config_uid, name)
        return {
            "success": True,
            "model": _row_to_dict(row, raw=False),
            "message": f"模型 {name} 已添加",
        }

    def update_config(self, config_uid: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        """更新本人私有模型；内置模型或非本人模型拒绝。"""
        if is_builtin_uid(config_uid):
            return {"success": False, "message": "内置维塔大模型不可编辑"}
        row = self._get_raw_row(config_uid)
        if not row:
            return {"success": False, "message": f"未找到模型: {config_uid}"}

        if "name" in payload:
            new_name = (payload.get("name") or "").strip()
            if not new_name:
                return {"success": False, "message": "模型显示名称不能为空"}
            clash = (
                self._own_query()
                .filter(UserLlmModel.name == new_name, UserLlmModel.id != row.id)
                .first()
            )
            if clash:
                return {"success": False, "message": f"已存在同名模型：{new_name}"}
            row.name = new_name
        if "provider" in payload:
            provider = (payload.get("provider") or "custom").lower()
            # 不允许把个人模型改成内置 vita；vita 一律归一为 custom
            row.provider = "custom" if provider == VITA_PROVIDER else provider
        if "api_key" in payload:
            # 空字符串视为清空 key
            row.api_key = payload.get("api_key") or ""
        if "base_url" in payload:
            row.base_url = (payload.get("base_url") or "").strip()
        if "model" in payload:
            row.model = (payload.get("model") or "").strip()
        if "enabled" in payload:
            row.enabled = bool(payload.get("enabled"))

        self.db.commit()
        self.db.refresh(row)
        logger.info("用户 %s 更新模型 %s", self.user_id, config_uid)
        return {
            "success": True,
            "model": _row_to_dict(row, raw=False),
            "message": "模型配置已更新",
        }

    def delete_config(self, config_uid: str) -> Dict[str, Any]:
        """删除本人私有模型；内置模型或非本人模型拒绝。删除活跃模型后回到维塔默认。"""
        if is_builtin_uid(config_uid):
            return {"success": False, "message": "内置维塔大模型不可删除"}
        row = self._get_raw_row(config_uid)
        if not row:
            return {"success": False, "message": f"未找到模型: {config_uid}"}
        was_active = bool(row.is_active)
        name = row.name
        self.db.delete(row)
        self.db.commit()
        logger.info("用户 %s 删除模型 %s(%s)", self.user_id, config_uid, name)
        message = "模型已删除"
        if was_active:
            # 没有其他活跃行，解析层自动回退维塔
            message = f"模型 {name} 已删除，已恢复使用维塔大模型"
        return {"success": True, "message": message}

    def activate(self, config_uid: str) -> Dict[str, Any]:
        """把指定模型设为本人唯一活跃模型；内置/本人校验后再切换。"""
        target: Optional[Dict[str, Any]]
        if is_builtin_uid(config_uid):
            target = vita_config()
        else:
            row = self._get_raw_row(config_uid)
            if not row:
                return {"success": False, "message": f"未找到模型: {config_uid}"}
            target = _row_to_dict(row, raw=True)

        # 清空本人现有活跃标记（至多一行，但稳妥起见批量清）
        self._own_query().filter(UserLlmModel.is_active.is_(True)).update(
            {UserLlmModel.is_active: False}, synchronize_session=False
        )
        if not is_builtin_uid(config_uid):
            row = self._get_raw_row(config_uid)
            if row:
                row.is_active = True
        # 激活维塔 = 不设置任何个人活跃行（默认即维塔）
        self.db.commit()
        logger.info("用户 %s 激活模型 %s", self.user_id, config_uid)
        return {
            "success": True,
            "active_model_id": config_uid,
            "message": f"已切换活跃模型为 {target.get('name')}",
        }


# ============================================================
# 无 Session 的便捷解析（供 LLMService 在请求上下文中使用）
# ============================================================
def resolve_active_config(user_id: Optional[int]) -> Dict[str, Any]:
    """解析某用户的活跃模型内部配置。

    user_id 为 None（后台/无请求上下文）时回退内置维塔，保证始终可用。
    """
    if user_id is None:
        return vita_config()
    # 延迟导入，避免模块加载期绑定 SessionLocal
    from backend.database.connection import SessionLocal

    db = SessionLocal()
    try:
        return UserModelService(db, user_id).get_active_config()
    finally:
        db.close()


def resolve_config_by_uid(user_id: Optional[int], config_uid: str) -> Optional[Dict[str, Any]]:
    """按 uid 解析模型内部配置，并强制属主校验。

    - 内置维塔：任何登录用户可用，user_id 为 None 也允许（后台兜底）；
    - 个人模型：必须属于该 user_id，否则返回 None（越权/不存在不区分）。
    """
    if is_builtin_uid(config_uid):
        return vita_config()
    if user_id is None:
        return None
    from backend.database.connection import SessionLocal

    db = SessionLocal()
    try:
        return UserModelService(db, user_id).get_config_raw(config_uid)
    finally:
        db.close()


def resolve_failover_configs(
    user_id: Optional[int], exclude_uid: Optional[str]
) -> List[Dict[str, Any]]:
    """解析某用户的故障转移候选（含真实 key），严格限定本人 + 维塔。"""
    if user_id is None:
        # 后台无用户上下文：仅可回退维塔
        return [vita_config()] if exclude_uid != VITA_MODEL_UID else []
    from backend.database.connection import SessionLocal

    db = SessionLocal()
    try:
        return UserModelService(db, user_id).list_failover_configs(exclude_uid)
    finally:
        db.close()
