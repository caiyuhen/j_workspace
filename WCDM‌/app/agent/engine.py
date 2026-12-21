"""
Hook+Loop Agent 编排引擎（Hermes Agent Loop 落地）。

完整链路（对应用户需求 2、3）：
  入口适配  : OOH 拉取患者 4 类数据快照
  Hook(前置): 身份守卫，只采信本人身份字段，拦截串患者数据
  Loop ①   : LLM(RAG) 结构化 → 落盘 JSON 附件 → upload_material 回传 RAG
  Loop ②   : LLM(RAG) 生成五区块计划 → PlanValidationHook 校验
             不通过则带反馈重试（max plan_validation_retries 次，受 max_loop_cycles 约束）
  Loop ③   : LLM 按短期目标生成每日任务 → 结构校验
  产物     : 结构化画像 / 计划 JSON / 任务 JSON 全部返回，由 service 层落库与回推 OOH

引擎本身不直接写业务库，通过 audit_hook 记录编排过程，持久化交给 services 层。
"""
from __future__ import annotations

import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from app.adapters.llm.client import LLMClient
from app.adapters.ooh.client import OOHClient, OOHError
from app.agent.hooks.audit import AuditHook
from app.agent.hooks.identity import IdentityGuardHook
from app.agent.hooks.plan_validation import PlanValidationHook
from app.agent.hooks.task_validation import TaskValidationHook
from app.agent import prompts
from app.config import settings

logger = logging.getLogger(__name__)


@dataclass
class AgentRunResult:
    trace_id: str
    patient_id: int
    identity: Dict[str, Any]
    structured: Dict[str, Any]
    structured_file: str
    attachment_file: str
    plan: Dict[str, Any]
    plan_file: str
    tasks: List[Dict[str, Any]]
    task_file: str
    measured_baseline_codes: List[str]
    loop_log: List[Dict[str, Any]] = field(default_factory=list)
    rag_meta: List[Dict[str, Any]] = field(default_factory=list)
    measured_facts: List[Dict[str, Any]] = field(default_factory=list)
    fetch_status: Dict[str, str] = field(default_factory=dict)
    fetch_errors: Dict[str, str] = field(default_factory=dict)


