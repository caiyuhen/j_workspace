"""
Prompt 组装：对应 Hermes 架构的 Prompt 组装快照
（Identity 身份 / Context 上下文 / Rules 规则 / Tools 工具边界）。

所有 prompt 强制：基于实测数据、无数据置 null、禁止编造医疗数值。
"""
from __future__ import annotations

import json
from datetime import date
from typing import Any, Dict, List

# 计划五区块结构提示（与 docfile/health_management_plan.json 对齐）
_PLAN_SCHEMA = """{
  "planMeta": {"title": "...", "status": "草稿", "confirmation": "待医护确认", "version": "draft", "note": "..."},
  "basicHealthAssessment": {
    "baselineMetrics": {
      "fastingGlucose": {"code": "GLU_FASTING", "name": "空腹血糖", "value": null, "unit": "mmol/L"},
      "hbA1c": {"code": "HBAC1C", "name": "糖化血红蛋白", "value": null, "unit": "%"},
      "bloodPressure": {"code": "BP", "name": "血压", "value": null, "systolic": null, "diastolic": null, "unit": "mmHg"},
      "bmi": {"code": "BMI", "name": "体质指数", "value": null, "unit": "kg/m2"}
    },
    "diagnoses": [{"disease": "...", "detail": "..."}],
    "lifestyleInventory": [{"category": "...", "finding": "...", "issue": "..."}],
    "riskIdentification": [{"risk": "...", "level": "高/中/低", "basis": "..."}]
  },
  "goalSettingSMART": {
    "shortTerm": {"phase": "SHORT_TERM", "period": "1个月", "goals": [
      {"goalCode": "G1", "phase": "SHORT_TERM", "type": "BEHAVIORAL|MEASURABLE|SCREENING",
       "category": "...", "description": "具体可衡量的短期目标（1个月内可执行，每日任务据此拆解）",
       "targets": [{"metric": "...", "operator": "<=|>=|=", "value": null, "unit": "..."}]}
    ]},
    "midShortTerm": {"phase": "MID_SHORT_TERM", "period": "3个月", "goals": [
      {"goalCode": "G1", "phase": "MID_SHORT_TERM", "type": "BEHAVIORAL|MEASURABLE|SCREENING",
       "category": "...", "description": "具体可衡量的中短期目标（3个月）",
       "targets": [{"metric": "...", "operator": "<=|>=|=", "value": null, "unit": "..."}]}
    ]},
    "midLongTerm": {"phase": "MID_LONG_TERM", "period": "6个月", "goals": [
      {"goalCode": "G1", "phase": "MID_LONG_TERM", "type": "BEHAVIORAL|MEASURABLE|SCREENING",
       "category": "...", "description": "具体可衡量的中长期目标（6个月）",
       "targets": [{"metric": "...", "operator": "<=|>=|=", "value": null, "unit": "..."}]}
    ]},
    "longTerm": {"phase": "LONG_TERM", "period": "12个月", "goals": [
      {"goalCode": "G1", "phase": "LONG_TERM", "type": "BEHAVIORAL|MEASURABLE|SCREENING",
       "category": "...", "description": "具体可衡量的长期目标（12个月）",
       "targets": [{"metric": "...", "operator": "<=|>=|=", "value": null, "unit": "..."}]}
    ]}
  },
  "coreExecutionPlan": {
    "diseaseIntervention": {"module": "疾病干预", "medication": {"drugs": []}, "reminder": "...", "reviewCycle": "..."},
    "nutritionManagement": {"module": "营养管理", "rules": [{"item": "...", "rule": "..."}], "record": "..."},
    "exercisePlan": {"module": "运动规划", "type": "...", "timing": "...", "frequency": "...", "durationMin": 0, "splitOption": "..."},
    "psychologyAndRoutine": {"module": "心理与作息", "sleepBefore": "...", "relaxation": "...", "familySupport": "..."},
    "predictiveIntervention": [{"type": "...", "action": "..."}]
  },
  "trackingAndAdjustment": {
    "routineRecording": {"weekly": ["..."], "monthlyMetrics": ["..."]},
    "dynamicAdjustment": {"principle": "...", "basis": ["..."]},
    "assessmentTrigger": {"trigger": "plan-assess 七维评估", "action": "超标即迭代计划"}
  }
}"""

