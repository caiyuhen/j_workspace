"""内置工具集：把领域服务封装为 LLM 可调用的工具。

ctx 约定（dict）：
- db: Session
- provider: PatientDataProvider
- llm: AgentLlm（大模型唯一出口，见 app.agent.llm_gateway）
- patient_id: 本地患者主键
- ooh_patient_id: OOH 患者 ID（调用第三方数据源时使用）
"""
from __future__ import annotations

from app.agent.tools import Tool, ToolRegistry, _obj
from app.services.assess_service import AssessService
from app.services.chart_service import ChartService
from app.services.plan_service import PlanService
from app.services.task_service import TaskService

_PATIENT_ID_PROP = {"type": "integer", "description": "OOH 患者 ID"}


def _patient_id(args: dict, ctx: dict) -> int:
    return int(args.get("patientId") or ctx.get("patient_id"))


def _ooh_id(args: dict, ctx: dict) -> int:
    return int(args.get("patientId") or ctx.get("ooh_patient_id") or ctx.get("patient_id"))


# ---------------- 工具实现 ----------------

def get_patient_profile(args: dict, ctx: dict) -> dict:
    provider = ctx["provider"]
    pid = _ooh_id(args, ctx)
    return {
        "patientId": pid,
        "deviceData": provider.get_device_data(pid),
        "surveyResults": provider.get_survey_results(pid),
        "taskCompletion": provider.get_task_completion(pid),
        "diagnosis": provider.get_diagnosis(pid),
    }


def get_health_plan(args: dict, ctx: dict) -> dict:
    service = PlanService(ctx["db"], ctx["llm"], ctx.get("provider"))
    plan = service.get_valid_plan(_patient_id(args, ctx))
    if plan is None:
        return {"needGenerate": True, "plan": None}
    return {"needGenerate": False, "plan": PlanService.to_detail(plan)}


def generate_health_plan(args: dict, ctx: dict) -> dict:
    service = PlanService(ctx["db"], ctx["llm"], ctx.get("provider"))
    plan = service.get_or_generate(_patient_id(args, ctx))
    return {"needGenerate": False, "plan": PlanService.to_detail(plan)}


def _blocked(plan_service, pid: int) -> dict:
    """无「已确认计划」时的统一阻塞返回。"""
    display = plan_service.get_valid_plan(pid)
    return {
        "blocked": True,
        "reason": "PLAN_PENDING_CONFIRMATION" if display else "NO_PLAN",
        "needGenerate": False,
        "tasks": [],
    }


def get_tasks(args: dict, ctx: dict) -> dict:
    pid = _patient_id(args, ctx)
    plan_service = PlanService(ctx["db"], ctx["llm"])
    plan = plan_service.get_active_plan(pid)
    if plan is None:
        return _blocked(plan_service, pid)
    service = TaskService(ctx["db"], ctx["llm"])
    tasks = service.list_by_plan(pid, plan.id)
    need = service.need_regenerate(pid, plan.id)
    return {
        "needGenerate": need,
        "tasks": [TaskService.to_summary(t) for t in tasks],
    }


def generate_tasks(args: dict, ctx: dict) -> dict:
    pid = _patient_id(args, ctx)
    plan_service = PlanService(ctx["db"], ctx["llm"], ctx.get("provider"))
    plan = plan_service.get_active_plan(pid)
    if plan is None:
        return _blocked(plan_service, pid)
    service = TaskService(ctx["db"], ctx["llm"])
    tasks = service.generate(pid, plan)
    return {"tasks": [TaskService.to_summary(t) for t in tasks]}


def evaluate_tasks(args: dict, ctx: dict) -> dict:
    pid = _patient_id(args, ctx)
    plan = PlanService(ctx["db"], ctx["llm"]).get_active_plan(pid)
    if plan is None:
        return {"blocked": True, "reason": "PLAN_PENDING_CONFIRMATION"}
    service = AssessService(ctx["db"])
    assessment = service.evaluate(pid, plan.id, period=args.get("period") or "weekly")
    return AssessService.to_dict(assessment)


def render_chart(args: dict, ctx: dict) -> dict:
    pid = _patient_id(args, ctx)
    plan = PlanService(ctx["db"], ctx["llm"]).get_active_plan(pid)
    if plan is None:
        return {"blocked": True, "reason": "PLAN_PENDING_CONFIRMATION"}
    return ChartService(ctx["db"]).dashboard(pid, plan.id, period=args.get("period") or "weekly")


def doc_qa(args: dict, ctx: dict) -> dict:
    query = args.get("query") or ""
    return ctx["llm"].doc_qa_ask(query, top_k=int(args.get("topK") or 3))


# ---------------- 注册表 ----------------

def build_tools() -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(
        Tool(
            name="get_patient_profile",
            description="聚合查询患者档案：设备数据、量表结果、任务完成情况、诊次诊断。",
            parameters=_obj({"patientId": _PATIENT_ID_PROP}),
            fn=get_patient_profile,
        )
    )
    registry.register(
        Tool(
            name="get_health_plan",
            description="查询患者当前有效健康管理计划；无或已过期时返回 needGenerate=true。",
            parameters=_obj({"patientId": _PATIENT_ID_PROP}),
            fn=get_health_plan,
        )
    )
    registry.register(
        Tool(
            name="generate_health_plan",
            description="基于患者数据生成结构化健康管理计划并入库、同步 OOH。",
            parameters=_obj({"patientId": _PATIENT_ID_PROP}),
            fn=generate_health_plan,
        )
    )
    registry.register(
        Tool(
            name="get_tasks",
            description="查询患者当前任务及完成情况；需重新生成时返回 needGenerate=true。计划未确认时返回 blocked=true。",
            parameters=_obj({"patientId": _PATIENT_ID_PROP}),
            fn=get_tasks,
        )
    )
    registry.register(
        Tool(
            name="generate_tasks",
            description="依据已确认的健康管理计划生成可执行任务清单并入库；计划未确认时返回 blocked=true。",
            parameters=_obj({"patientId": _PATIENT_ID_PROP}),
            fn=generate_tasks,
        )
    )
    registry.register(
        Tool(
            name="evaluate_tasks",
            description="基于已完成任务执行健康评估（维度由患者疾病档案决定），返回维度得分、总分与分级；计划未确认时返回 blocked=true。",
            parameters=_obj(
                {
                    "patientId": _PATIENT_ID_PROP,
                    "period": {"type": "string", "enum": ["daily", "weekly", "monthly"]},
                }
            ),
            fn=evaluate_tasks,
        )
    )
    registry.register(
        Tool(
            name="render_chart",
            description="生成评估图表（雷达图/完成率柱状/总分趋势）的 ECharts option。",
            parameters=_obj(
                {
                    "patientId": _PATIENT_ID_PROP,
                    "period": {"type": "string", "enum": ["daily", "weekly", "monthly"]},
                }
            ),
            fn=render_chart,
        )
    )
    registry.register(
        Tool(
            name="doc_qa",
            description="针对已上传附件/知识库文档进行问答检索。",
            parameters=_obj(
                {"query": {"type": "string", "description": "检索问题"}},
                required=["query"],
            ),
            fn=doc_qa,
        )
    )
    return registry
