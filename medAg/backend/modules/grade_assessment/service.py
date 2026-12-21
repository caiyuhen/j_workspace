"""
GRADE 证据评价服务

基于 GRADE (Grading of Recommendations Assessment, Development and Evaluation) 系统
对研究证据进行系统评价：

  降级因素（RCT 起始为 high，观察性研究起始为 low）:
    1. 偏倚风险 (Risk of Bias)
    2. 不一致性 (Inconsistency)
    3. 间接性 (Indirectness)
    4. 不精确性 (Imprecision)
    5. 发表偏倚 (Publication Bias)

  升级因素（仅观察性研究适用）:
    1. 大效应量 (Large Effect)
    2. 剂量反应关系 (Dose Response)
    3. 残余混杂因素 (Plausible Confounding)

  证据等级:
    High (4) → Moderate (3) → Low (2) → Very Low (1)
"""
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session
from sqlalchemy import desc

from backend.database.models import GradeAssessment, Paper, Project


# ============================================================
# GRADE 常量定义
# ============================================================

DOWNGRADE_FACTORS = [
    {
        "id": "risk_of_bias",
        "name": "偏倚风险",
        "name_en": "Risk of Bias",
        "levels": {"none": 0, "serious": 1, "very_serious": 2},
        "labels": {"none": "无严重问题", "serious": "严重", "very_serious": "非常严重"},
    },
    {
        "id": "inconsistency",
        "name": "不一致性",
        "name_en": "Inconsistency",
        "levels": {"none": 0, "serious": 1, "very_serious": 2},
        "labels": {"none": "无严重问题", "serious": "严重", "very_serious": "非常严重"},
    },
    {
        "id": "indirectness",
        "name": "间接性",
        "name_en": "Indirectness",
        "levels": {"none": 0, "serious": 1, "very_serious": 2},
        "labels": {"none": "无严重问题", "serious": "严重", "very_serious": "非常严重"},
    },
    {
        "id": "imprecision",
        "name": "不精确性",
        "name_en": "Imprecision",
        "levels": {"none": 0, "serious": 1, "very_serious": 2},
        "labels": {"none": "无严重问题", "serious": "严重", "very_serious": "非常严重"},
    },
    {
        "id": "publication_bias",
        "name": "发表偏倚",
        "name_en": "Publication Bias",
        "levels": {"none": 0, "serious": 1, "very_serious": 2},
        "labels": {"none": "无严重问题", "serious": "严重", "very_serious": "非常严重"},
    },
]

UPGRADE_FACTORS = [
    {
        "id": "large_effect",
        "name": "大效应量",
        "name_en": "Large Effect",
        "description": "效应量 RR > 2 或 RR < 0.5 记 +1；RR > 5 或 RR < 0.2 记 +2",
    },
    {
        "id": "dose_response",
        "name": "剂量反应关系",
        "name_en": "Dose Response",
        "description": "存在剂量反应梯度",
    },
    {
        "id": "plausible_confounding",
        "name": "残余混杂因素",
        "name_en": "Plausible Confounding",
        "description": "残余混杂会低估真实效应",
    },
]

QUALITY_LEVELS = {
    4: {"level": "high", "label": "高", "label_en": "High", "color": "green",
        "description": "进一步研究不太可能改变对效应估计的信心"},
    3: {"level": "moderate", "label": "中", "label_en": "Moderate", "color": "yellow",
        "description": "进一步研究可能对效应估计有重要影响，可能改变信心"},
    2: {"level": "low", "label": "低", "label_en": "Low", "color": "orange",
        "description": "进一步研究很可能对效应估计有重要影响，很可能改变信心"},
    1: {"level": "very_low", "label": "极低", "label_en": "Very Low", "color": "red",
        "description": "对效应估计的任何估计都不确定"},
    # 得分为 0 时同样映射为「极低」：五级降级全部 serious 时理论下限为 0，
    # 不能再被钳到 1 而给出偏高等级。
    0: {"level": "very_low", "label": "极低", "label_en": "Very Low", "color": "red",
        "description": "对效应估计的任何估计都不确定"},
}

