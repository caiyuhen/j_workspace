"""
研究仪表盘服务

聚合项目维度的统计数据，生成可视化仪表盘数据：
  - 项目概览（名称、状态、专科、研究类型）
  - 资源统计（文献/方案/标书/eCRF/数据/SAP/CSR 数量）
  - 科研全流程进度（各阶段完成度 + 百分比）
  - 最近活动时间线
  - 待办事项建议
"""
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session
from sqlalchemy import func, desc

from backend.database.models import (
    Project,
    Literature,
    Paper,
    Protocol,
    Proposal,
    eCRFForm,
    ClinicalData,
    SAP,
    CSR,
    Conversation,
    ConversationMessage,
)
from backend.modules.project_management.service import get_project_service


# ============================================================
# 科研全流程阶段定义
# ============================================================
RESEARCH_STAGES = [
    {
        "id": "literature",
        "name": "文献检索",
        "description": "检索与去重相关文献",
        "icon": "search",
    },
    {
        "id": "protocol",
        "name": "方案设计",
        "description": "生成临床研究方案",
        "icon": "design",
    },
    {
        "id": "sample_size",
        "name": "样本量计算",
        "description": "估算所需样本量",
        "icon": "calculator",
    },
    {
        "id": "proposal",
        "name": "标书撰写",
        "description": "撰写课题标书",
        "icon": "document",
    },
    {
        "id": "ecrf",
        "name": "eCRF 设计",
        "description": "生成电子病例报告表",
        "icon": "form",
    },
    {
        "id": "data_collection",
        "name": "数据采集",
        "description": "临床数据录入与管理",
        "icon": "database",
    },
    {
        "id": "sap",
        "name": "统计分析",
        "description": "制定统计分析计划",
        "icon": "chart",
    },
    {
        "id": "csr",
        "name": "研究报告",
        "description": "生成临床研究报告",
        "icon": "report",
    },
]