class AgentEngine:
    def __init__(
        self,
        ooh: Optional[OOHClient] = None,
        llm: Optional[LLMClient] = None,
        audit_hook: Optional[AuditHook] = None,
    ):
        self.ooh = ooh or OOHClient()
        self.llm = llm or LLMClient()
        self.audit = audit_hook
        self.identity_hook = IdentityGuardHook()
        self.plan_hook = PlanValidationHook()
        self.task_hook = TaskValidationHook()
        self.max_cycles = settings.agent.max_loop_cycles
        self.plan_retries = settings.agent.plan_validation_retries

    def _load_prior_scales(self, ooh_patient_id: int) -> List[Dict[str, Any]]:
        """按 OOH 患者号解析本地患者，读取其最近已提交量表结果（新周期计划依据）。

        引擎本身不持有请求级 session，这里用短生命周期 session 只读查询；
        任何异常都不应阻断主流程，查询失败返回空列表。
        """
        try:
            from app.db.connection import SessionLocal
            from app.services import patient_service, scale_service

            with SessionLocal() as db:
                patient = patient_service.get_by_ooh_id(db, ooh_patient_id)
                if patient is None:
                    return []
                return scale_service.latest_submissions_for_patient(db, patient.id)
        except Exception as e:  # 历史量表仅作增强上下文，缺失不阻断
            logger.warning("读取历史量表结果失败: %s", e, exc_info=True)
            return []

    def _load_identity_expectations(self, ooh_patient_id: int) -> Dict[str, str]:
        """读取本地已登记身份因子，供跨来源核验；查询失败时保持缺失并由守卫决定是否拦截。"""
        try:
            from app.db.connection import SessionLocal
            from app.services import patient_service

            with SessionLocal() as db:
                patient = patient_service.get_by_ooh_id(db, ooh_patient_id)
                if patient is None:
                    return {}
                return {
                    key: value
                    for key, value in (
                        ("expected_name", patient.name),
                        ("expected_phone", patient.phone),
                    )
                    if value
                }
        except Exception as e:
            logger.warning("读取本地身份核验因子失败: %s", e, exc_info=True)
            return {}

    def _log(self, trace_id: str, stage: str, status: str, detail: str = "",
             payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        entry = {"ts": datetime.now().isoformat(timespec="seconds"),
                 "stage": stage, "status": status, "detail": detail}
        logger.info("[%s] %s | %s | %s", trace_id, stage, status, detail)
        if self.audit:
            self.audit.record(action=f"{stage}:{status}", detail=detail,
                              payload=payload, hook=stage)
        return entry

    def _dump_json(self, patient_id: int, trace_id: str, name: str, data: Any) -> Path:
        out_dir = settings.agent.structured_path / str(patient_id)
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"{trace_id[:8]}_{name}.json"
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        return path

    @staticmethod
    def _render_markdown(data: Any, level: int = 1) -> str:
        """把结构化 JSON 渲染为网关可接受的 Markdown 附件（.json 不被 /upload_material 支持）。"""
        lines: List[str] = []

        def walk(node: Any, lv: int, key_hint: str = "") -> None:
            if node is None:
                lines.append(f"{'  ' * (lv - 1)}- {key_hint or '值'}：无数据（null）")
                return
            if isinstance(node, dict):
                for k, v in node.items():
                    title = str(k)
                    if isinstance(v, (dict, list)):
                        lines.append(f"{'#' * min(lv, 6)} {title}")
                        walk(v, lv + 1)
                    else:
                        shown = "无数据（null）" if v is None else v
                        lines.append(f"- **{title}**：{shown}")
            elif isinstance(node, list):
                if not node:
                    lines.append("- （空）")
                for idx, item in enumerate(node, 1):
                    if isinstance(item, (dict, list)):
                        if key_hint:
                            lines.append(f"{'#' * min(lv, 6)} {key_hint} {idx}")
                        walk(item, lv + 1)
                    else:
                        lines.append(f"- {item}")
            else:
                lines.append(f"- {key_hint or '值'}：{node}")

        walk(data, level)
        return "\n".join(lines)

    def _dump_markdown(self, patient_id: int, trace_id: str, name: str,
                       data: Any, title: str) -> Path:
        out_dir = settings.agent.structured_path / str(patient_id)
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"{trace_id[:8]}_{name}.md"
        body = f"# {title}\n\n> 患者 OOH 数据经大模型（RAG）结构化生成，trace_id={trace_id}\n\n"
        body += self._render_markdown(data, level=2)
        with open(path, "w", encoding="utf-8") as f:
            f.write(body)
        return path

    # ---------------------------------------------------------- 主流程
    def run(
        self,
        patient_id: int,
        progress: Optional[Callable[[str, str, str], None]] = None,
        trace_id: Optional[str] = None,
    ) -> AgentRunResult:
        trace_id = trace_id or uuid.uuid4().hex
        loop_log: List[Dict[str, Any]] = []
        rag_meta: List[Dict[str, Any]] = []

        def emit(stage: str, status: str, detail: str = "", **context: Any):
            loop_log.append(self._log(
                trace_id, stage, status, detail,
                payload=context or None,
            ))
            if progress:
                progress(stage, status, detail)

        # ===== 入口适配：拉取患者快照 =====
        ingest_started = time.perf_counter()
        emit("ingest", "start", f"拉取患者 {patient_id} OOH 数据")
        snapshot = self.ooh.fetch_patient_snapshot(patient_id)
        emit("ingest", "done",
             f"设备{len(snapshot.get('deviceData', []))}/量表{len(snapshot.get('surveyResults', {}))}/"
             f"任务方案{len(snapshot.get('taskCompletion', []))}/诊次{len(snapshot.get('diagnosisData', []))}",
             device_count=len(snapshot.get("deviceData", [])),
             survey_count=len(snapshot.get("surveyResults", {})),
             task_completion_count=len(snapshot.get("taskCompletion", [])),
             diagnosis_count=len(snapshot.get("diagnosisData", [])),
             fetch_status=dict(snapshot.get("fetchStatus") or {}),
             duration_ms=round((time.perf_counter() - ingest_started) * 1000, 3))

        if snapshot.get("fetchStatus", {}).get("diagnosisData") == "error":
            emit("identity_guard", "fail", "诊次身份数据拉取失败，无法完成核验")
            raise OOHError("诊次数据拉取失败，无法完成身份核验；请稍后重试")

        # ===== Hook 前置：身份守卫 =====
        identity_context = {
            "patient_id": patient_id,
            "allow_unverified": settings.agent.identity_allow_unverified,
            **self._load_identity_expectations(patient_id),
        }
        id_result = self.identity_hook.run(snapshot, identity_context)
        if not id_result.passed:
            emit("identity_guard", "fail", "; ".join(id_result.issues),
                 issues=id_result.issues, allow_unverified=identity_context["allow_unverified"])
            raise RuntimeError(f"身份守卫拦截：{id_result.feedback}")
        identity = id_result.data["identity"]
        emit("identity_guard", "pass", f"本人={identity.get('NAME')} 病种={identity.get('DISTYPE')}",
             issues=[], allow_unverified=identity_context["allow_unverified"])
        from app.agent.hooks.fact_registry import build_fact_registry

        measured_facts = build_fact_registry(snapshot)

        # ===== Loop ①：LLM(RAG) 结构化 + 最小结构校验重试 =====
        emit("structure", "start", "LLM+RAG 结构化患者画像")
        structure_started = time.perf_counter()
        structured: Dict[str, Any] = {}
        structure_feedback = ""
        for structure_attempt in range(1, self.plan_retries + 2):
            attempt_started = time.perf_counter()
            if structure_attempt == 1:
                structure_prompt = prompts.build_structured_prompt(snapshot, identity)
            else:
                structure_prompt = prompts.build_structured_retry_prompt(
                    structured, structure_feedback
                )
            try:
                structured_resp = self.llm.chat_json(
                    structure_prompt,
                    session_id=(
                        f"wcdm-{patient_id}-struct-{trace_id[:8]}-{structure_attempt}"
                    ),
                )
            except Exception as exc:
                emit(
                    "structure", "fail", f"第 {structure_attempt} 轮结构化生成异常：{exc}",
                    attempt=structure_attempt,
                    error_type=type(exc).__name__,
                    error=str(exc),
                    duration_ms=round((time.perf_counter() - attempt_started) * 1000, 3),
                )
                raise
            structured = structured_resp["data"]
            if structure_attempt == 1:
                rag_meta.append({"stage": "structure", **(structured_resp["raw"].get("rag_meta") or {})})

            structure_issues = []
            if not isinstance(structured, dict):
                structure_issues.append("结构化结果必须是 JSON 对象")
                structured = {}
            else:
                for key, expected_type in (
                    ("identity", dict),
                    ("diagnoses", list),
                    ("baselineMetrics", list),
                    ("dataGaps", list),
                ):
                    if not isinstance(structured.get(key), expected_type):
                        structure_issues.append(
                            f"{key} 缺失或类型错误，应为 {expected_type.__name__}"
                        )
            validation_duration_ms = round(
                (time.perf_counter() - attempt_started) * 1000, 3
            )
            if not structure_issues:
                emit(
                    "structure_validation", "pass",
                    f"第 {structure_attempt} 轮结构化画像校验通过",
                    attempt=structure_attempt,
                    issues=[],
                    duration_ms=validation_duration_ms,
                )
                break
            structure_feedback = "；".join(structure_issues)
            emit(
                "structure_validation",
                "fail",
                f"第 {structure_attempt} 轮：{structure_feedback}",
                attempt=structure_attempt,
                issues=structure_issues,
                duration_ms=validation_duration_ms,
            )
            if structure_attempt > self.plan_retries:
                raise RuntimeError(
                    f"结构化结果经 {structure_attempt} 轮仍未通过校验：{structure_issues}"
                )
        structured_file = self._dump_json(patient_id, trace_id, "structured", structured)
        # 网关 /upload_material 不接受 .json：JSON 本地留存，另渲染 Markdown 作为 RAG 附件
        attachment_file = self._dump_markdown(
            patient_id, trace_id, "structured_profile", structured,
            title=f"患者 {patient_id} 结构化健康画像",
        )
        emit(
            "structure", "done",
            f"画像落盘 {structured_file.name}，附件 {attachment_file.name}",
            attempts=structure_attempt,
            field_counts={
                key: len(structured.get(key) or [])
                for key in ("diagnoses", "baselineMetrics", "dataGaps")
            },
            duration_ms=round((time.perf_counter() - structure_started) * 1000, 3),
        )

        # 结构化附件上传 RAG，再以 file_paths 回传（需求 2 明确要求）
        file_paths: List[str] = []
        try:
            up = self.llm.upload_material(attachment_file)
            fp = up.get("file_path") or (up.get("file_paths") or [None])[0]
            if fp:
                file_paths = [fp]
            emit("attachment", "done", f"结构化附件已上传 RAG: {fp}")
        except Exception as e:
            # 附件上传失败不阻断：画像仍在 prompt 内联提供
            emit("attachment", "warn", f"附件上传失败，改用内联上下文: {e}")

        # 实测可得的基线指标 code，供计划校验 hook 判断“无数据不得编造”
        measured_codes = [m.get("code") for m in structured.get("baselineMetrics", [])
                          if isinstance(m, dict) and m.get("value") is not None]

        # ===== Loop ②：计划生成 + 校验反馈循环 =====
        attachment_note = f"结构化画像附件 file_path：{file_paths[0]}" if file_paths else ""
        plan: Dict[str, Any] = {}
        cycles = 0
        feedback = ""
        # 需求 7：读取本系统历史已提交量表结果，作为新周期计划/任务调整依据
        prior_scale_results = self._load_prior_scales(patient_id)
        plan_loop_started = time.perf_counter()
        while cycles < self.max_cycles:
            cycles += 1
            attempt_started = time.perf_counter()
            emit(
                "plan_generation", "start", f"第 {cycles} 轮生成计划",
                attempt=cycles,
                max_attempts=self.max_cycles,
                has_feedback=bool(feedback),
                prior_scale_count=len(prior_scale_results),
            )
            if cycles == 1:
                prompt = prompts.build_plan_prompt(
                    structured, attachment_note, prior_scale_results=prior_scale_results
                )
            else:
                prompt = prompts.build_plan_retry_prompt(
                    plan,
                    feedback,
                    structured=structured,
                    prior_scale_results=prior_scale_results,
                    measured_facts=measured_facts,
                )
            try:
                plan_resp = self.llm.chat_json(
                    prompt,
                    schema_hint=None,
                    session_id=f"wcdm-{patient_id}-plan-{trace_id[:8]}",
                    file_paths=file_paths or None,
                )
            except Exception as exc:
                emit(
                    "plan_generation", "fail", f"第 {cycles} 轮计划生成异常：{exc}",
                    attempt=cycles,
                    error_type=type(exc).__name__,
                    error=str(exc),
                    duration_ms=round((time.perf_counter() - attempt_started) * 1000, 3),
                )
                raise
            plan = plan_resp["data"]
            if cycles == 1:
                rag_meta.append({"stage": "plan", **(plan_resp["raw"].get("rag_meta") or {})})
            emit(
                "plan_generation", "received", f"第 {cycles} 轮计划模型已返回",
                attempt=cycles,
                is_object=isinstance(plan, dict),
                top_level_keys=sorted(plan.keys()) if isinstance(plan, dict) else [],
                duration_ms=round((time.perf_counter() - attempt_started) * 1000, 3),
            )

            validation_started = time.perf_counter()
            validation = self.plan_hook.run(
                {"planContent": plan},
                {
                    "patient_id": patient_id,
                    "measured_baseline_codes": measured_codes,
                    "snapshot": snapshot,
                    "facts": measured_facts,
                },
            )
            validation_duration_ms = round(
                (time.perf_counter() - validation_started) * 1000, 3
            )
            if validation.passed:
                emit(
                    "plan_validation", "pass", f"第 {cycles} 轮计划校验通过",
                    attempt=cycles,
                    issues=[],
                    duration_ms=validation_duration_ms,
                )
                # 补发计划生成完成事件，前端阶段才能从“运行中”翻为“完成”
                emit(
                    "plan_generation", "done", f"第 {cycles} 轮计划生成并校验通过",
                    attempt=cycles,
                    duration_ms=round((time.perf_counter() - plan_loop_started) * 1000, 3),
                )
                break
            emit(
                "plan_validation", "fail",
                f"第 {cycles} 轮问题: {'; '.join(validation.issues)}",
                attempt=cycles,
                issues=validation.issues,
                feedback=validation.feedback,
                duration_ms=validation_duration_ms,
            )
            feedback = validation.feedback
            if cycles > self.plan_retries:
                raise RuntimeError(f"计划经 {cycles} 轮仍未通过校验：{validation.issues}")
        else:
            raise RuntimeError("计划生成超过最大循环轮数")

        plan_file = self._dump_json(patient_id, trace_id, "plan", plan)

        # ===== Loop ③：分维度生成每日任务 + 每日维度校验，EVENT 单独生成 =====
        # 一次性让模型产出 7 天 × 多维度的大 JSON 易触发网关 180s 超时，
        # 故按适用维度逐次调用（每次仅 7 条同标题任务，负载约为原来的 1/5），
        # 复诊/复查等 EVENT 再单独一次调用；合并后过 TaskValidationHook 兜底。
        emit("task_generation", "start",
             f"按固定维度生成未来 {settings.agent.daily_task_days} 天每日任务")
        from app.agent.hooks.task_validation import (
            _applicable_dimensions,
            DIMENSION_GEN_META,
        )

        days = settings.agent.daily_task_days
        dimensions = _applicable_dimensions(plan)
        tasks: List[Dict[str, Any]] = []

        # 3.1 分维度生成 DAILY：每个维度内部带一次重试，单维度失败不拖垮整轮
        for dim_idx, (_dim_key, dim_label) in enumerate(dimensions, 1):
            category, goal_hint, is_must = DIMENSION_GEN_META[dim_label]
            dim_prompt = prompts.build_dimension_task_prompt(
                plan, structured, days, dim_label, category, goal_hint, is_must
            )
            dim_tasks: List[Dict[str, Any]] = []
            dim_started = time.perf_counter()
            for dim_attempt in (1, 2):
                attempt_started = time.perf_counter()
                emit(
                    "task_generation", "start",
                    f"{dim_label} 维度第 {dim_attempt} 轮生成每日任务",
                    scope="DAILY",
                    dimension=dim_label,
                    attempt=dim_attempt,
                    day_count=days,
                )
                try:
                    resp = self.llm.chat_json(
                        dim_prompt,
                        session_id=f"wcdm-{patient_id}-task-{trace_id[:8]}-d{dim_idx}-{dim_attempt}",
                        use_rag=False,
                        max_new_tokens=2048,
                    )
                    data = resp["data"]
                    cand = data.get("tasks", []) if isinstance(data, dict) else data
                    if isinstance(cand, list) and cand:
                        dim_tasks = cand
                        break
                    raise RuntimeError(f"{dim_label} 维度任务为空或结构非法")
                except Exception as e:
                    emit(
                        "task_generation", "warn" if dim_attempt < 2 else "fail",
                        f"{dim_label} 维度生成异常（{str(e)[:50]}）"
                        + ("，重试一次" if dim_attempt < 2 else ""),
                        scope="DAILY",
                        dimension=dim_label,
                        attempt=dim_attempt,
                        error_type=type(e).__name__,
                        error=str(e),
                        duration_ms=round((time.perf_counter() - attempt_started) * 1000, 3),
                    )
                    if dim_attempt >= 2:
                        raise
            emit(
                "task_generation", "done",
                f"{dim_label} 维度生成 {len(dim_tasks)} 条每日任务",
                scope="DAILY",
                dimension=dim_label,
                attempt=dim_attempt,
                task_count=len(dim_tasks),
                duration_ms=round((time.perf_counter() - dim_started) * 1000, 3),
            )
            tasks.extend(dim_tasks)

        # 3.2 单独生成复诊/复查 EVENT（无随访目标时返回空数组）
        event_started = time.perf_counter()
        emit(
            "task_generation", "start", "生成复诊/复查 EVENT 任务",
            scope="EVENT", attempt=1,
        )
        try:
            event_resp = self.llm.chat_json(
                prompts.build_event_task_prompt(plan, days),
                session_id=f"wcdm-{patient_id}-task-{trace_id[:8]}-event",
                use_rag=False,
                max_new_tokens=2048,
            )
            event_data = event_resp["data"]
            event_cand = event_data.get("tasks", []) if isinstance(event_data, dict) else event_data
            if isinstance(event_cand, list) and event_cand:
                tasks.extend(event_cand)
                event_count = len(event_cand)
            else:
                event_count = 0
            emit(
                "task_generation", "done",
                f"生成 {event_count} 条复诊/复查 EVENT 任务",
                scope="EVENT",
                attempt=1,
                task_count=event_count,
                duration_ms=round((time.perf_counter() - event_started) * 1000, 3),
            )
        except Exception as e:
            # EVENT 属增强项，失败不阻断每日任务主流程
            emit(
                "task_generation", "warn",
                f"EVENT 任务生成失败，已跳过：{str(e)[:60]}",
                scope="EVENT",
                attempt=1,
                skipped=True,
                error_type=type(e).__name__,
                error=str(e),
                duration_ms=round((time.perf_counter() - event_started) * 1000, 3),
            )

        # 3.3 合并后校验结构、日期与每日维度；失败时带反馈重试，耗尽则不返回任务。
        validation = None
        task_loop_started = time.perf_counter()
        for task_attempt in range(1, self.plan_retries + 2):
            validation_started = time.perf_counter()
            validation = self.task_hook.run(
                {"tasks": tasks},
                {"plan": plan, "days": days},
            )
            validation_duration_ms = round(
                (time.perf_counter() - validation_started) * 1000, 3
            )
            if validation.passed:
                applicable_dimensions = (validation.data or {}).get(
                    "applicable_dimensions", []
                )
                emit(
                    "task_validation", "pass",
                    "任务结构、日期与每日维度校验通过"
                    f"（{'、'.join(applicable_dimensions)}）",
                    attempt=task_attempt,
                    issues=[],
                    task_count=len(tasks),
                    applicable_dimensions=applicable_dimensions,
                    duration_ms=validation_duration_ms,
                )
                break
            emit(
                "task_validation",
                "fail",
                f"第 {task_attempt} 轮问题: {'; '.join(validation.issues)}",
                attempt=task_attempt,
                issues=validation.issues,
                feedback=validation.feedback,
                task_count=len(tasks),
                duration_ms=validation_duration_ms,
            )
            if task_attempt > self.plan_retries:
                raise RuntimeError(
                    f"任务经 {task_attempt} 轮仍未通过校验：{validation.issues}"
                )
            retry_resp = self.llm.chat_json(
                prompts.build_daily_task_retry_prompt(tasks, validation.feedback),
                session_id=(
                    f"wcdm-{patient_id}-task-{trace_id[:8]}-retry-{task_attempt}"
                ),
                use_rag=False,
                max_new_tokens=4096,
            )
            retry_data = retry_resp["data"]
            candidate = (
                retry_data.get("tasks", [])
                if isinstance(retry_data, dict)
                else retry_data
            )
            if not isinstance(candidate, list) or not candidate:
                raise RuntimeError("任务校验重试未返回非空 tasks 数组")
            tasks = candidate

        dims = (validation.data or {}).get("applicable_dimensions", [])

        task_file = self._dump_json(patient_id, trace_id, "tasks", {"tasks": tasks})
        emit(
            "task_generation", "done",
            f"生成 {len(tasks)} 条任务，落盘 {task_file.name}",
            scope="ALL",
            attempts=task_attempt,
            task_count=len(tasks),
            applicable_dimensions=dims,
            duration_ms=round((time.perf_counter() - task_loop_started) * 1000, 3),
        )

        return AgentRunResult(
            trace_id=trace_id,
            patient_id=patient_id,
            identity=identity,
            structured=structured,
            structured_file=str(structured_file),
            attachment_file=str(attachment_file),
            plan=plan,
            plan_file=str(plan_file),
            tasks=tasks,
            task_file=str(task_file),
            measured_baseline_codes=measured_codes,
            loop_log=loop_log,
            rag_meta=rag_meta,
            measured_facts=measured_facts,
            fetch_status=dict(snapshot.get("fetchStatus") or {}),
            fetch_errors=dict(snapshot.get("fetchErrors") or {}),
        )
