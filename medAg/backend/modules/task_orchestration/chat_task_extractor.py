"""聊天内容任务要素解析模块

职责
----
从用户与助手的聊天历史中自动提取关键任务要素，供任务编排使用：
  - 任务标题（title）
  - 执行人（assignee）
  - 截止时间（due_text 原文 + due_at 可解析时的标准时间）
  - 优先级（priority: high / medium / low）
  - 关联模块（module：命中现有生成模块时，任务可被引擎实际执行）
  - 来源消息（source_message_id：用于回溯原始聊天上下文）

两条通道
--------
1. **LLM 通道（首选）**：把聊天历史投喂给大模型，要求返回结构化 JSON；
   解析走 `llm_json.loads_lenient` 容错，模型输出标点写错也能采用。
2. **规则通道（兜底）**：LLM 不可用 / 解析失败 / 显式关闭时，用确定性规则
   从候选句子中抽取要素。规则通道零外部依赖、结果稳定，也是单元测试与
   提取准确率评估的基线。

设计约束
--------
- 不臆造执行人与截止时间：没有明确依据时留空，由用户在任务面板补充。
- 不臆造模块：仅当文本命中已知模块关键词时才写 module。
- 依赖关系用「任务序号」表达（LLM 输出 depends_on_index，1 基），
  由上层服务在落库时映射为真实任务 id，避免模型编造 id。
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# ============================================================
# 常量
# ============================================================
PRIORITY_HIGH = "high"
PRIORITY_MEDIUM = "medium"
PRIORITY_LOW = "low"
_PRIORITIES = (PRIORITY_HIGH, PRIORITY_MEDIUM, PRIORITY_LOW)

# 模块关键词表：命中即关联对应生成模块，使任务节点可被引擎实际执行。
# 取值必须与 backend 既有 module 标识一致，否则执行时会找不到处理器。
MODULE_KEYWORDS: Dict[str, tuple] = {
    "literature_search": ("文献检索", "文献查找", "查找文献", "检索文献", "查文献", "文献调研", "文献"),
    "sample_size": ("样本量", "样本量计算", "把握度", "检验效能"),
    "protocol_generation": ("研究方案", "试验方案", "临床试验方案", "方案撰写", "方案生成"),
    "proposal_writing": ("标书", "课题申报", "申报书", "基金申请", "课题标书"),
    "ecrf_design": ("ecrf", "eCRF", "病例报告表", "crf", "CRF设计"),
    "data_plan": ("数据管理计划", "dmp", "DMP", "数据治理计划", "dgp", "DGP"),
    "data_suitability": ("数据源适用性", "数据源评估", "适用性评估"),
    "sap_generation": ("统计分析计划", "统计计划", "sap", "SAP"),
    "csr_generation": ("临床研究报告", "研究报告", "csr", "CSR"),
}
SUPPORTED_MODULES = tuple(MODULE_KEYWORDS.keys())

# 动作动词：判定一个句子是否在描述「待办事项」
_ACTION_VERBS = (
    "生成", "撰写", "编写", "制定", "设计", "检索", "收集", "整理", "审核", "评审",
    "提交", "分析", "计算", "核对", "确认", "完成", "处理", "上传", "统计", "复核",
    "归档", "招募", "入组", "随访", "准备", "跟进", "沟通", "评估", "调研", "组织",
    "安排", "联系", "回收", "检测", "送检", "拟定", "修订", "起草", "汇总", "核查",
    "讨论", "汇报", "报备", "申请", "召开发起", "启动", "落实", "对齐", "输出",
)

# 候选句切分：先按行切，再按句末标点切；逗号保留在句内，
# 因为「帮我生成X，由Y负责，下周五前完成」这类写法里，逗号分隔的是
# **同一任务**的要素而非多个任务，切掉逗号会让执行人/截止时间丢失归属。
_LINE_SPLIT_RE = re.compile(r"[\n\r]+")
_CLAUSE_SPLIT_RE = re.compile(r"(?<=[。！？!?；;])")
_CLAUSE_INNER_RE = re.compile(r"[，,]")
_ENUM_PREFIX_RE = re.compile(r"^\s*(?:\(?\d+\)?[.、)）]\s*|[-*•]\s*|[（(][一二三四五六七八九十]+[）)]\s*)")

# 时间表达式
_DUE_DAY_OFFSETS = (("大后天", 3), ("后天", 2), ("明天", 1), ("明日", 1), ("今天", 0), ("今日", 0))
_CN_DIGITS = {
    "零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
}
_WEEKDAY_MAP = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}

# 优先级关键词
_HIGH_WORDS = ("紧急", "加急", "尽快", "优先", "高优先级", "最高优先级", "最高", "重要", "务必", "立刻", "马上", "asap", "ASAP")
_LOW_WORDS = ("低优先级", "不急", "不急的", "次要", "次优先", "有空", "随时", "不着急")

# 执行人抽取模式（仅在文本中出现明确指派依据时才写 assignee）
_ASSIGNEE_PATTERNS = (
    re.compile(r"由\s*([\u4e00-\u9fa5A-Za-z]{1,12}?)\s*(?:负责|牵头|完成|执行|处理|审核|跟进|撰写|编写|整理|对接|确认)"),
    re.compile(r"请\s*([\u4e00-\u9fa5A-Za-z]{1,12}?)\s*(?:负责|牵头|完成|执行|处理|审核|跟进|撰写|编写|整理|对接|确认)"),
    re.compile(r"指派给\s*([\u4e00-\u9fa5A-Za-z]{1,12})"),
    re.compile(r"@([\u4e00-\u9fa5A-Za-z0-9_]{1,24})"),
    re.compile(r"([\u4e00-\u9fa5]{2,4})\s*(?:负责|牵头)(?![\u4e00-\u9fa5])"),
)

# LLM 输出 token 上限与超时预算
_EXTRACT_MAX_TOKENS = 4096
_EXTRACT_BUDGET_SECONDS = 60.0


# ============================================================
# 基础工具
# ============================================================
def _cn_to_int(s: str) -> Optional[int]:
    """把阿拉伯数字或简单中文数字转成 int；无法确定返回 None。"""
    s = (s or "").strip()
    if not s:
        return None
    if s.isdigit():
        return int(s)
    if s == "十":
        return 10
    if s.startswith("十"):
        rest = s[1:]
        return 10 + (_CN_DIGITS.get(rest, 0) if rest else 0)
    if "十" in s:
        a, _, b = s.partition("十")
        tens = (_CN_DIGITS.get(a, 1) if a else 1)
        ones = (_CN_DIGITS.get(b, 0) if b else 0)
        return tens * 10 + ones
    if len(s) == 1:
        return _CN_DIGITS.get(s)
    return None


def normalize_priority(value: Any) -> str:
    """把任意优先级写法归一为 high / medium / low。"""
    raw = str(value or "").strip().lower()
    if raw in _PRIORITIES:
        return raw
    # 先判低优先再判高优先：「低优先级」「次优先」里含高优先词「优先」，
    # 若先判高优先会把低优先误判为 high。
    if any(w in str(value or "") for w in _LOW_WORDS):
        return PRIORITY_LOW
    if any(w in str(value or "") for w in _HIGH_WORDS):
        return PRIORITY_HIGH
    # 英文/中文别名
    if raw in ("高", "紧急", "urgent", "p0", "p1"):
        return PRIORITY_HIGH
    if raw in ("低", "低优先", "p3"):
        return PRIORITY_LOW
    if raw in ("中", "普通", "normal", "p2", ""):
        return PRIORITY_MEDIUM
    return PRIORITY_MEDIUM


def detect_module(text: str) -> Optional[str]:
    """按关键词命中现有生成模块；未命中返回 None（不臆造模块）。"""
    t = str(text or "")
    low = t.lower()
    for module, words in MODULE_KEYWORDS.items():
        for w in words:
            if w.isascii():
                if w.lower() in low:
                    return module
            elif w in t:
                return module
    return None


def _extract_priority(text: str) -> str:
    """从文本中判定优先级：低优先词 > 高优先词 > 默认中。

    先判低优先的原因同 normalize_priority：「低优先级」含高优先词「优先」。
    """
    t = str(text or "")
    if any(w in t for w in _LOW_WORDS):
        return PRIORITY_LOW
    if any(w in t for w in _HIGH_WORDS):
        return PRIORITY_HIGH
    return PRIORITY_MEDIUM


def _month_end(base: datetime) -> datetime:
    """当月最后一天。"""
    if base.month == 12:
        first_next = base.replace(year=base.year + 1, month=1, day=1)
    else:
        first_next = base.replace(month=base.month + 1, day=1)
    return first_next - timedelta(days=1)


def parse_due_text(text: str, now: Optional[datetime] = None) -> Optional[datetime]:
    """把截止时间原文解析为标准 datetime；无法确定返回 None。

    支持：今天/明天/后天/大后天、N天内/N天后、本周X/下周X/周X/星期三、
    X月X日（号）、月底/月末、下个月/下月。
    解析不出的表达（如「尽快」「有结果后」）返回 None，绝不猜测具体日期。
    """
    raw = str(text or "").strip()
    if not raw:
        return None
    base = (now or datetime.now()).replace(second=0, microsecond=0)

    # N 天内 / N 天后（含中文数字）
    m = re.search(r"(\d+|[一二三四五六七八九十两]+)\s*(?:个)?\s*[天日]\s*(?:内|后|之后|以后|以内)", raw)
    if m:
        n = _cn_to_int(m.group(1))
        if n is not None:
            return base + timedelta(days=n)

    # 相对日
    for word, offset in _DUE_DAY_OFFSETS:
        if word in raw:
            return base + timedelta(days=offset)

    # 周 X / 星期 X / 礼拜 X
    m = re.search(r"(下|本|这|次)?\s*(?:周|星期|礼拜)\s*([一二三四五六日天])", raw)
    if m:
        prefix = m.group(1) or ""
        target = _WEEKDAY_MAP.get(m.group(2))
        if target is not None:
            delta = (target - base.weekday()) % 7
            if prefix == "下":
                delta += 7 if delta > 0 else 7
            elif prefix in ("本", "这"):
                pass  # 本周：取本周内的该天；已过则顺延到下周同一天
            return (base + timedelta(days=delta)).replace(hour=23, minute=59)

    # X 月 X 日 / 号
    m = re.search(r"(\d{1,2}|[一二三四五六七八九十]{1,3})\s*月\s*(\d{1,2}|[一二三四五六七八九十]{1,3})\s*[日号]", raw)
    if m:
        month = _cn_to_int(m.group(1))
        day = _cn_to_int(m.group(2))
        if month and day and 1 <= month <= 12 and 1 <= day <= 31:
            year = base.year
            try:
                cand = base.replace(year=year, month=month, day=day, hour=23, minute=59)
            except ValueError:
                return None
            if cand < base:  # 已过则视为明年
                try:
                    cand = cand.replace(year=year + 1)
                except ValueError:
                    return None
            return cand

    # 月底 / 月末
    if "月底" in raw or "月末" in raw:
        return _month_end(base).replace(hour=23, minute=59)

    # 下个月 / 下月
    if "下个月" in raw or "下月" in raw:
        return _month_end(base).replace(hour=23, minute=59) + timedelta(days=1)

    return None


def _extract_assignee(text: str) -> str:
    """按明确指派句式抽取执行人；没有依据时返回空串。"""
    t = str(text or "")
    for pat in _ASSIGNEE_PATTERNS:
        m = pat.search(t)
        if m:
            name = (m.group(1) or "").strip()
            # 过滤把动词/代词误当人名的情形
            if name and name not in ("我", "你", "他", "她", "大家", "团队", "我们", "这个", "该任务"):
                return name[:128]
    return ""


def _extract_due_text(text: str) -> str:
    """抽取截止时间的原文片段，便于用户核对解析结果。"""
    t = str(text or "")
    patterns = (
        r"(?:截止|截至|deadline|Deadline|DDL)[^\s，。；,;]{0,20}",
        r"(?:\d+|[一二三四五六七八九十两]+)\s*(?:个)?\s*[天日]\s*(?:内|后|之后|以后|以内)",
        r"(?:今天|今日|明天|明日|后天|大后天)",
        r"(?:下|本|这|次)?\s*(?:周|星期|礼拜)\s*[一二三四五六日天]",
        r"(?:\d{1,2}|[一二三四五六七八九十]{1,3})\s*月\s*(?:\d{1,2}|[一二三四五六七八九十]{1,3})\s*[日号]",
        r"(?:月底|月末|下个月|下月)",
    )
    for p in patterns:
        m = re.search(p, t)
        if m:
            return m.group(0).strip()[:128]
    return ""


# ============================================================
# 规则通道
# ============================================================
def _clean_title(seg: str) -> str:
    """把候选句子清理为可读的任务标题。"""
    s = _ENUM_PREFIX_RE.sub("", str(seg or "")).strip()
    # 去掉礼貌前缀与连接词，让标题直奔动作
    s = re.sub(r"^(?:帮我|麻烦你|麻烦|请你|请|需要你|需要|帮忙|能否|可以)\s*", "", s)
    s = re.sub(r"^(?:另外|此外|然后|接着|还有|同时|其次|首先)\s*", "", s)
    s = s.strip(" \t，,。；;：:、-")
    return s[:255]


def _looks_like_task(seg: str) -> bool:
    """判定候选句子是否描述待办事项。"""
    s = str(seg or "").strip()
    if len(s) < 4:
        return False
    # 明显的问答/说明句不算任务
    if s.endswith(("？", "?")):
        return False
    has_action = any(v in s for v in _ACTION_VERBS)
    has_signal = bool(_extract_due_text(s)) or _extract_priority(s) in (PRIORITY_HIGH, PRIORITY_LOW) \
        or bool(_extract_assignee(s)) or detect_module(s) is not None
    return has_action or has_signal


def _iter_segments(content: str):
    """按「行 → 句」两级切分文本，逐段产出候选句。

    先按换行切行，再按句末标点（。！？；）切句；逗号**保留在句内**，
    因为「帮我生成X，由Y负责，下周五前完成」里逗号分隔的是同一任务的
    要素而非多个任务，切掉逗号会让执行人/截止时间丢失归属。
    """
    for line in _LINE_SPLIT_RE.split(str(content or "")):
        line = (line or "").strip()
        if not line:
            continue
        for piece in _CLAUSE_SPLIT_RE.split(line):
            piece = (piece or "").strip()
            if piece:
                yield piece


def _split_head(seg: str) -> str:
    """取句中首个逗号前的动作短语，作为更精炼的标题候选。

    注意：仅作标题裁剪，执行人/截止时间/优先级等要素仍从整句抽取，
    保证「，由Y负责，下周五前完成」这类后置要素不丢归属。
    """
    parts = _CLAUSE_INNER_RE.split(str(seg or ""), maxsplit=1)
    return (parts[0] or "").strip()


def _rule_extract(messages: List[Dict[str, Any]], now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """确定性规则抽取：逐条扫描消息，产出候选任务。"""
    out: List[Dict[str, Any]] = []
    seen: set = set()
    for msg in messages:
        content = str(msg.get("content") or "")
        if not content.strip():
            continue
        role = str(msg.get("role") or "")
        for seg in _iter_segments(content):
            if not _looks_like_task(seg):
                continue
            has_action = any(v in seg for v in _ACTION_VERBS)
            # 用户消息是「需求方」，命中待办特征即可；
            # 助手消息多为解释性长文（「我已生成研究方案」），只在其同时具备
            # 动作动词与明确任务信号（时间/优先级/执行人）时才采纳。
            # 注意：助手消息**不以模块关键词作为信号**——模块名（研究方案/SAP 等）
            # 在助手的说明文字里高频出现，若据此采纳会把完成陈述误抽成待办。
            if role != "user":
                has_signal = (
                    bool(_extract_due_text(seg))
                    or _extract_priority(seg) != PRIORITY_MEDIUM
                    or bool(_extract_assignee(seg))
                )
                if not (has_action and has_signal):
                    continue
            # 标题优先取「逗号前的动作短语」，但须确实含动作动词且长度足够，
            # 否则回退整句，避免把「帮我生成X」截成「帮我生成X」这类残缺片段。
            head = _split_head(seg)
            title_src = head if (len(head) >= 4 and any(v in head for v in _ACTION_VERBS)) else seg
            title = _clean_title(title_src)
            if len(title) < 4:
                continue
            key = re.sub(r"\s+", "", title).lower()
            if key in seen:
                continue
            seen.add(key)
            due_text = _extract_due_text(seg)
            out.append({
                "title": title,
                "description": seg[:1000],
                "assignee": _extract_assignee(seg),
                "due_text": due_text,
                "due_at": parse_due_text(due_text, now=now) if due_text else None,
                "priority": _extract_priority(seg),
                "module": detect_module(seg),
                "source_message_id": msg.get("id"),
                "source_role": role,
                "depends_on_index": [],
            })
    return out


# ============================================================
# LLM 通道
# ============================================================
def _build_llm_prompt(messages: List[Dict[str, Any]], project_context: str = "") -> str:
    """构造 LLM 抽取提示词。"""
    lines: List[str] = []
    for i, msg in enumerate(messages, 1):
        role = "用户" if str(msg.get("role")) == "user" else "助手"
        mid = msg.get("id")
        content = str(msg.get("content") or "").strip()
        lines.append(f"[{i}] id={mid} 角色={role}\n{content}")
    transcript = "\n\n".join(lines)

    ctx = f"\n【项目背景】\n{project_context}\n" if project_context.strip() else ""
    modules = "、".join(SUPPORTED_MODULES)
    return f"""你是一名科研项目管理助手。请从下面的聊天记录中提取**需要执行的具体待办事项（任务）**。
{ctx}
【聊天记录】
{transcript}