_TASK_SCHEMA = """{
  "tasks": [
    {
      "taskCode": "T1",
      "taskType": "DAILY",
      "category": "用药|营养|运动|心理作息|监测|随访|量表",
      "title": "任务标题（简短）",
      "content": "任务具体做法与注意事项",
      "phase": "SHORT_TERM",
      "frequency": "每日1次|每周3次 等",
      "target": {"metric": "...", "value": null, "unit": "..."},
      "isMust": true,
      "goalCode": "对应目标 G1",
      "dayOffset": 0,
      "scheduledDate": null
    },
    {
      "taskCode": "T8",
      "taskType": "EVENT",
      "category": "随访",
      "title": "门诊复诊/复查（事件型，低频，具体到日期）",
      "content": "复诊科室、需携带资料与检查项目",
      "phase": "MID_SHORT_TERM",
      "frequency": "单次",
      "target": {"metric": null, "value": null, "unit": null},
      "isMust": true,
      "goalCode": "对应复诊/随访类目标 G5",
      "dayOffset": null,
      "scheduledDate": "YYYY-MM-DD"
    }
  ]
}"""


def build_structured_prompt(snapshot: Dict[str, Any], identity: Dict[str, Any]) -> str:
    """第一步：把 OOH 原始快照结构化为标准化患者画像。"""
    return f"""# Identity
你是全病程管理 AI Agent 的临床数据结构化助手，只做数据整理，不做诊疗决策。

# Context
患者本人身份（已通过身份守卫，仅以下字段可信）：
{json.dumps(identity, ensure_ascii=False)}

OOH 开放接口拉取的原始数据（deviceData 设备 / surveyResults 量表 /
taskCompletion 管理路径任务 / diagnosisData 诊次）：
{json.dumps(snapshot, ensure_ascii=False)}

# Rules
1. 仅基于上面的实测数据归纳，缺失字段置 null，严禁编造任何检验/检查数值。
2. fetchStatus 中 error 表示对应来源拉取失败，empty 表示成功返回空数据；二者都不能解释为患者没有相关病史或测量，必须把失败/缺失来源写入 dataGaps。
3. dataType 等无字典字段不要猜测医疗含义，原样保留编码即可。
4. 疾病与诊断只采信 diagnosisData 中本人诊次信息。
5. 输出标准化患者画像 JSON。

# 目标 JSON 结构
{{
  "patientId": {snapshot.get('patientId')},
  "identity": {{"name": null, "sex": null, "age": null, "phone": null, "disease": null}},
  "diagnoses": [{{"disease": "...", "detail": "...", "batchNo": "..."}}],
  "baselineMetrics": [{{"code": "...", "name": "...", "value": null, "unit": "..."}}],
  "lifestyle": [{{"category": "...", "finding": "...", "issue": "..."}}],
  "surveys": [{{"name": "...", "score": null, "level": "..."}}],
  "deviceSummary": {{"sleep": null, "vitals": []}},
  "priorTasks": [{{"scheme": "...", "content": "...", "done": false}}],
  "highRiskDiseases": [{{"disease": "...", "riskLevel": "高/中/低", "reason": "..."}}],
  "dataGaps": ["缺失的关键数据项"]
}}"""


def build_structured_retry_prompt(previous: Dict[str, Any], feedback: str) -> str:
    """结构化结果缺字段或类型错误时，带上一版输出和反馈重试。"""
    return f"""# Identity
你是临床数据结构化助手，需要修正上一版患者画像的结构问题。

# Context
上一版 JSON：
{json.dumps(previous, ensure_ascii=False)}

# 必须修正的问题
{feedback}

# Rules
1. 只整理原始快照中存在的事实，缺失值置 null，禁止编造检验数值。
2. 必须保留 patientId、identity(对象)、diagnoses(数组)、baselineMetrics(数组)、dataGaps(数组)。
3. 只输出修正后的完整 JSON，不要输出解释。"""


