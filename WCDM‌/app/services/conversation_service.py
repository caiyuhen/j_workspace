"""
对话服务：患者会话消息持久化 + 带患者上下文的 LLM 问答（RAG）。

上下文组装（Hermes Prompt 快照的 Context 层）：患者身份、高风险疾病、
最近计划标题、今日任务，连同历史消息一起发给大模型。
"""
from __future__ import annotations

import logging
import re
import uuid
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import UploadFile
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.adapters.llm.client import LLMClient, LLMError
from app.config import settings
from app.db.models import (
    Attachment,
    Conversation,
    HealthPlan,
    Message,
    Patient,
    ScaleDefinition,
    ScaleSubmission,
    Task,
)
from app.services import monitor_service, task_service

logger = logging.getLogger(__name__)

# 聊天附件白名单（与前端 accept 保持一致，后端为权威校验）
ALLOWED_ATTACH_SUFFIXES = {".docx", ".pdf", ".jpg", ".jpeg", ".png", ".md", ".txt"}
MAX_ATTACH_BYTES = 20 * 1024 * 1024
_INVALID_FS_CHARS = re.compile(r"[^\w.\-\u4e00-\u9fff]+")


def _attachment_dir() -> Path:
    path = settings.project_root / "data" / "attachments"
    path.mkdir(parents=True, exist_ok=True)
    return path


async def save_and_upload_attachment(upload: UploadFile, llm: Optional[LLMClient] = None) -> Dict[str, str]:
    """落盘聊天附件并转传大模型网关做解析与 RAG 索引，返回 {file_name, file_path}。"""
    llm = llm or LLMClient()
    filename = upload.filename or "attachment"
    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED_ATTACH_SUFFIXES:
        raise ValueError(f"不支持的文件类型：{suffix or '未知'}（仅支持 docx/PDF/jpg/png/md/txt）")

    data = await upload.read()
    if not data:
        raise ValueError("上传文件为空")
    if len(data) > MAX_ATTACH_BYTES:
        raise ValueError("文件超过 20MB 限制")

    safe_name = _INVALID_FS_CHARS.sub("_", Path(filename).name).strip("_") or f"file{suffix}"
    # 加随机前缀避免同名覆盖，同时保留原始文件名便于识别
    stored_name = f"{uuid.uuid4().hex[:8]}_{safe_name}"
    dest = _attachment_dir() / stored_name
    dest.write_bytes(data)

    try:
        up = llm.upload_material(dest)
    except LLMError as e:
        logger.warning("附件转传网关失败: %s", e)
        raise RuntimeError(f"附件上传大模型网关失败: {e}") from e
    file_path = up.get("file_path") or (up.get("file_paths") or [None])[0]
    if not file_path:
        raise RuntimeError("网关未返回附件 file_path")
    return {"file_name": Path(filename).name, "file_path": file_path}


def get_or_create_conversation(db: Session, patient_pk: int) -> Conversation:
    convo = (
        db.query(Conversation)
        .filter(Conversation.patient_id == patient_pk)
        .order_by(Conversation.id.desc())
        .first()
    )
    if convo is None:
        convo = Conversation(patient_id=patient_pk, title="全病程管理助手")
        db.add(convo)
        db.commit()
        db.refresh(convo)
    return convo


def list_conversations(db: Session, patient_pk: int) -> List[tuple[Conversation, int]]:
    """列出患者全部会话（最近优先），并携带各会话消息条数。"""
    rows = (
        db.query(Conversation, func.count(Message.id))
        .outerjoin(Message, Message.conversation_id == Conversation.id)
        .filter(Conversation.patient_id == patient_pk)
        .group_by(Conversation.id)
        .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
        .all()
    )
    return [(convo, count) for convo, count in rows]


def create_conversation(db: Session, patient_pk: int, title: Optional[str] = None) -> Conversation:
    """新建一个空会话。"""
    convo = Conversation(
        patient_id=patient_pk,
        title=(title or "").strip() or "新对话",
    )
    db.add(convo)
    db.commit()
    db.refresh(convo)
    return convo


