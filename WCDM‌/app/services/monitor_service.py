"""
监测记录表服务：为「监测」维度任务生成与任务正文监测项一一对应的结构化记录表。

与心理量表（HADS/PSQI/SYMPTOM）的区别：
- 心理量表：固定题库、单选题、按选项 value 求和计分并分级；
- 监测记录表：字段由任务正文动态生成，含数值/文本/单选异常项，不计分、不分级，
  提交后仅回显已填数据（form_kind="monitor"）。

零 DDL：复用 ScaleDefinition 表，用 schema["form_kind"]="monitor" 区分形态；
每个监测任务对应一份专属表单定义（code=MON-T{task_id}），按 code 幂等。
LLM 不可用时用本地规则解析正文兜底，保证流程不中断。
"""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.db.models import ScaleDefinition, Task

logger = logging.getLogger(__name__)

MONITOR_FORM_KIND = "monitor"
_MONITOR_CODE_PREFIX = "MON-T"

# 允许的字段类型与默认形态
_FIELD_TYPES = {"number", "text", "single"}

# 血压为「收缩压/舒张压」双值（如 120/80），number 框无法输入斜杠，必须用 text
_BP_KEYWORDS = ("血压", "blood_pressure", "bloodpressure", "_bp")

# 规则兜底：关键词 → 字段定义（按命中顺序生成，保证不重名）
_RULE_FIELDS: List[Dict[str, Any]] = [
    {
        "keywords": ("体重",),
        "field": {"code": "f_weight", "label": "体重", "type": "number", "unit": "kg", "required": True},
    },
    {
        "keywords": ("体温",),
        "field": {"code": "f_temp", "label": "体温", "type": "number", "unit": "℃", "required": True},
    },
    {
        "keywords": ("血压",),
        "field": {"code": "f_bp", "label": "血压", "type": "text", "unit": "mmHg", "required": True,
                  "placeholder": "收缩压/舒张压，如 120/80"},
    },
    {
        "keywords": ("血糖",),
        "field": {"code": "f_glucose", "label": "血糖", "type": "number", "unit": "mmol/L", "required": True},
    },
    {
        "keywords": ("腹围",),
        "field": {"code": "f_waist", "label": "腹围", "type": "number", "unit": "cm", "required": False},
    },
    {
        "keywords": ("腹部", "腹胀", "压痛", "反跳痛"),
        "field": {"code": "f_abdomen", "label": "腹部体征", "type": "text", "required": True,
                  "placeholder": "有无腹胀、压痛、反跳痛"},
    },
    {
        "keywords": ("大便", "黑便", "血便", "排便"),
        "field": {"code": "f_stool", "label": "大便次数及性状", "type": "text", "required": True,
                  "placeholder": "次数、性状，警惕黑便或血便"},
    },
    {
        "keywords": ("出血", "瘀斑", "牙龈出血", "鼻出血"),
        "field": {"code": "f_bleed", "label": "出血倾向", "type": "text", "required": False,
                  "placeholder": "有无皮肤瘀斑、牙龈/鼻出血等"},
    },
    {
        "keywords": ("不良反应", "副作用", "皮疹", "瘙痒", "腹泻", "头晕", "恶心"),
        "field": {"code": "f_adverse", "label": "药物不良反应", "type": "text", "required": False,
                  "placeholder": "有无皮疹、瘙痒、腹泻、头晕等"},
    },
    {
        "keywords": ("症状", "发热", "疼痛", "感染"),
        "field": {"code": "f_symptom", "label": "症状观察", "type": "text", "required": False,
                  "placeholder": "其他异常症状及出现时间"},
    },
]

# 每个监测表单固定追加的「是否异常」单选项
_ABNORMAL_FIELD = {
    "code": "f_abnormal",
    "label": "本次监测是否存在异常",
    "type": "single",
    "required": True,
    "options": [
        {"label": "正常", "value": 0},
        {"label": "异常", "value": 1},
    ],
}

_LLM_SCHEMA_HINT = """{
  "fields": [
    {"code": "f_xxx", "label": "监测项名称", "type": "number|text|single",
     "unit": "单位(可省略)", "required": true,
     "placeholder": "填写提示(可省略)",
     "options": [{"label": "正常", "value": 0}, {"label": "异常", "value": 1}]}
  ]
}
说明：单值数值型指标(体重/体温/血糖/腹围等)用 number；血压含收缩压/舒张压两个值、需填成「120/80」形式，
必须用 text（不能用 number，否则无法输入斜杠）；需要文字描述的体征/症状用 text；
仅当让用户在固定选项中选择时才用 single 且必须给 options。code 用英文小写下划线，同一表单内唯一。
只输出严格 JSON。"""


def monitor_code(task_id: int) -> str:
    """监测任务对应的表单定义稳定编码。"""
    return f"{_MONITOR_CODE_PREFIX}{task_id}"


def is_monitor_definition(definition: Optional[ScaleDefinition]) -> bool:
    """判断量表定义是否为监测记录表形态。"""
    return bool(
        definition is not None
        and isinstance(definition.schema, dict)
        and definition.schema.get("form_kind") == MONITOR_FORM_KIND
    )


def _rule_based_fields(task: Task) -> List[Dict[str, Any]]:
    """本地规则兜底：按正文/标题关键词命中监测项。"""
    text = f"{task.title or ''}\n{task.content or ''}"
    fields: List[Dict[str, Any]] = []
    seen_codes = set()
    for rule in _RULE_FIELDS:
        if any(kw in text for kw in rule["keywords"]):
            field = dict(rule["field"])
            if field["code"] not in seen_codes:
                fields.append(field)
                seen_codes.add(field["code"])
    if not fields:
        # 实在无法识别：给一个通用数值项 + 文本备注，保证表单可用
        fields = [
            {"code": "f_value", "label": "监测数值", "type": "number", "required": True},
            {"code": "f_remark", "label": "监测情况说明", "type": "text", "required": False,
             "placeholder": "记录本次监测的具体情况"},
        ]
    fields.append(dict(_ABNORMAL_FIELD))
    return fields