# GRADE 证据概要表 (Summary of Findings) 列定义
SOF_COLUMNS = [
    "outcome",          # 结局指标
    "n_participants",   # 参与者数量
    "quality_level",    # 证据等级
    "effect_estimate",  # 效应估计
    "importance",       # 结局重要性 (critical/important/not_important)
]


class GradeService:
    """GRADE 证据评价服务"""

    # ============================================================
    # 证据等级计算
    # ============================================================

    def calculate_quality(
        self,
        study_type: str = "RCT",
        risk_of_bias: str = "none",
        inconsistency: str = "none",
        indirectness: str = "none",
        imprecision: str = "none",
        publication_bias: str = "none",
        large_effect: bool = False,
        dose_response: bool = False,
        plausible_confounding: bool = False,
        large_effect_rr: Optional[float] = None,
    ) -> Dict[str, Any]:
        """
        根据 GRADE 因素计算最终证据等级
        :param study_type: RCT 或 observational
        :param large_effect_rr: 大效应量对应的效应量点估计（如 RR/HR），
            提供且 >5 或 <0.2 时按 GRADE 记 +2 级（极强效应），否则 +1 级；
            未提供时保守按 +1 级处理。
        :return: {"score": int, "level": str, "label": str, "factors": [...]}
        """
        # 起始分: RCT = 4 (high), 观察性研究 = 2 (low)
        if study_type.lower() in ("rct", "randomized"):
            score = 4
            study_category = "RCT"
        else:
            score = 2
            study_category = "observational"

        factors_detail = []

        # 应用降级因素
        for factor_def in DOWNGRADE_FACTORS:
            fid = factor_def["id"]
            level_val = locals().get(fid, "none")
            deduction = factor_def["levels"].get(level_val, 0)
            score -= deduction
            factors_detail.append({
                "id": fid,
                "name": factor_def["name"],
                "name_en": factor_def["name_en"],
                "level": level_val,
                "label": factor_def["labels"].get(level_val, ""),
                "deduction": deduction,
                "type": "downgrade",
            })

        # 应用升级因素（仅观察性研究）
        upgrade_applied = []
        if study_category == "observational":
            for factor_def in UPGRADE_FACTORS:
                fid = factor_def["id"]
                is_applied = locals().get(fid, False)
                if is_applied:
                    # GRADE：大效应量分两级——RR 2~5（或 0.5~0.2）记 +1，
                    # RR > 5 或 < 0.2（近乎排除混杂所致）记 +2。仅当调用方
                    # 给出效应量点估计时才判定 +2，否则保守按 +1 处理。
                    delta = 1
                    if (fid == "large_effect" and large_effect_rr is not None):
                        try:
                            rr = float(large_effect_rr)
                        except (TypeError, ValueError):
                            rr = None
                        if rr is not None and rr > 0 and (rr > 5.0 or rr < 0.2):
                            delta = 2
                    score += delta
                    upgrade_applied.append({
                        "id": fid,
                        "name": factor_def["name"],
                        "name_en": factor_def["name_en"],
                        "description": factor_def["description"],
                        "delta": delta,
                    })

        # 确保得分在 0-4 范围内：下限 0（五级降级全 serious 时），上限 4（升级不得突破顶级）
        score = max(0, min(4, score))

        quality_info = QUALITY_LEVELS.get(score, QUALITY_LEVELS[0])

        return {
            "score": score,
            "level": quality_info["level"],
            "label": quality_info["label"],
            "label_en": quality_info["label_en"],
            "color": quality_info["color"],
            "description": quality_info["description"],
            "study_category": study_category,
            "factors": factors_detail,
            "upgrades": upgrade_applied,
        }

    # ============================================================
    # CRUD 操作
    # ============================================================

    def _scope(self, query, user_id: Optional[int]):
        """按归属收敛查询范围

        user_id 为 None → 不过滤（管理员/内部调用）；
        否则只放行该用户名下的记录。加列之前的历史数据 user_id 为 NULL，
        按「无主」处理，普通用户看不到。
        """
        if user_id is None:
            return query
        return query.filter(GradeAssessment.user_id == user_id)

    def create_assessment(self, db: Session, data: Dict[str, Any],
                          user_id: Optional[int] = None) -> Dict[str, Any]:
        """创建 GRADE 评价记录"""
        # 计算证据等级
        calc = self.calculate_quality(
            study_type=data.get("study_type", "RCT"),
            risk_of_bias=data.get("risk_of_bias", "none"),
            inconsistency=data.get("inconsistency", "none"),
            indirectness=data.get("indirectness", "none"),
            imprecision=data.get("imprecision", "none"),
            publication_bias=data.get("publication_bias", "none"),
            large_effect=data.get("large_effect", False),
            dose_response=data.get("dose_response", False),
            plausible_confounding=data.get("plausible_confounding", False),
            large_effect_rr=data.get("large_effect_rr"),
        )

        # 把大效应量点估计随 meta 一并落库，供后续重算/序列化时复现 +2 判定，
        # 避免「创建时 +2、再次计算回落 +1」的口径不一致。
        meta = dict(data.get("meta") or {})
        if data.get("large_effect_rr") is not None:
            meta["large_effect_rr"] = data.get("large_effect_rr")

        assessment = GradeAssessment(
            user_id=user_id,
            project_id=data.get("project_id"),
            paper_id=data.get("paper_id"),
            title=data.get("title", data.get("outcome", "未命名评价")),
            outcome=data.get("outcome"),
            study_type=data.get("study_type", "RCT"),
            risk_of_bias=data.get("risk_of_bias", "none"),
            inconsistency=data.get("inconsistency", "none"),
            indirectness=data.get("indirectness", "none"),
            imprecision=data.get("imprecision", "none"),
            publication_bias=data.get("publication_bias", "none"),
            large_effect=data.get("large_effect", False),
            dose_response=data.get("dose_response", False),
            plausible_confounding=data.get("plausible_confounding", False),
            quality_level=calc["level"],
            quality_score=calc["score"],
            effect_estimate=data.get("effect_estimate"),
            confidence_interval=data.get("confidence_interval"),
            notes=data.get("notes"),
            meta=meta or None,
        )
        db.add(assessment)
        db.commit()
        db.refresh(assessment)
        return self._serialize(assessment, calc)

    def list_assessments(
        self, db: Session, project_id: Optional[int] = None, paper_id: Optional[int] = None,
        user_id: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """列出 GRADE 评价记录"""
        query = self._scope(db.query(GradeAssessment), user_id)
        if project_id:
            query = query.filter(GradeAssessment.project_id == project_id)
        if paper_id:
            query = query.filter(GradeAssessment.paper_id == paper_id)
        results = query.order_by(desc(GradeAssessment.updated_at)).all()
        return [self._serialize(a) for a in results]

    def get_assessment(self, db: Session, assessment_id: int,
                       user_id: Optional[int] = None) -> Optional[Dict[str, Any]]:
        """获取单条 GRADE 评价"""
        a = self._scope(
            db.query(GradeAssessment).filter(GradeAssessment.id == assessment_id), user_id
        ).first()
        if not a:
            return None
        return self._serialize(a)

    def update_assessment(self, db: Session, assessment_id: int, updates: Dict[str, Any],
                          user_id: Optional[int] = None) -> Optional[Dict[str, Any]]:
        """更新 GRADE 评价"""
        a = self._scope(
            db.query(GradeAssessment).filter(GradeAssessment.id == assessment_id), user_id
        ).first()
        if not a:
            return None

        # 可更新字段
        updatable = [
            "title", "outcome", "study_type", "risk_of_bias", "inconsistency",
            "indirectness", "imprecision", "publication_bias",
            "large_effect", "dose_response", "plausible_confounding",
            "effect_estimate", "confidence_interval", "notes", "meta",
        ]
        for field in updatable:
            if field in updates:
                setattr(a, field, updates[field])

        # 重新计算证据等级
        calc = self.calculate_quality(
            study_type=a.study_type or "RCT",
            risk_of_bias=a.risk_of_bias,
            inconsistency=a.inconsistency,
            indirectness=a.indirectness,
            imprecision=a.imprecision,
            publication_bias=a.publication_bias,
            large_effect=a.large_effect,
            dose_response=a.dose_response,
            plausible_confounding=a.plausible_confounding,
            large_effect_rr=(a.meta or {}).get("large_effect_rr"),
        )
        a.quality_level = calc["level"]
        a.quality_score = calc["score"]

        db.commit()
        db.refresh(a)
        return self._serialize(a, calc)

    def delete_assessment(self, db: Session, assessment_id: int,
                          user_id: Optional[int] = None) -> bool:
        """删除 GRADE 评价"""
        a = self._scope(
            db.query(GradeAssessment).filter(GradeAssessment.id == assessment_id), user_id
        ).first()
        if not a:
            return False
        db.delete(a)
        db.commit()
        return True

    # ============================================================
    # 证据概要表 (Summary of Findings)
    # ============================================================

    def generate_sof_table(self, db: Session, project_id: Optional[int] = None,
                           user_id: Optional[int] = None) -> Dict[str, Any]:
        """
        生成 GRADE 证据概要表 (Summary of Findings Table)
        """
        assessments = self.list_assessments(db, project_id=project_id, user_id=user_id)

        # 按结局指标分组
        sof_rows = []
        for a in assessments:
            calc = self.calculate_quality(
                study_type=a.get("study_type", "RCT"),
                risk_of_bias=a.get("risk_of_bias", "none"),
                inconsistency=a.get("inconsistency", "none"),
                indirectness=a.get("indirectness", "none"),
                imprecision=a.get("imprecision", "none"),
                publication_bias=a.get("publication_bias", "none"),
                large_effect=a.get("large_effect", False),
                dose_response=a.get("dose_response", False),
                plausible_confounding=a.get("plausible_confounding", False),
            )
            sof_rows.append({
                "assessment_id": a["id"],
                "outcome": a.get("outcome") or a.get("title", ""),
                "study_type": a.get("study_type", ""),
                "quality_level": calc["level"],
                "quality_label": calc["label"],
                "quality_label_en": calc["label_en"],
                "quality_color": calc["color"],
                "quality_score": calc["score"],
                "effect_estimate": a.get("effect_estimate", ""),
                "confidence_interval": a.get("confidence_interval", ""),
                "factors": calc["factors"],
                "upgrades": calc["upgrades"],
            })

        # 统计汇总
        summary = {
            "total": len(sof_rows),
            "high": sum(1 for r in sof_rows if r["quality_level"] == "high"),
            "moderate": sum(1 for r in sof_rows if r["quality_level"] == "moderate"),
            "low": sum(1 for r in sof_rows if r["quality_level"] == "low"),
            "very_low": sum(1 for r in sof_rows if r["quality_level"] == "very_low"),
        }

        return {
            "title": "GRADE 证据概要表 (Summary of Findings)",
            "rows": sof_rows,
            "summary": summary,
            "column_defs": SOF_COLUMNS,
        }

    # ============================================================
    # LLM 辅助评价
    # ============================================================

    async def assess_with_llm(
        self,
        paper_info: Dict[str, Any],
        outcome: str,
        llm_service=None,
    ) -> Dict[str, Any]:
        """
        使用 LLM 根据论文信息自动评估 GRADE 因素
        """
        # 构建 LLM 提示
        system_prompt = (
            "你是 GRADE 证据评价专家。根据提供的论文信息，评估以下 5 个降级因素和 3 个升级因素。\n"
            "每个降级因素可选: none(无严重问题) / serious(严重) / very_serious(非常严重)。\n"
            "每个升级因素为布尔值: true/false。\n"
            "请以 JSON 格式返回，包含以下字段:\n"
            '{\n'
            '  "risk_of_bias": "none|serious|very_serious",\n'
            '  "inconsistency": "none|serious|very_serious",\n'
            '  "indirectness": "none|serious|very_serious",\n'
            '  "imprecision": "none|serious|very_serious",\n'
            '  "publication_bias": "none|serious|very_serious",\n'
            '  "large_effect": true|false,\n'
            '  "dose_response": true|false,\n'
            '  "plausible_confounding": true|false,\n'
            '  "effect_estimate": "效应量描述",\n'
            '  "confidence_interval": "95% CI: ...",\n'
            '  "reasoning": "评估理由"\n'
            "}\n"
            "只返回 JSON，不要其他文字。"
        )

        user_prompt = (
            f"论文标题: {paper_info.get('title', '')}\n"
            f"研究设计: {paper_info.get('study_design', '')}\n"
            f"研究对象: {paper_info.get('population', '')}\n"
            f"干预措施: {paper_info.get('intervention', '')}\n"
            f"结局指标: {outcome}\n"
            f"结论: {paper_info.get('conclusions', '')}\n"
            f"摘要: {paper_info.get('summary', '')}\n"
        )

        if llm_service and llm_service.is_available():
            try:
                import json
                reply = await llm_service.ask(user_prompt, system_prompt=system_prompt)
                # 尝试解析 JSON
                reply = reply.strip()
                if reply.startswith("```"):
                    reply = reply.split("\n", 1)[1] if "\n" in reply else reply[3:]
                if reply.endswith("```"):
                    reply = reply.rsplit("```", 1)[0]
                reply = reply.strip()
                if reply.startswith("{"):
                    result = json.loads(reply)
                    result["llm_assessed"] = True
                    return result
            except Exception:
                pass

        # LLM 不可用时返回默认模板
        return {
            "risk_of_bias": "serious",
            "inconsistency": "none",
            "indirectness": "none",
            "imprecision": "serious",
            "publication_bias": "none",
            "large_effect": False,
            "dose_response": False,
            "plausible_confounding": False,
            "effect_estimate": "",
            "confidence_interval": "",
            "reasoning": "LLM 不可用，使用默认评估模板，请人工核实。",
            "llm_assessed": False,
        }

    # ============================================================
    # 序列化
    # ============================================================

    def _serialize(self, a: GradeAssessment, calc: Optional[Dict] = None) -> Dict[str, Any]:
        """将 ORM 对象序列化为字典"""
        if calc is None:
            calc = self.calculate_quality(
                study_type=a.study_type or "RCT",
                risk_of_bias=a.risk_of_bias,
                inconsistency=a.inconsistency,
                indirectness=a.indirectness,
                imprecision=a.imprecision,
                publication_bias=a.publication_bias,
                large_effect=a.large_effect,
                dose_response=a.dose_response,
                plausible_confounding=a.plausible_confounding,
                large_effect_rr=(a.meta or {}).get("large_effect_rr"),
            )

        data = {
            "id": a.id,
            "project_id": a.project_id,
            "paper_id": a.paper_id,
            "title": a.title,
            "outcome": a.outcome or "",
            "study_type": a.study_type or "",
            "risk_of_bias": a.risk_of_bias,
            "inconsistency": a.inconsistency,
            "indirectness": a.indirectness,
            "imprecision": a.imprecision,
            "publication_bias": a.publication_bias,
            "large_effect": a.large_effect,
            "large_effect_rr": (a.meta or {}).get("large_effect_rr"),
            "dose_response": a.dose_response,
            "plausible_confounding": a.plausible_confounding,
            "quality_level": a.quality_level,
            "quality_score": a.quality_score,
            "quality_label": calc["label"],
            "quality_label_en": calc["label_en"],
            "quality_color": calc["color"],
            "quality_description": calc["description"],
            "effect_estimate": a.effect_estimate or "",
            "confidence_interval": a.confidence_interval or "",
            "notes": a.notes or "",
            "created_at": a.created_at.isoformat() if a.created_at else None,
            "updated_at": a.updated_at.isoformat() if a.updated_at else None,
        }
        return data

    # ============================================================
    # GRADE 因素定义（供前端展示）
    # ============================================================

    def get_factor_definitions(self) -> Dict[str, Any]:
        """返回 GRADE 因素定义（供前端渲染表单）"""
        return {
            "downgrade_factors": DOWNGRADE_FACTORS,
            "upgrade_factors": UPGRADE_FACTORS,
            "quality_levels": {str(k): v for k, v in QUALITY_LEVELS.items()},
        }


# 单例
_grade_service: Optional[GradeService] = None


def get_grade_service() -> GradeService:
    global _grade_service
    if _grade_service is None:
        _grade_service = GradeService()
    return _grade_service