def get_conversation(db: Session, conversation_id: int, patient_pk: int) -> Optional[Conversation]:
    """按 ID 取会话，并校验归属当前患者；不存在或越权返回 None。"""
    return (
        db.query(Conversation)
        .filter(Conversation.id == conversation_id, Conversation.patient_id == patient_pk)
        .first()
    )


def delete_conversations(db: Session, patient_pk: int, conversation_ids: List[int]) -> List[int]:
    """按归属校验后级联删除会话及其消息、附件记录，返回实际删除的会话 id。

    Conversation/Message、Conversation/Attachment 外键均未配置 ondelete/级联，
    因此必须先删子表（message、attachment）再删会话本身，否则触发外键约束。
    仅删除属于当前患者的会话；越权或不存在的 id 被忽略，不影响其余删除。
    """
    ids = [int(x) for x in dict.fromkeys(conversation_ids or [])]
    if not ids:
        return []
    owned = (
        db.query(Conversation)
        .filter(Conversation.patient_id == patient_pk, Conversation.id.in_(ids))
        .all()
    )
    owned_ids = [c.id for c in owned]
    if not owned_ids:
        return []
    # 顺序严格为 子表(attachment/message) -> 会话，规避外键约束
    db.query(Attachment).filter(Attachment.conversation_id.in_(owned_ids)).delete(
        synchronize_session=False
    )
    db.flush()
    db.query(Message).filter(Message.conversation_id.in_(owned_ids)).delete(
        synchronize_session=False
    )
    db.flush()
    db.query(Conversation).filter(Conversation.id.in_(owned_ids)).delete(
        synchronize_session=False
    )
    db.commit()
    return owned_ids


def delete_conversation(db: Session, patient_pk: int, conversation_id: int) -> bool:
    """删除单个会话；会话不存在或不属于当前患者返回 False。"""
    return bool(delete_conversations(db, patient_pk, [conversation_id]))


def list_messages(db: Session, conversation_id: int, limit: int = 50) -> List[Message]:
    return (
        db.query(Message)
        .filter(Message.conversation_id == conversation_id)
        .order_by(Message.id.asc())
        .limit(limit)
        .all()
    )


def _build_context(db: Session, patient: Patient) -> str:
    lines = [f"患者：{patient.name}（OOH ID {patient.ooh_patient_id}）"]
    if patient.diseases:
        lines.append("疾病史：" + "、".join(map(str, patient.diseases)))
    plan = (
        db.query(HealthPlan)
        .filter(HealthPlan.patient_id == patient.id)
        .order_by(HealthPlan.id.desc())
        .first()
    )
    if plan:
        lines.append(f"当前健康管理计划：{plan.title}（{plan.status}）")
        risks = plan.risk_identification
        if risks:
            lines.append("风险识别：" + str(risks)[:300])
    pending, _done = task_service.list_tasks_by_patient(
        db, patient.id, plan_id=(plan.id if plan else None), today_only=True
    )
    if pending:
        # 与左侧「管理任务」同源（最新计划中今天的未完成任务），给出完整明细而非仅标题，
        # 保证对话回答今日任务重点时与页面清单逐条一致
        lines.append(f"今日待办任务（共 {len(pending)} 条，与患者端管理任务清单一致）：")
        for idx, t in enumerate(pending, 1):
            must = "必做" if t.is_must else "选做"
            parts = [f"{idx}. 【{must}】{t.title}"]
            if t.frequency:
                parts.append(f"频次：{t.frequency}")
            if t.content:
                parts.append(f"说明：{t.content}")
            if t.period_key:
                parts.append(f"执行日期：{t.period_key}")
            lines.append("；".join(parts))
    else:
        lines.append("待办任务：当前管理任务清单为空，患者尚未生成任何待办任务。")
    return "\n".join(lines)