class DashboardService:
    """研究仪表盘服务"""

    def __init__(self):
        self._project_svc = get_project_service()

    # ============================================================
    # 全局仪表盘（跨项目概览）
    # ============================================================

    @staticmethod
    def _scope(query, user_id: Optional[int]):
        """
        给项目查询附加归属过滤。
        语义与 ProjectService._scope 完全一致：user_id 为 None 表示不限制
        （管理员或内部调用）；匿名请求由上层传入哨兵负数，天然查不到任何项目。
        """
        if user_id is None:
            return query
        return query.filter(Project.user_id == user_id)

    def _visible_project_ids(self, db: Session, user_id: Optional[int]) -> Optional[List[int]]:
        """
        该用户可见的项目 id 列表。
        返回 None 表示「不限制」（管理员），返回 [] 表示「一个都看不到」。
        这两者绝不能混淆：[] 必须让所有统计归零，而 None 才是放行。
        """
        if user_id is None:
            return None
        rows = db.query(Project.id).filter(Project.user_id == user_id).all()
        return [r[0] for r in rows]

    @staticmethod
    def _count_scoped(db: Session, model, project_ids: Optional[List[int]]) -> int:
        """按可见项目范围统计某类资源的数量"""
        if project_ids is not None and not project_ids:
            return 0
        q = db.query(model)
        if project_ids is not None:
            q = q.filter(model.project_id.in_(project_ids))
        return q.count()

    def get_global_dashboard(
        self,
        db: Session,
        user_id: Optional[int] = None,
        active_key: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        生成全局仪表盘数据（跨该用户可见的所有项目）

        :param user_id: 可见范围（None = 不限制，用于管理员/内部调用）
        :param active_key: 「当前活跃项目」的读写键（登录用户一律用自身 id）
        """
        # 项目统计（按归属收敛，匿名/他人项目一律不计入）
        all_projects = self._scope(
            db.query(Project).filter(Project.status != "archived"), user_id
        ).all()
        active_projects = [p for p in all_projects if p.status == "active"]
        draft_projects = [p for p in all_projects if p.status == "draft"]

        # 资源统计的口径：只数该用户名下项目关联的资源，
        # 否则全库 count 会把别人的文献/数据/报告数量泄露出去。
        visible_ids = self._visible_project_ids(db, user_id)

        if visible_ids is not None and not visible_ids:
            papers_count = 0
        else:
            _lit_ids = db.query(Literature.id)
            if visible_ids is not None:
                _lit_ids = _lit_ids.filter(Literature.project_id.in_(visible_ids))
            papers_count = db.query(Paper).filter(Paper.literature_id.in_(_lit_ids)).count()

        # 会话已有归属列 user_id，可以按用户真实收敛：
        #   user_id 为 None → 管理员，统计全部（含历史无主会话）
        #   否则只统计自己的；历史 user_id IS NULL 的会话按「无主」不计入
        _conv_q = db.query(Conversation).filter(Conversation.is_archived == False)
        if user_id is not None:
            _conv_q = _conv_q.filter(Conversation.user_id == user_id)
        conv_count = _conv_q.count()

        global_resources = {
            "projects": len(all_projects),
            "active_projects": len(active_projects),
            "draft_projects": len(draft_projects),
            "literatures": self._count_scoped(db, Literature, visible_ids),
            "papers": papers_count,
            "protocols": self._count_scoped(db, Protocol, visible_ids),
            "proposals": self._count_scoped(db, Proposal, visible_ids),
            "ecrf_forms": self._count_scoped(db, eCRFForm, visible_ids),
            "clinical_data": self._count_scoped(db, ClinicalData, visible_ids),
            "saps": self._count_scoped(db, SAP, visible_ids),
            "csrs": self._count_scoped(db, CSR, visible_ids),
            "conversations": conv_count,
        }

        # 最近活动（取最近 10 条项目更新，同样按归属收敛）
        recent_projects = (
            self._scope(db.query(Project), user_id)
            .order_by(desc(Project.updated_at))
            .limit(10)
            .all()
        )
        recent_activity = []
        for p in recent_projects:
            recent_activity.append({
                "type": "project",
                "project_id": p.id,
                "project_name": p.name,
                "action": "updated",
                "timestamp": p.updated_at.isoformat() if p.updated_at else None,
            })

        # 当前活跃项目（活跃键按调用方口径，匿名用哨兵，不读全局旧字段）
        active_id = self._project_svc.get_active_project_id(active_key)
        active_project_detail = None
        if active_id:
            # 注意仍要带 user_id：活跃 id 可能是历史残留，指向已不属于本人的项目
            active_project_detail = self.get_project_dashboard(
                db, active_id, user_id=user_id, active_key=active_key
            )
            if active_project_detail is None:
                active_id = None

        return {
            "scope": "global",
            "generated_at": datetime.utcnow().isoformat(),
            "summary": global_resources,
            "active_project_id": active_id,
            "active_project": active_project_detail,
            "recent_activity": recent_activity,
            "projects_preview": [
                {
                    "id": p.id,
                    "name": p.name,
                    "status": p.status,
                    "specialty": p.specialty or "",
                    "study_type": p.study_type or "",
                    "is_active": (p.id == active_id),
                    "updated_at": p.updated_at.isoformat() if p.updated_at else None,
                }
                for p in recent_projects[:5]
            ],
        }

    # ============================================================
    # 项目级仪表盘（单个项目详情）
    # ============================================================

    def get_project_dashboard(
        self,
        db: Session,
        project_id: int,
        user_id: Optional[int] = None,
        active_key: Optional[int] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        生成单个项目的仪表盘数据

        :param user_id: 可见范围（None = 不限制）。越权时返回 None，
                        由上层统一转成 404，不泄露项目是否存在。
        """
        project = self._scope(
            db.query(Project).filter(Project.id == project_id), user_id
        ).first()
        if not project:
            return None

        active_id = self._project_svc.get_active_project_id(active_key)

        # 资源统计
        resources = self._count_resources(db, project_id)

        # 全流程进度
        stages = self._calculate_stages(resources)

        # 计算总进度
        completed_stages = sum(1 for s in stages if s["status"] == "done")
        in_progress_stages = sum(1 for s in stages if s["status"] == "in_progress")
        total_stages = len(stages)
        if total_stages > 0:
            progress_pct = int((completed_stages / total_stages) * 100)
        else:
            progress_pct = 0

        # 项目关联的文献列表预览
        recent_literatures = (
            db.query(Literature)
            .filter(Literature.project_id == project_id)
            .order_by(desc(Literature.created_at))
            .limit(5)
            .all()
        )

        # 最近的会话（按归属收敛：管理员看全部，普通用户只看自己的）
        _rc_q = db.query(Conversation).filter(Conversation.is_archived == False)
        if user_id is not None:
            _rc_q = _rc_q.filter(Conversation.user_id == user_id)
        recent_conversations = (
            _rc_q
            .order_by(desc(Conversation.updated_at))
            .limit(5)
            .all()
        )

        # 待办建议
        todos = self._generate_todos(stages, resources, project)

        return {
            "scope": "project",
            "project": {
                "id": project.id,
                "name": project.name,
                "description": project.description or "",
                "specialty": project.specialty or "",
                "study_type": project.study_type or "",
                "status": project.status,
                "is_active": (project.id == active_id),
                "created_at": project.created_at.isoformat() if project.created_at else None,
                "updated_at": project.updated_at.isoformat() if project.updated_at else None,
            },
            "resources": resources,
            "stages": stages,
            "progress": {
                "percentage": progress_pct,
                "completed": completed_stages,
                "in_progress": in_progress_stages,
                "pending": total_stages - completed_stages - in_progress_stages,
                "total": total_stages,
            },
            "recent_literatures": [
                {
                    "id": lit.id,
                    "title": lit.title,
                    "journal": lit.journal or "",
                    "year": lit.year,
                    "source": lit.source or "",
                    "is_duplicate": lit.is_duplicate,
                }
                for lit in recent_literatures
            ],
            "recent_conversations": [
                {
                    "id": conv.id,
                    "title": conv.title,
                    "message_count": conv.message_count,
                    "updated_at": conv.updated_at.isoformat() if conv.updated_at else None,
                }
                for conv in recent_conversations
            ],
            "todos": todos,
        }

    # ============================================================
    # 内部辅助方法
    # ============================================================

    def _count_resources(self, db: Session, project_id: int) -> Dict[str, int]:
        """统计项目关联的各类资源数量"""
        return {
            "literatures": db.query(Literature).filter(Literature.project_id == project_id).count(),
            "papers": db.query(Paper).filter(Paper.literature_id.in_(
                db.query(Literature.id).filter(Literature.project_id == project_id)
            )).count(),
            "protocols": db.query(Protocol).filter(Protocol.project_id == project_id).count(),
            "proposals": db.query(Proposal).filter(Proposal.project_id == project_id).count(),
            "ecrf_forms": db.query(eCRFForm).filter(eCRFForm.project_id == project_id).count(),
            "clinical_data": db.query(ClinicalData).filter(ClinicalData.project_id == project_id).count(),
            "saps": db.query(SAP).filter(SAP.project_id == project_id).count(),
            "csrs": db.query(CSR).filter(CSR.project_id == project_id).count(),
        }

    def _calculate_stages(self, resources: Dict[str, int]) -> List[Dict[str, Any]]:
        """
        根据资源数量计算各阶段的完成状态
        状态：pending（未开始）、in_progress（进行中）、done（已完成）
        """
        stage_map = {
            "literature": resources.get("literatures", 0),
            "protocol": resources.get("protocols", 0),
            "sample_size": 0,  # 样本量计算无持久化存储，暂不统计
            "proposal": resources.get("proposals", 0),
            "ecrf": resources.get("ecrf_forms", 0),
            "data_collection": resources.get("clinical_data", 0),
            "sap": resources.get("saps", 0),
            "csr": resources.get("csrs", 0),
        }

        stages = []
        for stage_def in RESEARCH_STAGES:
            sid = stage_def["id"]
            count = stage_map.get(sid, 0)

            if count > 0:
                status = "done"
            elif sid == "sample_size":
                # 样本量计算无法从资源数量判断，标记为 pending
                status = "pending"
            else:
                status = "pending"

            # 如果前一个阶段已完成但当前未完成，标记为 in_progress
            if status == "pending" and stages:
                prev_done = stages[-1]["status"] == "done"
                if prev_done:
                    status = "in_progress"

            stages.append({
                "id": sid,
                "name": stage_def["name"],
                "description": stage_def["description"],
                "icon": stage_def["icon"],
                "status": status,
                "count": count,
            })

        return stages

    def _generate_todos(
        self,
        stages: List[Dict[str, Any]],
        resources: Dict[str, int],
        project: Project,
    ) -> List[Dict[str, Any]]:
        """根据当前进度生成待办建议"""
        todos = []

        for stage in stages:
            if stage["status"] == "pending":
                todos.append({
                    "priority": "high" if len(todos) < 2 else "medium",
                    "stage": stage["id"],
                    "title": f"完成{stage['name']}",
                    "description": stage["description"],
                    "suggestion": f"在对话中输入与{stage['name']}相关的问题即可开始，例如「帮我{stage['description']}」",
                })
            elif stage["status"] == "in_progress":
                todos.append({
                    "priority": "high",
                    "stage": stage["id"],
                    "title": f"继续{stage['name']}",
                    "description": f"当前{stage['name']}进行中，已有 {stage['count']} 条记录",
                    "suggestion": f"继续完善{stage['name']}相关内容",
                })

        # 如果所有阶段都完成了
        if not todos:
            todos.append({
                "priority": "low",
                "stage": "complete",
                "title": "科研全流程已完成",
                "description": "所有阶段均已完成，可以考虑归档项目或开始新的研究",
                "suggestion": "在对话中输入「归档项目」来归档当前项目",
            })

        return todos[:5]  # 最多返回 5 条


# 单例
_dashboard_service: Optional[DashboardService] = None


def get_dashboard_service() -> DashboardService:
    global _dashboard_service
    if _dashboard_service is None:
        _dashboard_service = DashboardService()
    return _dashboard_service
