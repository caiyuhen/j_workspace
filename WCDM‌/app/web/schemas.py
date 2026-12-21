"""请求/响应 Pydantic 模型。"""
from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class OpenApiManageRequest(BaseModel):
    """第三方开放接口：管理计划/管理任务查询与生成请求。"""

    model_config = ConfigDict(extra="forbid")

    patient_id: int = Field(..., gt=0, description="OOH 患者 ID")
    logusr: str = Field(..., min_length=1, max_length=64, description="登录用户/调用人标识，用于审计日志")
    manage_plan: Literal["Y", "N"] = Field(..., description="是否返回管理计划：Y=是，N=否")
    manage_task: Literal["Y", "N"] = Field(..., description="是否返回管理任务（roadMap）：Y=是，N=否")
    status: Literal["new", "ACTIVE"] = Field(
        ..., description="操作模式：new=触发 Hook+Loop 全流程生成；ACTIVE=读取库中最新一版计划/任务（不按库表 status 过滤）"
    )
    task_id: Optional[str] = Field(
        None, max_length=64, description="OOH 生成任务 ID，仅 status=new 时与本次新生成计划关联；省略或 ACTIVE 模式不改变计划关联"
    )


class OpenApiDraftPlanRequest(BaseModel):
    """第三方开放接口：草稿状态管理计划读取请求，参数组合固定。"""

    model_config = ConfigDict(extra="forbid")

    patient_id: int = Field(..., gt=0, description="OOH 患者 ID")
    logusr: str = Field(..., min_length=1, max_length=64, description="登录用户/调用人标识，用于审计日志")
    manage_plan: Literal["Y"] = Field(..., description="草稿接口固定为 Y")
    manage_task: Literal["N"] = Field(..., description="草稿接口固定为 N，不返回管理任务")
    status: Literal["DRAFT"] = Field(..., description="固定取值：DRAFT（草稿状态）")


class OpenApiPlanPayload(BaseModel):
    """第三方开放接口：管理计划完整 JSON（字段结构与接口文档 4.2 的 plan 对象一致）。"""

    model_config = ConfigDict(extra="forbid")

    planId: Optional[int] = Field(None, description="本地计划主键，仅作回显参考，写接口不以该值定位记录")
    title: str = Field(..., min_length=1, max_length=200, description="计划标题")
    status: Optional[str] = Field("", description="计划状态码，写接口以请求外层 status 为准")
    confirmation: Optional[Literal["", "PENDING", "CONFIRMED", "REJECTED"]] = Field(
        "", description="医生确认状态码"
    )
    version: Optional[str] = Field("", description="计划版本标识")
    source: Optional[str] = Field("", description="来源标识")
    oohPlanId: Optional[int] = Field(None, description="回推 OOH 后获得的方案 ID，未回推为 null")
    taskId: Optional[str] = Field(None, max_length=64, description="OOH 生成任务 ID，仅作只读回显；修改接口忽略该字段")
    validFrom: Optional[str] = Field("", description="生效时间，ISO 8601 字符串；空串表示不修改")
    validTo: Optional[str] = Field("", description="失效时间，ISO 8601 字符串；空串表示不修改")
    generatedAt: Optional[str] = Field("", description="生成时间，仅回显，服务端不写该字段")
    planContent: Dict[str, Any] = Field(..., min_length=1, description="完整管理计划结构化 JSON")


class OpenApiPlanUpdateRequest(BaseModel):
    """第三方开放接口：管理计划修改请求（草稿更新 / 正式发布两种模式）。"""

    model_config = ConfigDict(extra="forbid")

    patient_id: int = Field(..., gt=0, description="OOH 患者 ID")
    logusr: str = Field(..., min_length=1, max_length=64, description="登录用户/调用人标识，用于审计日志")
    status: Literal["DRAFT", "PUBLISHED"] = Field(
        ..., description="DRAFT=草稿更新（保持原数据状态不变）；PUBLISHED=正式发布（库中状态置为 ACTIVE）"
    )
    plan: OpenApiPlanPayload = Field(..., description="管理计划完整 JSON，结构见接口文档 4.2")


class ChatRequest(BaseModel):
    message: str
    conversation_id: Optional[int] = None
    # 已上传到网关的附件 file_path 列表（由 /api/attachments 预上传获得）
    file_paths: Optional[List[str]] = None


class ConversationCreateRequest(BaseModel):
    title: Optional[str] = None


class ConversationBatchDeleteRequest(BaseModel):
    """批量删除会话：待删除会话 id 列表，非空。"""
    conversation_ids: List[int] = Field(..., min_length=1)


class TaskStatusRequest(BaseModel):
    status: Literal["PENDING", "DONE", "SKIPPED"]
    # 每日任务按天打卡时指定的日期（ISO 日期，缺省=今天）；非每日任务忽略
    checkin_date: Optional[str] = None


class ScaleDraftRequest(BaseModel):
    """量表草稿保存：answers 为题号→作答值，允许部分填写。"""
    answers: Dict[str, Any] = Field(default_factory=dict)


class ScaleSubmitRequest(BaseModel):
    """量表最终提交：需覆盖全部必填项，服务端再次校验。"""
    answers: Dict[str, Any] = Field(default_factory=dict)


class ScaleReviewRequest(BaseModel):
    """医生对 LLM/变更后的量表执行显式临床审核。"""

    approved: bool
    note: str = Field(default="", max_length=1000)


class DoctorSwitchRequest(BaseModel):
    """医生身份切换（演示阶段无密码）：doctor_id 传空表示退出医生身份。"""
    doctor_id: Optional[int] = None


class PlanEditSubmitRequest(BaseModel):
    """医生编辑提交：changes 为字段 key -> 编辑值，opinion_html 为富文本意见。"""
    changes: Dict[str, Any] = Field(default_factory=dict)
    opinion_html: Optional[str] = None


class DoctorAuthorizeRequest(BaseModel):
    """负责医生授权其他医生参与编辑。"""
    doctor_id: int


class AgentRunResponse(BaseModel):
    success: bool
    trace_id: str
    patient_pk: int
    plan_id: int
    ooh_plan_id: Optional[int] = None
    title: str
    task_count: int
    structured_file: str
    plan_file: str
    task_file: str
    loop_log: List[Dict[str, Any]]
    high_risk_diseases: List[Dict[str, Any]] = []


class DashboardResponse(BaseModel):
    patient: Dict[str, Any]
    weather: Dict[str, Any]
    high_risk_diseases: List[Dict[str, Any]]
    pending_tasks: List[Dict[str, Any]]
    done_tasks: List[Dict[str, Any]]
    latest_plan: Optional[Dict[str, Any]] = None
    conversation_id: Optional[int] = None