# 健康评估纳入近期监测记录的条数上限与时间窗口
_MONITOR_RECENT_LIMIT = 5
_MONITOR_RECENT_DAYS = 14


def _format_recent_monitor_records(db: Session, patient_pk: int) -> str:
    """组装患者近期「监测记录表」实测值数据块，供健康评估类问题引用。

    仅取监测记录表（form_kind=monitor）的已提交记录，不含 HADS 等心理量表；
    字段标签/单位/单选文案均从 scale_definition 还原，保证模型读到的是可理解的实测值。
    无任何提交时返回空串，由调用方决定是否拼入 prompt。
    """
    submissions = (
        db.query(ScaleSubmission)
        .filter(
            ScaleSubmission.patient_id == patient_pk,
            ScaleSubmission.status == "SUBMITTED",
        )
        .order_by(ScaleSubmission.submitted_at.desc())
        .all()
    )
    # 一次性预取相关定义，避免逐条查询
    definition_ids = {s.scale_id for s in submissions}
    definitions = {
        d.id: d
        for d in db.query(ScaleDefinition)
        .filter(ScaleDefinition.id.in_(definition_ids))
        .all()
    } if definition_ids else {}

    blocks: List[str] = []
    cutoff = date.today() - timedelta(days=_MONITOR_RECENT_DAYS)
    for sub in submissions:
        definition = definitions.get(sub.scale_id)
        if not monitor_service.is_monitor_definition(definition):
            continue  # 跳过心理量表等非监测记录
        sub_date = (sub.submitted_at or sub.created_at).date()
        if sub_date < cutoff:
            continue  # 仅保留近 14 天
        if not sub.answers:
            continue

        fields = definition.schema.get("fields", [])
        meta = {
            f.get("code"): (f.get("label"), f.get("unit"), f.get("type"), f.get("options"))
            for f in fields
        }
        lines = [f"- 监测日期 {sub_date.isoformat()}："]
        for code, raw in sub.answers.items():
            label, unit, ftype, options = meta.get(code, (code, None, None, None))
            value = raw
            if ftype == "single" and options:
                match = next((o.get("label") for o in options if o.get("value") == raw), raw)
                value = match
            unit_suffix = f" {unit}" if unit else ""
            lines.append(f"  · {label}：{value}{unit_suffix}")
        blocks.append("\n".join(lines))
        if len(blocks) >= _MONITOR_RECENT_LIMIT:
            break

    if not blocks:
        return ""
    return (
        "\n\n# 近期监测记录实测值（系统从监测记录表实时提取，均为患者真实录入，"
        f"覆盖近 {_MONITOR_RECENT_DAYS} 天、最多 {_MONITOR_RECENT_LIMIT} 次，必须原样引用，禁止改写或估算）\n"
        + "\n".join(blocks)
        + "\n请优先基于上述实测体征评估健康风险；对明显异常值（如血压≥160/100mmHg、体温≥38.5℃等）"
        "必须明确点名并给出就医警示，不得在已有实测数据时仍称「缺乏监测记录」。"
    )


# 任务完成情况评估意图关键词（命中任一即视为完成评估类问题）
_COMPLETION_KEYWORDS = (
    "完成情况", "完成度", "完成率", "任务完成", "打卡情况", "执行情况",
    "做得怎么样", "完成得怎么样", "任务进度", "完成统计", "评估任务",
)


def _is_completion_query(text: str) -> bool:
    return any(kw in (text or "") for kw in _COMPLETION_KEYWORDS)