def build_plan_prompt(
    structured: Dict[str, Any],
    attachment_note: str = "",
    prior_scale_results: Optional[List[Dict[str, Any]]] = None,
) -> str:
    """第二步：基于结构化画像 + RAG + 上一周期量表结果生成五区块健康管理计划。"""
    scale_block = ""
    if prior_scale_results:
        scale_block = (
            "\n# 上一管理周期量表评估结果（患者已提交，作为本周期计划与任务调整依据）\n"
            + json.dumps(prior_scale_results, ensure_ascii=False)
        )
    return f"""# Identity
你是全病程管理 AI Agent 的健康管理计划生成专家，结合循证医学知识库（RAG）制定可落地的院外管理计划。

# Context
患者结构化画像（JSON 附件已同步提供）：
{json.dumps(structured, ensure_ascii=False)}
{attachment_note}{scale_block}

# Rules
1. 所有基线指标 value 必须来自画像实测；画像中没有的一律置 null，严禁照抄模板或编造。
2. 分阶段目标必须覆盖四个阶段：shortTerm（短期，period=1个月）、midShortTerm（中短期，period=3个月）、midLongTerm（中长期，period=6个月）、longTerm（长期，period=12个月），每个阶段 goals 至少 1 条且必须具体、可衡量，不得只输出短期目标；其中短期目标须可在 1 个月内执行，后续每日任务据此拆解。
3. 枚举一律用英文码：goal.phase 按阶段用 SHORT_TERM/MID_SHORT_TERM/MID_LONG_TERM/LONG_TERM，且与所属阶段键一致；goal.type 用 BEHAVIORAL/MEASURABLE/SCREENING。
4. planMeta.status 固定“草稿”，confirmation 固定“待医护确认”，version 固定 draft。
5. 干预措施需贴合患者诊断（如肿瘤术后），剂量/频次不确定时给行为建议而非具体处方。
6. 用药管理目标完整性：当患者存在需要持续服用的药物（画像用药/医嘱、或 coreExecutionPlan.diseaseIntervention.medication.drugs 非空）时，goalSettingSMART.shortTerm.goals 必须至少包含一条 category 为“用药”的短期目标（如按医嘱规律服药、用药依从性核查），用于拆解出每日服药/核对任务；患者确无需长期用药时可省略。
7. 若提供了上一周期量表评估结果，必须结合其分级与建议调整本周期目标与干预重点（如情绪/睡眠量表异常则强化心理作息目标，症状自评加重则提升监测频次并调整运动强度），并在 trackingAndAdjustment.dynamicAdjustment.basis 中注明所依据的量表名称与分级。
8. 只输出计划 JSON，结构如下：

# 目标 JSON 结构
{_PLAN_SCHEMA}"""


def build_plan_retry_prompt(
    previous_plan: Dict[str, Any],
    feedback: str,
    structured: Optional[Dict[str, Any]] = None,
    prior_scale_results: Optional[List[Dict[str, Any]]] = None,
    measured_facts: Optional[List[Dict[str, Any]]] = None,
) -> str:
    """Loop 反馈重试：保留冻结画像与历史量表，避免只看见上一版计划。"""
    return f"""# Identity
你是健康管理计划生成专家，需要修正上一版计划中未通过校验的问题。

# Context
冻结的患者结构化画像 JSON（不得因上一版计划遗漏而重写或新增实测值）：
{json.dumps(structured or {}, ensure_ascii=False)}

同一快照提取的原始实测事实索引（含来源路径）：
{json.dumps(measured_facts or [], ensure_ascii=False)}

上一管理周期量表评估结果：
{json.dumps(prior_scale_results or [], ensure_ascii=False)}

上一版计划 JSON：
{json.dumps(previous_plan, ensure_ascii=False)}

# Rules（校验反馈，必须逐条解决）
{feedback}

修正时继续遵守首轮画像中的实测值、数据缺口和历史量表依据；不得编造画像中不存在的测量值。修正后重新输出完整计划 JSON（五区块齐全，仅输出 JSON，不要解释）。"""


