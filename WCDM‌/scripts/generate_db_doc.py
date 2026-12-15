"""
基于 SQLAlchemy inspect 元数据自动生成《数据库说明》Markdown 文档。

不手抄列类型：列名/类型/可空/主键/外键默认值均来自数据库实时元数据；
表用途、字段中文释义、枚举取值通过本文件内的字典补充（业务语义无法从库结构推断）。

用法（项目根目录、conda 环境）：
  python scripts/generate_db_doc.py
  python scripts/generate_db_doc.py --out docfile/数据库说明.md
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime

from sqlalchemy import inspect

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.db.connection import engine

DEFAULT_OUT = "docfile/数据库说明.md"

# ---------------------------------------------------------- 业务分组与表用途
TABLE_GROUPS: list[tuple[str, list[tuple[str, str]]]] = [
    ("一、核心业务域（患者 / 计划 / 任务 / 修订）", [
        ("patient", "患者主档，OOH 业务号唯一，承载基础信息与疾病标签。"),
        ("health_plan", "健康管理计划主表，含计划正文 JSONB、状态、版本及多个结构化区块。"),
        ("task", "管理任务（计划拆解出的可执行项），按周期 period_key 落地；无独立版本列，版本依附所属计划。"),
        ("plan_revision", "医生对计划的编辑修订，保留结构化修改、字段级 diff 与发布时完整快照。"),
    ]),
    ("二、计划结构化子表（均以 plan_id 关联 health_plan）", [
        ("plan_goal", "计划目标（短/中/长期），区分行为型/可测量/筛查型。"),
        ("plan_goal_target", "目标下的量化指标（指标、运算符、目标值、单位），关联 plan_goal。"),
        ("plan_baseline_metric", "计划基线指标（入组时各项测量值与参考范围，含血压收缩/舒张压）。"),
        ("plan_diagnosis", "计划关联诊断（疾病名称与详情）。"),
        ("plan_exercise", "计划运动处方（模块/类型/时机/频率/时长/拆分方式）。"),
        ("plan_lifestyle", "计划生活方式评估发现与问题（按 category 分类）。"),
        ("plan_nutrition_rule", "计划营养规则（条目/规则/运算符/阈值/单位）。"),
        ("plan_predictive_intervention", "预测性干预措施（类型 + 处置动作）。"),
    ]),
    ("三、会话与消息", [
        ("conversation", "患者与 Agent 的会话。"),
        ("message", "会话内消息（user/assistant/tool/system），可携带工具调用与 RAG 元数据。"),
    ]),
    ("四、评估 / 附件 / 审计 / 模板 / 完成记录", [
        ("assessment", "周期性健康评估（多维度评分、总分、分级），可关联计划。"),
        ("attachment", "患者上传附件及 RAG 索引状态（知识库命名空间、索引任务号）。"),
        ("audit_log", "Hook+Loop 编排过程审计日志（身份守卫/校验/重试等）。"),
        ("prompt_template", "提示词模板（场景、变量、版本、启用状态）。"),
        ("task_completion", "任务完成记录（完成时间、数值、反馈），关联 task。"),
    ]),
    ("五、量表模块（标准量表库 / 绑定 / 提交）", [
        ("scale_definition", "标准量表库定义（编码、版本、维度、题目与计分 schema）。"),
        ("scale_binding", "主任务与量表的必填绑定，量表完成是主任务 DONE 的前置。"),
        ("scale_submission", "量表作答提交（草稿/提交），与 binding 一对一。"),
    ]),
    ("六、医生端（账号 / 计划授权 / 修订）", [
        ("doctor", "医生账号（演示期以身份切换代替登录，无密码）。"),
        ("plan_doctor", "计划与医生的负责/授权关系（OWNER/AUTHORIZED）。"),
        ("plan_revision", "（同核心域）医生计划修订记录。"),
    ]),
    ("七、迁移版本（无 ORM 映射）", [
        ("alembic_version", "Alembic 数据库迁移版本号，仅记录当前库版本，不做 ORM 映射。"),
    ]),
]

# ---------------------------------------------------------- 字段中文释义（按表）
COLUMN_DOC: dict[str, dict[str, str]] = {
    "patient": {
        "id": "内部主键",
        "ooh_patient_id": "OOH 院外平台患者业务号（唯一）",
        "phone": "手机号",
        "open_id": "第三方/open_id 标识",
        "name": "姓名",
        "diseases": "疾病标签（JSONB）",
        "created_at": "创建时间",
        "updated_at": "更新时间",
    },
    "health_plan": {
        "id": "内部主键",
        "patient_id": "所属患者 ID（外键 patient.id）",
        "ooh_patient_id": "OOH 患者业务号（冗余便于对接）",
        "studio_id": "健康管理工作室 ID",
        "title": "计划标题",
        "status": "计划状态：DRAFT/CONFIRMED/ACTIVE/ARCHIVED",
        "confirmation": "患者确认状态：PENDING/CONFIRMED/REJECTED",
        "version": "计划版本号（如 v1、v2）",
        "note": "备注",
        "recent_trend": "近期趋势描述",
        "risk_identification": "风险识别（JSONB）",
        "disease_intervention": "疾病干预（JSONB）",
        "psychology_routine": "心理与作息（JSONB）",
        "tracking_adjustment": "追踪与调整（JSONB）",
        "plan_content": "计划正文主内容（JSONB，含 planMeta/goalSettingSMART/coreExecutionPlan 等顶层块）",
        "source": "来源，如 AI_AGENT",
        "ooh_plan_id": "回推 OOH 成功后的平台计划 ID（未回推为空）",
        "valid_from": "生效开始时间",
        "valid_to": "生效结束时间",
        "validation_log": "校验日志（JSONB）",
        "stage_log": "分阶段编排日志（JSONB）",
        "created_at": "创建时间",
        "updated_at": "更新时间",
    },
    "task": {
        "id": "内部主键",
        "plan_id": "所属计划 ID（外键 health_plan.id）",
        "patient_id": "所属患者 ID（外键 patient.id）",
        "task_code": "任务编码（如 T1、T2）",
        "category": "任务类别（如 营养/用药/运动/随访/监测）",
        "title": "任务标题",
        "content": "任务内容正文（文本）",
        "phase": "阶段：SHORT_TERM/MID_TERM/LONG_TERM 等",
        "frequency": "执行频率",
        "target": "任务目标（JSONB）",
        "is_must": "是否必做",
        "status": "任务状态：PENDING/DONE/SKIPPED",
        "period_key": "执行周期键（单日如 2026-11-13 或区间）",
        "due_at": "截止时间",
        "created_at": "创建时间",
        "updated_at": "更新时间",
    },
    "plan_revision": {
        "id": "内部主键",
        "plan_id": "所属计划 ID（外键 health_plan.id）",
        "doctor_id": "操作医生 ID（外键 doctor.id）",
        "doctor_name": "操作医生姓名（冗余）",
        "revision_no": "修订序号（即版本号，从 1 开始）",
        "status": "修订状态：DRAFT/PUBLISHED",
        "changes": "结构化区块编辑值（JSONB，仅覆盖所编辑字段）",
        "opinion_html": "医生富文本意见（已做 HTML 白名单消毒）",
        "change_diff": "字段级变更明细（JSONB 数组：field/label/before/after）",
        "content_snapshot": "发布时完整 plan_content 快照（JSONB，用于审计与回滚比对）",
        "published_at": "发布时间",
        "created_at": "创建时间",
        "updated_at": "更新时间",
    },
    "plan_goal": {
        "id": "内部主键", "plan_id": "所属计划 ID（外键）", "goal_code": "目标编码",
        "phase": "阶段：SHORT_TERM/MID_TERM/LONG_TERM", "period": "周期描述",
        "type": "目标类型：BEHAVIORAL/MEASURABLE/SCREENING", "category": "目标类别",
        "description": "目标描述",
    },
    "plan_goal_target": {
        "id": "内部主键", "goal_id": "所属目标 ID（外键 plan_goal.id）", "metric": "指标名称",
        "code": "指标编码", "operator": "比较运算符", "value": "目标值", "unit": "单位",
    },
    "plan_baseline_metric": {
        "id": "内部主键", "plan_id": "所属计划 ID（外键）", "code": "指标编码", "name": "指标名称",
        "value": "测量值", "unit": "单位", "reference_low": "参考下限", "reference_up": "参考上限",
        "status": "状态", "systolic": "收缩压", "diastolic": "舒张压",
    },
    "plan_diagnosis": {
        "id": "内部主键", "plan_id": "所属计划 ID（外键）", "disease": "疾病名称", "detail": "诊断详情",
    },
    "plan_exercise": {
        "id": "内部主键", "plan_id": "所属计划 ID（外键）", "module": "运动模块", "type": "运动类型",
        "timing": "执行时机", "frequency": "频率", "duration_min": "时长（分钟）", "split_option": "拆分方式",
    },
    "plan_lifestyle": {
        "id": "内部主键", "plan_id": "所属计划 ID（外键）", "category": "生活方式类别",
        "finding": "评估发现", "issue": "存在问题",
    },
    "plan_nutrition_rule": {
        "id": "内部主键", "plan_id": "所属计划 ID（外键）", "item": "营养条目", "rule": "规则描述",
        "operator": "运算符", "value": "阈值", "unit": "单位",
    },
    "plan_predictive_intervention": {
        "id": "内部主键", "plan_id": "所属计划 ID（外键）", "type": "干预类型", "action": "处置动作",
    },
    "conversation": {
        "id": "内部主键", "patient_id": "所属患者 ID（外键）", "title": "会话标题",
        "created_at": "创建时间", "updated_at": "更新时间",
    },
    "message": {
        "id": "内部主键", "conversation_id": "所属会话 ID（外键 conversation.id）",
        "role": "角色：user/assistant/tool/system", "content": "消息内容",
        "tool_calls": "工具调用（JSONB）", "rag_meta": "RAG 检索元数据（JSONB）",
        "created_at": "创建时间", "updated_at": "更新时间",
    },
    "assessment": {
        "id": "内部主键", "patient_id": "所属患者 ID（外键）", "plan_id": "关联计划 ID（外键，可空）",
        "period": "评估周期", "period_key": "周期键", "dimensions": "各维度评分（JSONB）",
        "total_score": "总分", "level": "分级", "generated_at": "生成时间",
        "created_at": "创建时间", "updated_at": "更新时间",
    },
    "attachment": {
        "id": "内部主键", "patient_id": "所属患者 ID（外键）",
        "conversation_id": "所属会话 ID（外键，可空）", "file_name": "文件名", "file_path": "存储路径",
        "file_size": "文件大小（字节）", "content_type": "MIME 类型", "kb_namespace": "知识库命名空间",
        "rag_ready": "是否已完成 RAG 索引", "index_job_id": "索引任务 ID",
        "created_at": "创建时间", "updated_at": "更新时间",
    },
    "audit_log": {
        "id": "内部主键", "trace_id": "链路追踪 ID", "patient_id": "患者 ID（可空）",
        "hook": "Hook 名称", "action": "动作", "payload": "载荷（JSONB）", "detail": "详情",
        "created_at": "创建时间", "updated_at": "更新时间",
    },
    "prompt_template": {
        "id": "内部主键", "scene": "使用场景", "name": "模板名称", "content": "模板正文",
        "variables": "变量定义（JSONB）", "version": "模板版本（整数）", "is_active": "是否启用",
        "status": "状态", "note": "备注", "created_at": "创建时间", "updated_at": "更新时间",
    },
    "task_completion": {
        "id": "内部主键", "task_id": "所属任务 ID（外键 task.id）",
        "patient_id": "所属患者 ID（外键）", "completed_at": "完成时间",
        "value": "完成数值", "feedback": "反馈（JSONB）", "created_at": "创建时间", "updated_at": "更新时间",
    },
    "scale_definition": {
        "id": "内部主键", "code": "量表编码（唯一，如 HADS/PSQI）", "name": "量表名称",
        "version": "量表版本", "source": "来源：SEED 内置 / LLM 检索沉淀", "dimension": "适配主任务维度",
        "description": "说明", "schema": "题目与计分规则（JSONB）", "is_active": "是否启用",
        "created_at": "创建时间", "updated_at": "更新时间",
    },
    "scale_binding": {
        "id": "内部主键", "task_id": "主任务 ID（外键 task.id）", "patient_id": "患者 ID（外键）",
        "plan_id": "计划 ID（外键）", "scale_id": "量表 ID（外键 scale_definition.id）",
        "scale_code": "量表编码（冗余）", "scale_name": "量表名称（冗余）",
        "period_key": "执行周期键（对齐主任务）", "status": "绑定状态：PENDING/DONE",
        "created_at": "创建时间", "updated_at": "更新时间",
    },
    "scale_submission": {
        "id": "内部主键", "binding_id": "所属绑定 ID（外键 scale_binding.id，唯一）",
        "task_id": "主任务 ID（外键）", "patient_id": "患者 ID（外键）",
        "scale_id": "量表 ID（外键）", "answers": "作答键值（JSONB：{question_code: value}）",
        "total_score": "总分", "level": "分级", "advice": "建议",
        "status": "提交状态：DRAFT/SUBMITTED", "submitted_at": "提交时间",
        "created_at": "创建时间", "updated_at": "更新时间",
    },
    "doctor": {
        "id": "内部主键", "name": "医生姓名", "title": "职称", "department": "科室",
        "is_active": "是否在职", "created_at": "创建时间", "updated_at": "更新时间",
    },
    "plan_doctor": {
        "id": "内部主键", "plan_id": "计划 ID（外键 health_plan.id）",
        "doctor_id": "医生 ID（外键 doctor.id）",
        "role": "角色：OWNER 负责医生 / AUTHORIZED 授权医生", "created_at": "创建时间",
    },
    "alembic_version": {
        "version_num": "当前迁移版本号",
    },
}

# 枚举取值（表.列 → 取值列表）
ENUM_DOC: dict[str, list[str]] = {
    "health_plan.status": ["DRAFT", "CONFIRMED", "ACTIVE", "ARCHIVED"],
    "health_plan.confirmation": ["PENDING", "CONFIRMED", "REJECTED"],
    "task.status": ["PENDING", "DONE", "SKIPPED"],
    "plan_revision.status": ["DRAFT", "PUBLISHED"],
    "plan_goal.phase": ["SHORT_TERM", "MID_TERM", "LONG_TERM"],
    "plan_goal.type": ["BEHAVIORAL", "MEASURABLE", "SCREENING"],
    "message.role": ["user", "assistant", "tool", "system"],
    "scale_binding.status": ["PENDING", "DONE"],
    "scale_submission.status": ["DRAFT", "SUBMITTED"],
    "plan_doctor.role": ["OWNER", "AUTHORIZED"],
}


def _type_name(col: dict) -> str:
    t = str(col["type"])
    return t.replace(" ", "").upper()


def _default_text(col: dict) -> str:
    dv = col.get("default")
    if dv is None:
        return ""
    return str(dv)


def build_md() -> str:
    insp = inspect(engine)
    all_tables = set(insp.get_table_names())
    lines: list[str] = []
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    lines.append("# WCDM 数据库说明文档")
    lines.append("")
    lines.append(f"- 生成时间：{now}")
    lines.append("- 数据库：PostgreSQL（wcdm）")
    lines.append("- ORM：SQLAlchemy 2.x（Mapped 声明式），迁移：Alembic")
    lines.append(f"- 物理表总数：**{len(all_tables)}** 张（含迁移表 alembic_version）")
    lines.append("- 字段类型/可空/主键/外键由数据库实时元数据（SQLAlchemy inspect）生成，业务释义为人工补充。")
    lines.append("")

    # ---------------- 总览
    lines.append("## 一、数据表总览")
    lines.append("")
    lines.append("| # | 表名 | 业务用途 |")
    lines.append("| --- | --- | --- |")
    idx = 0
    seen: set[str] = set()
    for _, tables in TABLE_GROUPS:
        for name, purpose in tables:
            if name in seen:
                continue
            seen.add(name)
            idx += 1
            lines.append(f"| {idx} | `{name}` | {purpose} |")
    # 兜底：未纳入分组的表
    for name in sorted(all_tables - seen):
        idx += 1
        lines.append(f"| {idx} | `{name}` | （未补充用途） |")
    lines.append("")

    # ---------------- 各表详情
    lines.append("## 二、数据表字段详情")
    lines.append("")
    rendered: set[str] = set()
    section_no = 0
    for group_title, tables in TABLE_GROUPS:
        section_no += 1
        lines.append(f"### {group_title}")
        lines.append("")
        for name, purpose in tables:
            if name in rendered:
                continue
            if name not in all_tables:
                continue
            rendered.add(name)
            lines.append(f"#### `{name}`")
            lines.append("")
            lines.append(f"{purpose}")
            lines.append("")
            cols = insp.get_columns(name)
            pk = set(insp.get_pk_constraint(name).get("constrained_columns") or [])
            fks = {}
            for fk in insp.get_foreign_keys(name):
                ref = fk.get("referred_table")
                for loc, rem in zip(fk.get("constrained_columns") or [], fk.get("referred_columns") or []):
                    fks[loc] = f"{ref}.{rem}"
            lines.append("| 列名 | 类型 | 可空 | 主键 | 默认值 | 含义 |")
            lines.append("| --- | --- | --- | --- | --- | --- |")
            col_doc = COLUMN_DOC.get(name, {})
            for c in cols:
                cname = c["name"]
                nullable = "是" if c.get("nullable") else "否"
                is_pk = "是" if cname in pk else ""
                default = _default_text(c)
                meaning = col_doc.get(cname, "")
                if cname in fks:
                    meaning = (meaning + " " if meaning else "") + f"→ 外键 `{fks[cname]}`"
                lines.append(
                    f"| `{cname}` | {_type_name(c)} | {nullable} | {is_pk} | {default} | {meaning} |"
                )
            # 枚举
            enum_hits = [f"`{k.split('.',1)[1]}`：{ ' / '.join(v) }"
                         for k, v in ENUM_DOC.items() if k.startswith(name + ".")]
            if enum_hits:
                lines.append("")
                lines.append("> 枚举取值：" + "；".join(enum_hits))
            lines.append("")

    # ---------------- 外键关系
    lines.append("## 三、外键关系汇总")
    lines.append("")
    lines.append("| 子表 | 外键列 | 引用父表.列 |")
    lines.append("| --- | --- | --- |")
    for name in sorted(all_tables):
        for fk in insp.get_foreign_keys(name):
            ref = fk.get("referred_table")
            for loc, rem in zip(fk.get("constrained_columns") or [], fk.get("referred_columns") or []):
                lines.append(f"| `{name}` | `{loc}` | `{ref}.{rem}` |")
    lines.append("")

    # ---------------- 核心关系 ER（Mermaid）
    lines.append("## 四、核心实体关系（ER 示意图）")
    lines.append("")
    lines.append("```mermaid")
    lines.append("erDiagram")
    lines.append("    patient ||--o{ health_plan : 拥有")
    lines.append("    health_plan ||--o{ task : 拆解为")
    lines.append("    health_plan ||--o{ plan_revision : 被修订")
    lines.append("    health_plan ||--o{ plan_goal : 设定")
    lines.append("    plan_goal ||--o{ plan_goal_target : 量化为")
    lines.append("    health_plan ||--o{ plan_baseline_metric : 基线")
    lines.append("    health_plan ||--o{ plan_diagnosis : 诊断")
    lines.append("    health_plan ||--o{ plan_exercise : 运动处方")
    lines.append("    health_plan ||--o{ plan_lifestyle : 生活方式")
    lines.append("    health_plan ||--o{ plan_nutrition_rule : 营养规则")
    lines.append("    health_plan ||--o{ plan_predictive_intervention : 预测干预")
    lines.append("    patient ||--o{ conversation : 发起")
    lines.append("    conversation ||--o{ message : 包含")
    lines.append("    task ||--o{ task_completion : 完成记录")
    lines.append("    task ||--o{ scale_binding : 绑定量表")
    lines.append("    scale_binding ||--|| scale_submission : 作答")
    lines.append("    scale_definition ||--o{ scale_binding : 被绑定")
    lines.append("    doctor ||--o{ plan_doctor : 授权")
    lines.append("    health_plan ||--o{ plan_doctor : 授权关系")
    lines.append("```")
    lines.append("")

    # ---------------- 枚举字典
    lines.append("## 五、状态与枚举字典")
    lines.append("")
    lines.append("| 表.列 | 取值 | 含义 |")
    lines.append("| --- | --- | --- |")
    enum_meaning = {
        "health_plan.status": "草稿 / 已确认 / 生效中 / 已归档",
        "health_plan.confirmation": "待确认 / 已确认 / 已拒绝",
        "task.status": "待办 / 已完成 / 已跳过",
        "plan_revision.status": "草稿 / 已发布",
        "plan_goal.phase": "短期 / 中期 / 长期",
        "plan_goal.type": "行为型 / 可测量 / 筛查型",
        "message.role": "用户 / 助手 / 工具 / 系统",
        "scale_binding.status": "待完成 / 已完成",
        "scale_submission.status": "草稿 / 已提交",
        "plan_doctor.role": "负责医生 / 授权医生",
    }
    for key, vals in ENUM_DOC.items():
        lines.append(f"| `{key}` | {' / '.join(vals)} | {enum_meaning.get(key, '')} |")
    lines.append("")

    # ---------------- 内容/状态/版本 三要素说明
    lines.append("## 六、导出数据「内容 / 状态 / 版本」三要素对照")
    lines.append("")
    lines.append("配合 JSON 导出文件 `data/export/patient_80005483_plan_export.json` 阅读。")
    lines.append("")
    lines.append("| 数据类别 | 内容 | 状态 | 版本 |")
    lines.append("| --- | --- | --- | --- |")
    lines.append(
        "| 健康管理计划 health_plan | `plan_content` 主内容及 risk_identification、"
        "disease_intervention、psychology_routine、tracking_adjustment 等 JSONB 区块 | "
        "`status` + `confirmation` | `version`（如 v1/v2） |"
    )
    lines.append(
        "| 计划修订 plan_revision | `changes`（结构化编辑）、`change_diff`（字段级 diff）、"
        "`content_snapshot`（发布快照）、`opinion_html`（医生意见） | `status`（DRAFT/PUBLISHED） | "
        "`revision_no`（修订序号） |"
    )
    lines.append(
        "| 管理任务 task | `content` 正文、`target` 目标、`title`/`frequency` 等 | `status`（PENDING/DONE/SKIPPED） | "
        "**task 表无独立版本列**，导出时以所属计划 `health_plan.version` 作为 `plan_version` |"
    )
    lines.append("")
    lines.append("> 说明：管理任务的生命周期完全从属于某一版健康管理计划（`task.plan_id` → `health_plan.id`），"
                 "因此其版本通过计划版本表达，不再单独维护版本字段。")
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="生成数据库说明 Markdown")
    parser.add_argument("--out", type=str, default=DEFAULT_OUT, help="输出 MD 路径")
    args = parser.parse_args()

    md = build_md()
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(md)
    print(f"已生成数据库说明 → {args.out}（{md.count(chr(10)) + 1} 行）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