def _format_stats_for_prompt(stats: Dict[str, Any]) -> str:
    """把完成统计渲染为 LLM 可直接引用的权威数据块。"""
    if stats["total"] == 0:
        return "当前计划没有任何任务，无法评估完成情况。"
    # 完成率为加权口径：每日任务按「已打卡天数/执行期天数」计入，普通任务按是否完成计入；
    # 跳过任务不参与完成率分母。计数（已完成/待完成/已跳过）仍按任务条数统计。
    lines = [
        f"以下统计口径为全部 {stats['total']} 条任务（必做+选做，不是只算必做）："
        f"已整体完成 {stats['done']} 条、待完成 {stats['pending']} 条、"
        f"已跳过 {stats['skipped']} 条，总完成率 {stats['completion_rate']}%"
        f"（每日任务按已打卡天数占执行期的比例加权，未打满也计入部分进度）；"
        f"其中必做任务 {stats['must_done']}/{stats['must_total']} 条整体完成"
        f"（加权完成率 {stats['must_rate']}%）"
        + (
            f"，选做任务 {stats.get('opt_done', 0)}/{stats.get('opt_total', 0)} 条整体完成"
            f"（加权完成率 {stats.get('opt_rate', 0.0)}%）。"
            if stats.get("opt_total")
            else "，本计划无选做任务。"
        ),
        "按分类统计（完成率同样按打卡天数加权，覆盖必做与选做）：",
    ]
    for c in stats["by_category"]:
        lines.append(
            f"- {c['name']}：{c['done']}/{c['total']} 条整体完成，"
            f"待完成 {c['pending']}，加权完成率 {c['rate']}%"
        )
    return "\n".join(lines)


# 任务执行分步向导意图关键词（命中任一即拉起分步向导）
_WIZARD_KEYWORDS = (
    "分步向导", "分步执行", "一步步做", "一步一步", "带我做", "带我执行",
    "开始执行任务", "执行任务", "开始打卡", "逐步", "跟着做",
)


def _is_wizard_query(text: str) -> bool:
    return any(kw in (text or "") for kw in _WIZARD_KEYWORDS)


# 历史/指定日期任务查询：必须同时含「日期指向词」和「任务/打卡类词」，避免误判
_HISTORY_DATE_WORDS = ("昨天", "前天", "今天", "大前天", "明天")
_HISTORY_TASK_WORDS = ("任务", "待办", "打卡", "要做", "做了", "没做", "未完成", "完成了")
_ABS_DATE_RE = re.compile(r"(\d{4})[-/年.](\d{1,2})[-/月.](\d{1,2})")
_MD_DATE_RE = re.compile(r"(?<!\d)(\d{1,2})月(\d{1,2})[日号]")


def _parse_target_date(text: str) -> Optional[date]:
    """从问题中解析目标日期：支持昨天/前天/大前天/今天/明天与显式日期，解析不到返回 None。"""
    today = date.today()
    if "大前天" in text:
        return today - timedelta(days=3)
    if "前天" in text:
        return today - timedelta(days=2)
    if "昨天" in text:
        return today - timedelta(days=1)
    if "明天" in text:
        return today + timedelta(days=1)
    if "今天" in text:
        return today
    m = _ABS_DATE_RE.search(text or "")
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    m = _MD_DATE_RE.search(text or "")
    if m:
        try:
            return date(today.year, int(m.group(1)), int(m.group(2)))
        except ValueError:
            return None
    return None


def _is_history_task_query(text: str) -> bool:
    """识别「昨天/某天的任务」类查询：含日期指向、含任务类词，且明确指向某一天（非泛泛的今天任务）。"""
    text = text or ""
    has_date_word = any(w in text for w in _HISTORY_DATE_WORDS) or bool(
        _ABS_DATE_RE.search(text) or _MD_DATE_RE.search(text)
    )
    has_task_word = any(w in text for w in _HISTORY_TASK_WORDS)
    # 「今天的任务」走原有 _build_context 待办逻辑，不归历史查询
    points_past_or_specific = ("今天" not in text) and has_date_word
    return has_date_word and has_task_word and points_past_or_specific