def build_daily_task_prompt(plan: Dict[str, Any], structured: Dict[str, Any], days: int) -> str:
    """第三步：按短期目标生成每日任务，并把复诊/随访类目标拆为事件型任务。"""
    short_term = (plan.get("goalSettingSMART", {}) or {}).get("shortTerm", {}) or {}

    # 复诊/随访类目标散落在中短期/中长期/长期，单独抽取用于生成 EVENT 任务，
    # 突破“只看短期目标、只生成 7 天每日任务”的限制
    followup_goals: List[Dict[str, Any]] = []
    goals_block = plan.get("goalSettingSMART", {}) or {}
    for phase_key in ("midShortTerm", "midLongTerm", "longTerm", "shortTerm"):
        phase_obj = goals_block.get(phase_key) or {}
        for g in phase_obj.get("goals", []) or []:
            if not isinstance(g, dict):
                continue
            text = f"{g.get('category', '')} {g.get('description', '')}"
            if any(k in text for k in ("随访", "复诊", "复查")):
                followup_goals.append(g)

    followup_block = json.dumps(followup_goals, ensure_ascii=False) if followup_goals else "[]"
    today_iso = date.today().isoformat()
    # 依据计划目标动态判定本患者每天必须覆盖的核心维度，避免“一天一个主题、缺运动/饮食”
    from app.agent.hooks.task_validation import _applicable_dimensions
    applicable = _applicable_dimensions(plan)
    dimension_line = "、".join(label for _, label in applicable) or "运动、饮食/营养、监测/体征"
    return f"""# Identity
你是全病程管理 AI Agent 的任务编排助手，把健康管理计划的目标拆解为可执行任务。

# Context
计划短期目标（用于每日任务）：
{json.dumps(short_term, ensure_ascii=False)}

复诊/随访类目标（用于事件型任务，覆盖中短期及长期）：
{followup_block}

患者画像（用于个体化调整，缺失数据不要编造）：
{json.dumps(structured, ensure_ascii=False)}

# Rules
1. 每日任务（taskType="DAILY"）必须服务于短期目标，每条用 goalCode 关联对应目标；dayOffset 为 0 表示今天，覆盖未来 {days} 天（0 到 {days - 1}），scheduledDate 置 null。
2. 【每日固定维度，最高优先级】在 dayOffset=0 到 {days - 1} 的【每一天】，都必须为以下每个适用维度各产出至少一条 DAILY 任务，不允许“一天只做一个主题”或把某维度只排在某一天：{dimension_line}。维度依据患者计划目标判定，目标里没有用药方案则不强制用药维度，其余适用维度逐日齐全。
3. 【同维度跨天同标题】同一维度在不同 dayOffset 的任务，title 必须完全一致、仅 dayOffset 不同（例如每天都叫“术后室内慢走活动”），由系统按相同标题聚类合并为一条跨天周期任务；不要每天换不同说法。frequency 按真实频次填写（每日1次等），与是否跨天重复生成无关。
4. 用药/监测类高频任务 isMust=true；运动/饮食/心理类按目标重要性设置 isMust。若短期目标含“用药”类，必须产出对应的每日服药/用药核对任务，不得遗漏。
5. 饮食/营养维度：若短期目标含体重管理、饮食结构调整或营养支持，必须每天产出一条具体可执行的饮食/营养任务（如少量多餐、蛋白质补充、忌口等），不得缺失。
6. 事件型任务（taskType="EVENT"）用于门诊复诊/复查等低频、有明确日期的事项，依据上面的复诊/随访类目标生成，不受 {days} 天窗口限制：dayOffset 置 null，必须给出绝对日期 scheduledDate（格式 YYYY-MM-DD）。今天是 {today_iso}，scheduledDate 必须晚于或等于今天，严禁输出过去日期；按目标周期从今天起向后推算（如“首次术后1月复查”取今天起约 1 个月后的日期，长期年度复查取约 12 个月后），frequency 填“单次”，phase 沿用目标阶段，goalCode 关联该随访目标。没有复诊/随访目标时不要编造 EVENT 任务。
7. target.value 无实测目标值时置 null。
8. 只输出任务 JSON，结构如下：

# 目标 JSON 结构
{_TASK_SCHEMA}"""