【提取要求】
1. 只提取「需要被执行的待办事项」，不要提取提问、寒暄、纯解释性说明。
2. 每个任务逐字段输出，缺失信息留空字符串，**严禁编造**执行人、截止时间。
3. priority 只能取 high / medium / low（依据「紧急、尽快、务必」等措辞判断，否则 medium）。
4. module 仅在任务明确对应下列模块之一时填写，否则留空：
   {modules}
5. due_text 保留原文表达（如「下周五」「9月30日」）；不要自行换算成日期。
6. depends_on_index 填「必须先完成的前置任务序号」，用 1 开始的整数数组；
   没有前置依赖则填 []。序号是上面任务列表中的编号，不要编造。
7. source_message_id 填该任务出自的聊天记录的 id（见每条记录开头的 id=）。

【输出格式】严格只输出一个 JSON 对象，不要任何解释文字或 Markdown 围栏：
{{
  "tasks": [
    {{
      "title": "任务标题（动宾短语，30 字以内）",
      "description": "任务说明",
      "assignee": "执行人姓名，没有则空字符串",
      "due_text": "截止时间原文，没有则空字符串",
      "priority": "high|medium|low",
      "module": "模块标识，没有则空字符串",
      "source_message_id": 123,
      "depends_on_index": []
    }}
  ]
}}
若聊天记录中没有任何可执行任务，输出 {{"tasks": []}}。"""


def _normalize_llm_rows(rows: Any, messages: List[Dict[str, Any]], now: Optional[datetime]) -> List[Dict[str, Any]]:
    """把 LLM 返回的行归一化：校验优先级/模块/依赖序号，补全 due_at。"""
    if not isinstance(rows, list):
        return []
    valid_ids = {int(m["id"]) for m in messages if m.get("id") is not None}
    out: List[Dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        title = _clean_title(str(row.get("title") or ""))
        if len(title) < 2:
            continue
        due_text = str(row.get("due_text") or "").strip()[:128]
        # 模块只接受白名单内取值，防止模型编造出不存在的模块导致执行失败
        module = str(row.get("module") or "").strip()
        if module not in SUPPORTED_MODULES:
            module = detect_module(f"{title} {row.get('description') or ''}") or ""
        # 来源消息 id 必须真实存在于本次记录中
        src = row.get("source_message_id")
        try:
            src = int(src) if src is not None and str(src).strip() != "" else None
        except (TypeError, ValueError):
            src = None
        if src is not None and src not in valid_ids:
            src = None

        deps_raw = row.get("depends_on_index")
        deps: List[int] = []
        if isinstance(deps_raw, (list, tuple)):
            for d in deps_raw:
                try:
                    di = int(d)
                except (TypeError, ValueError):
                    continue
                if di >= 1:
                    deps.append(di)
        elif isinstance(deps_raw, str) and deps_raw.strip().isdigit():
            deps = [int(deps_raw.strip())]

        out.append({
            "title": title,
            "description": str(row.get("description") or "").strip()[:1000],
            "assignee": str(row.get("assignee") or "").strip()[:128],
            "due_text": due_text,
            "due_at": parse_due_text(due_text, now=now) if due_text else None,
            "priority": normalize_priority(row.get("priority")),
            "module": module or None,
            "source_message_id": src,
            "source_role": "",
            "depends_on_index": sorted(set(deps)),
        })
    # 依赖序号须落在本次任务范围内（1..len），超出即丢弃
    n = len(out)
    for item in out:
        item["depends_on_index"] = [d for d in item["depends_on_index"] if 1 <= d <= n]
    return out


async def _llm_extract(
    messages: List[Dict[str, Any]],
    llm_service: Any,
    project_context: str,
    now: Optional[datetime],
) -> Optional[List[Dict[str, Any]]]:
    """LLM 通道：失败返回 None，由调用方回退到规则通道。"""
    from backend.core.llm_json import loads_lenient

    if llm_service is None or not getattr(llm_service, "is_available", lambda: False)():
        return None
    prompt = _build_llm_prompt(messages, project_context)
    try:
        raw = await llm_service.chat_completion(
            messages=[
                {"role": "system", "content": "你是严谨的科研项目管理助手，只输出 JSON。"},
                {"role": "user", "content": prompt},
            ],
            temperature=0.0,
            max_tokens=_EXTRACT_MAX_TOKENS,
        )
    except Exception as exc:  # noqa: BLE001 - 任何 LLM 异常都不应阻断，回退规则通道
        logger.warning("LLM 任务提取失败，回退规则通道: %s", exc)
        return None

    parsed = loads_lenient(raw, expect="object")
    if not isinstance(parsed, dict) or not isinstance(parsed.get("tasks"), list):
        logger.info("LLM 任务提取输出无法解析为约定结构，回退规则通道")
        return None
    return _normalize_llm_rows(parsed.get("tasks"), messages, now)


# ============================================================
# 对外入口
# ============================================================
def normalize_messages(messages: Any) -> List[Dict[str, Any]]:
    """把上层传入的消息序列归一为 [{id, role, content}]，并按时间正序保留。"""
    out: List[Dict[str, Any]] = []
    if not messages:
        return out
    for m in messages:
        if isinstance(m, dict):
            content = m.get("content")
            role = m.get("role")
            mid = m.get("id")
        else:  # 兼容 ORM 对象
            content = getattr(m, "content", None)
            role = getattr(m, "role", None)
            mid = getattr(m, "id", None)
        if not content:
            continue
        try:
            mid = int(mid) if mid is not None else None
        except (TypeError, ValueError):
            mid = None
        out.append({
            "id": mid,
            "role": "user" if str(role) == "user" else "ai",
            "content": str(content),
        })
    return out


async def extract_tasks(
    messages: Any,
    *,
    llm_service: Any = None,
    project_context: str = "",
    now: Optional[datetime] = None,
    use_llm: bool = True,
) -> Dict[str, Any]:
    """从聊天历史中提取任务要素。

    :param messages: 聊天消息序列（dict 或 ORM 对象均可），需按时间正序。
    :param llm_service: 可选 LLMService 实例；为空或不可用时走规则通道。
    :param project_context: 项目背景（拼接进提示词，提升提取准确率）。
    :param now: 相对时间解析基准（默认当前时间，便于测试注入）。
    :param use_llm: 显式关闭 LLM 通道（测试/离线场景）。
    :return: {"success", "method", "tasks", "warnings", "message_count"}
    """
    msgs = normalize_messages(messages)
    result: Dict[str, Any] = {
        "success": True,
        "method": "rule",
        "tasks": [],
        "warnings": [],
        "message_count": len(msgs),
        "task_count": 0,
    }
    if not msgs:
        result["warnings"].append("会话中没有可用于提取的消息")
        return result

    tasks: Optional[List[Dict[str, Any]]] = None
    if use_llm:
        tasks = await _llm_extract(msgs, llm_service, project_context, now)
        if tasks is not None:
            result["method"] = "llm"

    if tasks is None:
        tasks = _rule_extract(msgs, now=now)
        if use_llm and llm_service is not None:
            result["warnings"].append("LLM 提取不可用，已回退规则提取")

    if not tasks:
        result["warnings"].append("未从聊天内容中识别出可执行任务")

    # 统一序列化 due_at，避免上层拿到 datetime 后无法 JSON 化
    for t in tasks:
        if isinstance(t.get("due_at"), datetime):
            t["due_at"] = t["due_at"].isoformat()
    result["tasks"] = tasks
    result["task_count"] = len(tasks)
    return result