def _parse_completion_range(text: str) -> Optional[Dict[str, str]]:
    """解析完成情况类问题的时间范围，返回 {start,end,label}（均为 ISO 日期），无时间词返回 None。

    支持：上周/本周/近7天(最近7天)/某天（复用 _parse_target_date）。
    「上周/本周」按自然周（周一~周日）计算。
    """
    text = text or ""
    today = date.today()
    this_mon = today - timedelta(days=today.weekday())  # 本周一

    if "上周" in text:
        start = this_mon - timedelta(days=7)
        end = this_mon - timedelta(days=1)
        label = f"上周（{start.isoformat()} ~ {end.isoformat()}）"
    elif "本周" in text or "这周" in text or "这个星期" in text:
        start = this_mon
        end = this_mon + timedelta(days=6)
        label = f"本周（{start.isoformat()} ~ {end.isoformat()}）"
    elif "近7天" in text or "最近7天" in text or "近七天" in text or "最近一周" in text:
        start = today - timedelta(days=6)
        end = today
        label = f"近 7 天（{start.isoformat()} ~ {end.isoformat()}）"
    else:
        day = _parse_target_date(text)
        if day is None:
            return None
        start, end, label = day, day, f"{day.isoformat()}（星期{'一二三四五六日'[day.weekday()]}）"
    return {"start": start.isoformat(), "end": end.isoformat(), "label": label}


_STATUS_LABEL = {"DONE": "已完成", "PENDING": "待完成", "SKIPPED": "已跳过"}


def _format_history_tasks_for_prompt(target: date, tasks: List[Any]) -> str:
    """把指定日期的跨计划任务渲染为 LLM 权威数据块，逐条标注真实状态。"""
    header = f"目标日期：{target.isoformat()}（星期{'一二三四五六日'[target.weekday()]}）"
    if not tasks:
        return (
            header + "\n该日期在全部管理计划中都没有任何任务（含跨天区间任务），"
            "请如实告知当天没有安排任务，不要编造，并可提示最近一次有任务的日期。"
        )
    done = sum(1 for t in tasks if t.status == "DONE")
    pending = sum(1 for t in tasks if t.status == "PENDING")
    skipped = sum(1 for t in tasks if t.status == "SKIPPED")
    lines = [
        header,
        f"当天任务共 {len(tasks)} 条（跨全部计划，含执行期覆盖当天的跨天任务）："
        f"已完成 {done} 条、待完成 {pending} 条、已跳过 {skipped} 条。逐条明细：",
    ]
    for idx, t in enumerate(tasks, 1):
        must = "必做" if t.is_must else "选做"
        label = _STATUS_LABEL.get(t.status, t.status)
        lines.append(
            f"{idx}. 【{must}】{t.title}（{t.category or '未分类'}）— 状态：{label}"
            f"；执行日期：{t.period_key}"
        )
    return "\n".join(lines)