def build_dimension_task_prompt(
    plan: Dict[str, Any],
    structured: Dict[str, Any],
    days: int,
    dimension_label: str,
    category_hint: str,
    goal_hint: str,
    is_must: bool,
) -> str:
    """按单个核心维度生成未来 days 天的每日任务（每次只产一个维度，输出轻、不易超时）。

    要求同一维度跨天 title 完全一致、仅 dayOffset 不同，落库时由 save_tasks
    聚类合并为一条跨天周期任务，从而保证每天清单都稳定包含该维度。
    """
    today_iso = date.today().isoformat()
    return f"""# Identity
你是全病程管理 AI Agent 的任务编排助手，只为【{dimension_label}】这一个维度拆解每日任务。

# Context
计划目标（含 category 与 description）：
{json.dumps((plan.get("goalSettingSMART", {}) or {}).get("shortTerm", {}), ensure_ascii=False)}

与本维度相关的目标线索：{goal_hint}
建议任务类目 category：{category_hint}
患者画像（缺失数据不要编造）：
{json.dumps(structured, ensure_ascii=False)}

# Rules
1. 只生成 taskType="DAILY" 任务，覆盖未来 {days} 天，dayOffset 取 0 到 {days - 1}（0=今天），scheduledDate 置 null。
2. 这 {days} 条任务的 title 必须【完全一致】、仅 dayOffset 不同，便于系统合并为一条跨天周期任务；content 写清具体做法与注意事项，可结合术后/慢病场景个体化。
3. 每条用 goalCode 关联最相关的短期目标；frequency 按真实频次填（如“每日1次”）；isMust 一律为 {str(is_must).lower()}；category 统一用“{category_hint}”。
4. target.value 无实测目标值时置 null；今天是 {today_iso}。
5. 只输出任务 JSON，结构：{{"tasks": [ {{...任务字段, taskType:"DAILY", dayOffset:0}} , ... ]}}，共 {days} 条，不要输出 EVENT、不要解释。"""


def build_event_task_prompt(plan: Dict[str, Any], days: int) -> str:
    """只生成复诊/复查等低频 EVENT 任务（绝对日期），与每日 DAILY 拆开调用以降低单次负载。"""
    today_iso = date.today().isoformat()
    followup_goals: List[Dict[str, Any]] = []
    for phase_key in ("midShortTerm", "midLongTerm", "longTerm", "shortTerm"):
        phase_obj = (plan.get("goalSettingSMART", {}) or {}).get(phase_key) or {}
        for g in phase_obj.get("goals", []) or []:
            if any(w in str(g.get("category", "")) for w in ("随访", "复诊", "复查")):
                followup_goals.append(g)
    followup_block = json.dumps(followup_goals, ensure_ascii=False) if followup_goals else "[]"
    return f"""# Identity
你是全病程管理 AI Agent 的任务编排助手，只为门诊复诊/复查类低频事件生成 EVENT 任务。

# Context
计划中含随访/复诊/复查语义的目标：
{followup_block}
今天是 {today_iso}。

# Rules
1. 仅当上面存在复诊/随访目标时才生成 taskType="EVENT" 任务；没有则返回 {{"tasks": []}}。
2. EVENT 任务 dayOffset 置 null，必须给绝对日期 scheduledDate（YYYY-MM-DD），且晚于或等于今天，严禁过去日期；按目标周期从今天起向后推算（如“首次术后1月复查”取约 1 个月后，年度复查取约 12 个月后）。
3. frequency 填“单次”，phase 沿用目标阶段，goalCode 关联该随访目标，isMust=true，category 用“随访”。
4. 只输出 JSON：{{"tasks": [{{...任务字段, taskType:"EVENT", dayOffset:null, scheduledDate:"YYYY-MM-DD"}}]}}，不要输出 DAILY、不要解释。"""


def build_daily_task_retry_prompt(previous_tasks: List[Dict[str, Any]], feedback: str) -> str:
    """Loop 反馈重试：把任务校验问题连同上一版任务喂回模型修正。"""
    return f"""# Identity
你是全病程管理 AI Agent 的任务编排助手，需要修正上一版每日任务中未通过校验的问题。

# Context
上一版任务 JSON：
{json.dumps({"tasks": previous_tasks}, ensure_ascii=False)}

# Rules（校验反馈，必须逐条解决）
{feedback}

修正要求：保持 taskType=DAILY/EVENT 结构与字段不变；同一维度跨天任务 title 完全一致、仅 dayOffset 不同；
修正后重新输出完整任务 JSON（仅输出 JSON，不要解释）。"""
