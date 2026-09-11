"""
项目管理服务

提供科研项目的完整生命周期管理：
  - 创建 / 列表 / 详情 / 更新 / 删除
  - 项目关联资源统计（文献、方案、标书、eCRF、数据、SAP、CSR）
  - 当前活跃项目记忆（持久化到 settings.json）
"""
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from backend.database.models import (
    Project,
    Literature,
    Protocol,
    Proposal,
    eCRFForm,
    ClinicalData,
    SAP,
    CSR,
    Conversation,
    GradeAssessment,
    MetaAnalysis,
    ChatHistory,
    Note,
)
from backend.config import settings


class ProjectService:
    """项目管理服务"""

    # 项目状态枚举
    VALID_STATUSES = ["draft", "active", "archived"]

    def __init__(self):
        self._data_dir = Path(settings.DATA_DIR)
        self._state_file = self._data_dir / "project_state.json"

    # ============================================================
    # 当前活跃项目（持久化到文件）
    # ============================================================

    def _load_state(self) -> Dict[str, Any]:
        """加载项目状态文件"""
        try:
            if self._state_file.exists():
                with open(self._state_file, "r", encoding="utf-8") as f:
                    return json.load(f)
        except Exception:
            pass
        return {"active_project_id": None}

    def _save_state(self, state: Dict[str, Any]):
        """保存项目状态文件"""
        self._data_dir.mkdir(parents=True, exist_ok=True)
        with open(self._state_file, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)

    def get_active_project_id(self, user_id: Optional[int] = None) -> Optional[int]:
        """
        获取当前活跃项目 ID。

        多用户场景下活跃项目必须按用户隔离，否则 A 切换项目会影响 B。
        状态文件结构：
            {"active_project_id": 1,            # 旧格式，未登录/兼容时使用
             "by_user": {"3": 7, "4": 9}}       # 新格式，键为 user_id 字符串
        """
        state = self._load_state()
        if user_id is None:
            return state.get("active_project_id")
        by_user = state.get("by_user") or {}
        pid = by_user.get(str(user_id))
        if pid is None:
            # 首次使用的用户：不继承全局旧值，避免看到别人的项目
            return None
        return pid

    def set_active_project(self, project_id: Optional[int], user_id: Optional[int] = None):
        """设置当前活跃项目（按用户隔离）"""
        state = self._load_state()
        if user_id is None:
            state["active_project_id"] = project_id
        else:
            by_user = state.get("by_user")
            if not isinstance(by_user, dict):
                by_user = {}
            by_user[str(user_id)] = project_id
            state["by_user"] = by_user
        self._save_state(state)

    # ============================================================
    # CRUD
    # ============================================================

    @staticmethod
    def _scope(query, user_id: Optional[int]):
        """给查询附加归属过滤。user_id 为 None 表示不限制（管理员或兼容模式）"""
        if user_id is None:
            return query
        return query.filter(Project.user_id == user_id)

    def list_projects(
        self,
        db: Session,
        include_archived: bool = False,
        user_id: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """列出项目（user_id 非空时只返回该用户的项目）"""
        query = self._scope(db.query(Project), user_id)
        if not include_archived:
            query = query.filter(Project.status != "archived")
        projects = query.order_by(Project.updated_at.desc()).all()
        active_id = self.get_active_project_id(user_id)
        return [self._serialize_project(p, active_id, db) for p in projects]

    def get_project(
        self,
        db: Session,
        project_id: int,
        user_id: Optional[int] = None,
    ) -> Optional[Dict[str, Any]]:
        """获取单个项目详情（含关联资源统计）。越权访问按“不存在”处理"""
        p = self._scope(db.query(Project).filter(Project.id == project_id), user_id).first()
        if not p:
            return None
        active_id = self.get_active_project_id(user_id)
        return self._serialize_project(p, active_id, db, detailed=True)

    def can_access(self, db: Session, project_id: int, user_id: Optional[int] = None) -> bool:
        """判断某用户是否可访问指定项目（供其他模块的端点做归属校验）"""
        if user_id is None:
            return True
        return (
            db.query(Project.id)
            .filter(Project.id == project_id, Project.user_id == user_id)
            .first()
            is not None
        )

    def claim_orphan_projects(self, db: Session, user_id: int) -> int:
        """
        把历史遗留的无主项目（user_id 为 NULL）划归指定用户。

        本系统早期没有登录体系，projects.user_id 允许为空；引入隔离后
        这些项目会对所有人不可见，故在初始化管理员时一次性认领。
        """
        count = (
            db.query(Project)
            .filter(Project.user_id.is_(None))
            .update({Project.user_id: user_id}, synchronize_session=False)
        )
        if count:
            db.commit()
        return int(count or 0)

    def create_project(
        self,
        db: Session,
        name: str,
        description: str = "",
        specialty: str = "",
        study_type: str = "",
        user_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """创建新项目（user_id 写入归属，实现用户间隔离）"""
        p = Project(
            name=name.strip()[:255],
            description=description.strip() if description else None,
            specialty=specialty.strip() if specialty else None,
            study_type=study_type.strip() if study_type else None,
            status="draft",
            user_id=user_id,
        )
        db.add(p)
        db.commit()
        db.refresh(p)
        # 自动设为活跃项目
        self.set_active_project(p.id, user_id)
        active_id = self.get_active_project_id(user_id)
        return self._serialize_project(p, active_id, db)

    def update_project(
        self,
        db: Session,
        project_id: int,
        updates: Dict[str, Any],
        user_id: Optional[int] = None,
    ) -> Optional[Dict[str, Any]]:
        """更新项目信息（越权时返回 None）"""
        p = self._scope(db.query(Project).filter(Project.id == project_id), user_id).first()
        if not p:
            return None

        if "name" in updates and updates["name"]:
            p.name = updates["name"].strip()[:255]
        if "description" in updates:
            p.description = updates["description"].strip() if updates["description"] else None
        if "specialty" in updates:
            p.specialty = updates["specialty"].strip() if updates["specialty"] else None
        if "study_type" in updates:
            p.study_type = updates["study_type"].strip() if updates["study_type"] else None
        if "status" in updates and updates["status"] in self.VALID_STATUSES:
            p.status = updates["status"]
        if "meta" in updates:
            p.meta = updates["meta"]

        db.commit()
        db.refresh(p)
        active_id = self.get_active_project_id(user_id)
        return self._serialize_project(p, active_id, db)

    def delete_project(self, db: Session, project_id: int, user_id: Optional[int] = None) -> bool:
        """删除项目（级联删除关联资源）

        注意：SQLite 默认不启用外键约束（PRAGMA foreign_keys = 0），
        因此模型上声明的 ondelete 规则在数据库层不会自动生效；
        而 Project 的 ORM relationship 仅覆盖 literatures / protocols /
        proposals / ecrf_forms / clinical_data / saps / csrs 七类资源。
        以下四张表带 project_id 但未纳入 ORM 级联，需在此显式处理，
        否则删除项目后会留下孤儿数据。
        """
        p = self._scope(db.query(Project).filter(Project.id == project_id), user_id).first()
        if not p:
            return False

        # 声明为 ondelete="CASCADE" 的未级联表：随项目一并删除
        for model in (GradeAssessment, MetaAnalysis, ChatHistory):
            db.query(model).filter(model.project_id == project_id).delete(
                synchronize_session=False
            )
        # Note 声明为 ondelete="SET NULL"：仅解除关联，保留笔记本体
        db.query(Note).filter(Note.project_id == project_id).update(
            {Note.project_id: None}, synchronize_session=False
        )

        db.delete(p)
        db.commit()
        # 如果删除的是活跃项目，清除活跃状态
        if self.get_active_project_id(user_id) == project_id:
            self.set_active_project(None, user_id)
        return True

    # ============================================================
    # 序列化 & 资源统计
    # ============================================================

    def _serialize_project(
        self,
        p: Project,
        active_id: Optional[int],
        db: Session,
        detailed: bool = False,
    ) -> Dict[str, Any]:
        """将 ORM 对象序列化为字典"""
        data = {
            "id": p.id,
            "name": p.name,
            "description": p.description or "",
            "specialty": p.specialty or "",
            "study_type": p.study_type or "",
            "status": p.status,
            "is_active": (active_id == p.id),
            "created_at": p.created_at.isoformat() if p.created_at else None,
            "updated_at": p.updated_at.isoformat() if p.updated_at else None,
        }

        if detailed:
            # 关联资源统计
            data["resources"] = self._count_resources(db, p.id)
            # 关联的会话
            convs = (
                db.query(Conversation)
                .filter(Conversation.is_archived == False)
                .order_by(Conversation.updated_at.desc())
                .limit(10)
                .all()
            )
            data["conversations"] = [
                {
                    "id": c.id,
                    "title": c.title,
                    "message_count": c.message_count,
                    "updated_at": c.updated_at.isoformat() if c.updated_at else None,
                }
                for c in convs
            ]
        return data

    def _count_resources(self, db: Session, project_id: int) -> Dict[str, int]:
        """统计项目关联的各类资源数量"""
        return {
            "literatures": db.query(Literature).filter(Literature.project_id == project_id).count(),
            "protocols": db.query(Protocol).filter(Protocol.project_id == project_id).count(),
            "proposals": db.query(Proposal).filter(Proposal.project_id == project_id).count(),
            "ecrf_forms": db.query(eCRFForm).filter(eCRFForm.project_id == project_id).count(),
            "clinical_data": db.query(ClinicalData).filter(ClinicalData.project_id == project_id).count(),
            "saps": db.query(SAP).filter(SAP.project_id == project_id).count(),
            "csrs": db.query(CSR).filter(CSR.project_id == project_id).count(),
        }


# 单例
_project_service: Optional[ProjectService] = None


def get_project_service() -> ProjectService:
    global _project_service
    if _project_service is None:
        _project_service = ProjectService()
    return _project_service