def _is_blood_pressure_field(code: str, label: str) -> bool:
    """根据 code/label 判定是否为血压字段（含收缩压/舒张压双值）。"""
    code_low = (code or "").lower()
    label_str = label or ""
    return any(k in code_low for k in _BP_KEYWORDS) or ("血压" in label_str)


def _normalize_fields(raw: Any) -> List[Dict[str, Any]]:
    """校验并规范化 LLM 返回的字段，剔除非法项，保证至少一个有效字段。"""
    if isinstance(raw, dict):
        raw = raw.get("fields")
    if not isinstance(raw, list):
        return []
    fields: List[Dict[str, Any]] = []
    seen = set()
    for i, item in enumerate(raw):
        if not isinstance(item, dict):
            continue
        ftype = str(item.get("type", "")).strip()
        label = str(item.get("label", "")).strip()
        if ftype not in _FIELD_TYPES or not label:
            continue
        code = str(item.get("code", "")).strip() or f"f_{i + 1}"
        if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]*", code):
            code = f"f_{i + 1}"
        if code in seen:
            code = f"{code}_{i + 1}"
        # 血压字段兜底纠正：LLM 可能误判为 number，双值（120/80）必须用 text
        if ftype == "number" and _is_blood_pressure_field(code, label):
            ftype = "text"
            if not item.get("placeholder"):
                item = dict(item)
                item["placeholder"] = "收缩压/舒张压，如 120/80"
        field: Dict[str, Any] = {
            "code": code,
            "label": label,
            "type": ftype,
            "required": bool(item.get("required", True)),
        }
        if item.get("unit"):
            field["unit"] = str(item["unit"])
        if item.get("placeholder"):
            field["placeholder"] = str(item["placeholder"])
        if ftype == "single":
            opts = item.get("options")
            if not isinstance(opts, list) or not opts:
                continue  # 单选缺选项直接弃用
            clean_opts = []
            for opt in opts:
                if isinstance(opt, dict) and opt.get("label") is not None:
                    clean_opts.append({"label": str(opt["label"]), "value": opt.get("value")})
            if not clean_opts:
                continue
            field["options"] = clean_opts
        fields.append(field)
        seen.add(code)
    return fields


def _build_schema(task: Task, fields: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {
        "form_kind": MONITOR_FORM_KIND,
        "title": f"每日监测记录表：{task.title}",
        "description": (
            "请按任务要求如实填写以下监测项，数值项填写具体数值，文本项描述实际情况；"
            "全部必填项完成后提交，提交后即可完成任务打卡。"
        ),
        "fields": fields,
    }


def ensure_monitor_definition(db: Session, task: Task, llm=None) -> ScaleDefinition:
    """
    为监测任务幂等创建/取回专属监测记录表定义。

    优先 LLM 按任务正文生成字段；LLM 失败或返回非法结构时回退本地规则解析。
    已存在定义（code=MON-T{task_id}）直接返回，保证重复执行幂等。
    """
    code = monitor_code(task.id)
    existing = db.query(ScaleDefinition).filter(ScaleDefinition.code == code).first()
    if existing is not None:
        return existing

    fields: List[Dict[str, Any]] = []
    source = "RULE"
    if llm is not None:
        try:
            prompt = (
                "你是临床护理表单设计器。请根据下面这条「监测」任务的标题与正文，"
                "提取需要患者每日记录的具体监测项，生成结构化记录表单字段。"
                "字段必须严格来自任务正文，不要编造正文没有的监测项；"
                "数值类用 number（带单位），需要描述的体征/症状用 text，"
                "固定选项判断才用 single。\n\n"
                f"任务标题：{task.title or ''}\n任务正文：{task.content or ''}"
            )
            resp = llm.chat_json(prompt, schema_hint=_LLM_SCHEMA_HINT, temperature=0.2)
            fields = _normalize_fields((resp or {}).get("data"))
            if fields:
                source = "LLM"
        except Exception as exc:  # LLM 不可用不阻断，走规则兜底
            logger.warning("监测表单 LLM 生成失败，task=%s 回退规则解析：%s", task.id, exc)
            fields = []

    if not fields:
        fields = _rule_based_fields(task)
    else:
        # LLM 结果也统一追加「是否异常」结论项（若未提供）
        if not any(f.get("code") == _ABNORMAL_FIELD["code"] for f in fields):
            fields.append(dict(_ABNORMAL_FIELD))

    definition = ScaleDefinition(
        code=code,
        name=f"监测记录表（{task.title}）",
        version="1.0",
        source=source,
        dimension="监测",
        description=f"由任务《{task.title}》正文生成的结构化监测记录表。",
        schema=_build_schema(task, fields),
        is_active=True,
        review_status="APPROVED",  # MONITOR_RECORD 为字段采集表，按规则免临床量表审核
    )
    db.add(definition)
    db.flush()
    logger.info("生成监测记录表定义 code=%s source=%s 字段数=%s", code, source, len(fields))
    return definition


def validate_monitor_answers(definition: ScaleDefinition, answers: Dict[str, Any]) -> List[str]:
    """
    监测记录表提交校验：仅校验必填项非空，不计分。
    返回未通过的字段 label 列表（空列表表示通过）。
    """
    fields = definition.schema.get("fields", [])
    missing: List[str] = []
    for field in fields:
        if not field.get("required"):
            continue
        value = answers.get(field["code"])
        if value is None or (isinstance(value, str) and not value.strip()):
            missing.append(field["label"])
    return missing