def chat(
    db: Session,
    patient: Patient,
    user_text: str,
    conversation_id: Optional[int] = None,
    file_paths: Optional[List[str]] = None,
    llm: Optional[LLMClient] = None,
) -> Dict[str, Any]:
    llm = llm or LLMClient()
    file_paths = file_paths or []
    if conversation_id is not None:
        convo = get_conversation(db, conversation_id, patient.id)
        if convo is None:
            raise ValueError("会话不存在或不属于当前患者")
    else:
        convo = get_or_create_conversation(db, patient.id)

    # 空会话（无任何消息）用首条用户消息自动命名，截断到 24 字
    had_messages = (
        db.query(Message.id).filter(Message.conversation_id == convo.id).first()
        is not None
    )

    # 存用户消息
    db.add(Message(conversation_id=convo.id, role="user", content=user_text))
    if not had_messages:
        convo.title = (user_text or "新对话").strip()[:24] or "新对话"
    db.commit()

    # 组装历史（最近 10 条）
    history_msgs = list_messages(db, convo.id, limit=11)[:-1]
    history = [{"role": m.role, "content": m.content or ""} for m in history_msgs
               if m.role in ("user", "assistant")]

    context = _build_context(db, patient)
    # 近期监测记录表实测值（体征/体重/血压等真实录入），供健康评估类问题引用
    monitor_block = _format_recent_monitor_records(db, patient.id)

    # 分步向导意图优先判定，避免与完成评估的「执行情况」等关键词撞车
    is_wizard = _is_wizard_query(user_text)

    # 任务完成情况评估：优先级高于普通历史任务查询（「上周完成情况」含完成词，归此路并出图表）
    is_completion = (not is_wizard) and _is_completion_query(user_text)
    # 完成评估的时间范围（上周/本周/近7天/某天）；无时间词则为 None，统计整个最新计划
    completion_range = _parse_completion_range(user_text) if is_completion else None

    # 历史/指定日期任务查询（如「昨天未完成的任务」）：解析日期，跨全部计划取当天任务
    is_history = (not is_wizard) and (not is_completion) and _is_history_task_query(user_text)
    target_date = _parse_target_date(user_text) if is_history else None

    # 任务完成情况评估：取与「管理任务」同源的权威统计，供 LLM 引用并随响应返回给前端画图表
    completion_stats = None
    stats_block = ""
    if is_completion:
        if completion_range:
            completion_stats = task_service.build_completion_stats(
                db, patient.id,
                range_start=completion_range["start"], range_end=completion_range["end"],
            )
            range_note = f"统计时间范围：{completion_range['label']}（仅统计该范围内、当时生效计划的任务）。"
        else:
            completion_stats = task_service.build_completion_stats(db, patient.id)
            range_note = "统计范围：当前最新有效计划的全部任务。"
        stats_block = (
            "\n\n# 任务完成情况权威统计（以下数据为系统从任务表实时统计，"
            "必须原样引用，禁止改写数字或自行估算）\n"
            + range_note + "\n"
            + _format_stats_for_prompt(completion_stats)
        )
        if completion_range:
            completion_stats["range_label"] = completion_range["label"]

    # 指定日期任务的权威数据块：逐条带真实状态，供 LLM 原样引用
    history_block = ""
    if is_history and target_date is not None:
        day_tasks = task_service.list_tasks_by_date(db, patient.id, target_date.isoformat())
        history_block = (
            "\n\n# 指定日期任务权威数据（系统从任务表实时查询，跨全部计划，"
            "必须原样引用，禁止改写状态或自行估算）\n"
            + _format_history_tasks_for_prompt(target_date, day_tasks)
        )

    # 任务执行分步向导：取最新计划待办任务（与左侧同源），随响应返回前端渲染可交互向导卡片
    wizard = None
    wizard_block = ""
    if is_wizard:
        wizard = task_service.build_wizard_steps(db, patient.id)
        if wizard["total"]:
            wizard_lines = [f"当前共有 {wizard['total']} 条待办任务，将由系统分步向导引导执行："]
            for idx, s in enumerate(wizard["steps"], 1):
                must = "必做" if s["is_must"] else "选做"
                wizard_lines.append(f"{idx}. 【{must}】{s['title']}（{s['category']}）")
            wizard_block = (
                "\n\n# 分步向导任务清单（系统已据此渲染可交互向导卡片，"
                "步骤与按钮由系统生成）\n" + "\n".join(wizard_lines)
            )
        else:
            wizard_block = (
                "\n\n# 分步向导任务清单\n当前没有任何待办任务，无法启动分步向导，"
                "请提示患者先生成或刷新健康管理计划。"
            )

    attachment_note = ""
    if file_paths:
        attachment_note = (
            f"\n\n# 用户附件（共 {len(file_paths)} 个，已通过 RAG 接入）\n"
            "请先阅读理解附件全部内容，再结合附件与患者病情回答；"
            "附件中与问题无关的内容不要臆测，无法从附件得出的结论需明确说明。\n"
            + "\n".join(f"- {fp}" for fp in file_paths)
        )
    prompt = (
        f"# 患者上下文\n{context}\n\n"
        f"# 用户问题\n{user_text}{stats_block}{monitor_block}{history_block}{wizard_block}{attachment_note}\n\n"
        "请结合患者病情与管理计划，用通俗、可执行的中文回答，不编造检验数值。\n\n"
        "# 任务类问题的回答规则（必须遵守）\n"
        "当用户询问今天的任务、任务重点、要做什么、打卡事项等任务相关内容时：\n"
        "1. 必须以上下文「待办任务」清单为唯一依据，逐条回答，任务名称、条数与清单完全一致，"
        "必做任务优先列出并标注；不得新增清单之外的任务，也不得遗漏清单中的任务。\n"
        "2. 每条任务可结合病情与检索资料补充执行方法、注意事项，但补充内容不得改变或替代任务本身。\n"
        "3. 若待办任务清单为空，明确告知当前没有待办任务并建议先生成管理计划，禁止凭空编造任务。\n"
        "4. 非任务类问题按上下文与检索资料正常回答，不受上述规则限制。\n\n"
        "# 任务完成情况评估规则（当上方提供了权威统计时必须遵守）\n"
        "1. 开头先给出总体完成率与必做任务完成情况，数字必须与权威统计完全一致；"
        "若数据块注明了「统计时间范围」，必须明确说明这是哪个时间段（如「上周 2026-11-16 ~ 2026-11-22」）的结果，"
        "禁止笼统称为「本周/当前」，也禁止引用该范围之外的任务。\n"
        "2. 按分类点评完成情况，指出完成好的方面与待完成任务，给出下一步可执行建议。\n"
        "3. 若任务总数为 0，说明该时间范围内没有任务，并建议先生成管理计划或换一个时间段。\n"
        "4. 只输出文字评估，不要输出图表或 JSON，图表由系统另行渲染。\n\n"
        "# 任务执行分步向导规则（当上方提供了分步向导任务清单时必须遵守）\n"
        "1. 用简短鼓励性语言开场，说明将引导患者一步步完成今日任务，步骤卡片与按钮由系统渲染，"
        "你不要自行罗列带序号的步骤 JSON 或伪造操作按钮。\n"
        "2. 可结合病情给出整体执行顺序建议（如先做必做、量力而行），但任务名称与条数必须与清单一致，"
        "不得新增或遗漏。\n"
        "3. 若清单提示没有待办任务，明确告知当前没有待办任务，并建议先生成或刷新健康管理计划。\n\n"
        "# 指定日期任务查询规则（当上方提供了「指定日期任务权威数据」时必须遵守）\n"
        "1. 严格按权威数据回答该日期的任务，逐条列出并标注真实状态（已完成/待完成/已跳过），"
        "任务名称、条数、状态必须与数据完全一致，禁止改写状态或编造任务。\n"
        "2. 若用户问的是「未完成的任务」，只重点列出状态为待完成（PENDING）的条目；"
        "若该日期没有待完成任务，明确说明当天任务均已完成或已跳过，不要回答「暂无待办任务记录」。\n"
        "3. 跨天区间任务在其执行期内每天都应视为当天有效任务，按数据中的状态如实说明。\n"
        "4. 若权威数据显示该日期没有任何任务，如实告知当天没有安排任务，不要凭空编造。"
    )
    body = llm.chat(
        prompt,
        session_id=f"wcdm-chat-{patient.ooh_patient_id}-{convo.id}",
        history=history,
        file_paths=file_paths or None,
    )
    reply = llm.extract_text(body)
    rag_meta = body.get("rag_meta")

    msg = Message(
        conversation_id=convo.id, role="assistant", content=reply,
        rag_meta=rag_meta,
    )
    db.add(msg)
    db.commit()
    db.refresh(msg)
    return {
        "conversation_id": convo.id,
        "message_id": msg.id,
        "reply": reply,
        "rag_meta": rag_meta,
        "file_paths": file_paths,
        "completion_stats": completion_stats,
        "wizard": wizard,
    }
