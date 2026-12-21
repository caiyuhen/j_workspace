"""统一确认事项：解析器 + 服务层测试。

覆盖：小节解析容错、风险推断、决策落库幂等、提交边界校验、
规则映射生成的下一步建议，以及交付物变更导致的决策失效。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from backend.database.models import Base, TaskConfirmation, TaskFlow, TaskItem  # noqa: E402
from backend.modules.confirmations import ConfirmationError, get_confirmation_service  # noqa: E402
from backend.modules.confirmations.parser import (  # noqa: E402
    extract_confirm_block,
    parse_confirmations,
)

SAMPLE_DOC = """\
# 研究方案

## 1. 背景

正文若干。

---

## 附：待确认事项（纯文本）

1. 实际 PICO 要素（人群、干预、对照、结局）需替换本方案示例。
2. 文献综述中的真实效应量与发生率，用于重算样本量。
3. 数据源名称、版本号、抽取日期、覆盖期间。
4. 中心数、主要研究者、伦理委员会名称、联系人。
5. 结局算法验证文献及 PPV 数值。
6. 研究注册号、资金来源、利益冲突声明。
7. ICD-10 与 ATC 编码清单（附录 A）须由数据管理员与临床专家共同定稿。

---

**下一步建议**：请提供您的实际 PICO。
"""


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    session = Session()
    try:
        yield session
    finally:
        session.close()


def _make_task(db, tmp_path: Path, doc: str = SAMPLE_DOC, meta_extra=None) -> TaskItem:
    flow = TaskFlow(id=1, user_id=1, title="测试流", status="active")
    db.add(flow)
    md = tmp_path / "研究方案.md"
    md.write_text(doc, encoding="utf-8")
    meta = {"deliverable_path": str(md), "deliverable_file": md.name}
    if meta_extra:
        meta.update(meta_extra)
    task = TaskItem(id=20, flow_id=1, user_id=1, title="撰写详细研究方案",
                    module="protocol_generation", status="done", meta=meta)
    db.add(task)
    db.commit()
    return task


# ============================================================
# 解析器
# ============================================================
def test_parse_standard_section():
    items = parse_confirmations(SAMPLE_DOC)
    assert len(items) == 7
    assert all(it["category"] == "待确认事项" for it in items)
    assert items[0]["seq"] == 1
    assert "PICO" in items[0]["detail"]
    # 标题应短于正文，且不包含 Markdown 标记
    assert "**" not in items[0]["title"]


def test_parse_risk_inference():
    items = parse_confirmations(SAMPLE_DOC)
    risks = {it["seq"]: it["risk"] for it in items}
    # 第 2 条含「样本量」→ 高风险
    assert risks[2] == "high"
    # 第 3 条含「待确认」类措辞（「需替换」在 1，3 为中性）→ 至少 medium 及以上
    assert risks[4] in ("high", "medium")


def test_parse_bold_heading_and_bullets():
    doc = (
        "正文\n\n**附：待确认事项**\n\n"
        "- 剂量上限需确认\n"
        "- 是否纳入老年患者\n\n"
        "**下一步建议**：无\n"
    )
    items = parse_confirmations(doc)
    assert len(items) == 2
    assert items[0]["detail"] == "剂量上限需确认"
    assert items[0]["risk"] == "high"  # 含「剂量」


def test_parse_please_confirm_category():
    doc = "# 报告\n\n## 请确认事项\n\n1. 是否采用 FAS 主分析集？\n"
    items = parse_confirmations(doc)
    assert len(items) == 1
    assert items[0]["category"] == "请确认事项"


def test_parse_multiline_item_merged():
    doc = "## 附：待确认事项\n\n1. 第一行内容\n   续行补充说明\n2. 第二条\n"
    items = parse_confirmations(doc)
    assert len(items) == 2
    assert "续行补充说明" in items[0]["detail"]


def test_parse_no_section_returns_empty():
    assert parse_confirmations("# 普通文档\n\n没有任何确认小节。\n") == []


def test_stops_at_next_heading():
    doc = (
        "## 附：待确认事项\n\n1. 唯一事项\n\n"
        "## 参考文献\n\n1. 不应被解析为确认项\n"
    )
    items = parse_confirmations(doc)
    assert len(items) == 1
    assert "参考文献" not in items[0]["detail"]


# ============================================================
# 解析器：多小节合并（回归）
# ============================================================
def test_parse_merges_multiple_sections():
    """交付物同时含「待确认事项」与「请确认事项」两节时，两节都必须解析。

    旧实现只取首个命中小节，第二节被静默丢弃。"""
    doc = (
        "# 报告\n\n"
        "## 附：待确认事项\n\n1. 甲事项\n2. 乙事项\n\n"
        "## 请确认事项\n\n1. 丙事项\n"
    )
    items = parse_confirmations(doc)
    assert [it["detail"] for it in items] == ["甲事项", "乙事项", "丙事项"]
    assert [it["category"] for it in items] == ["待确认事项", "待确认事项", "请确认事项"]
    # 跨节序号连续（供服务层拼出互不冲突的 item_key）
    assert [it["seq"] for it in items] == [1, 2, 3]
    assert len({it["content_hash"] for it in items}) == 3


def test_parse_merges_sections_separated_by_terminator():
    """两节之间以分隔线隔开时同样合并。"""
    doc = "## 待确认事项\n\n1. 甲项内容\n\n---\n\n## 请确认事项\n\n1. 乙项内容\n"
    items = parse_confirmations(doc)
    assert [it["detail"] for it in items] == ["甲项内容", "乙项内容"]
    assert [it["category"] for it in items] == ["待确认事项", "请确认事项"]
    assert [it["seq"] for it in items] == [1, 2]


# ============================================================
# 结构化确认块（TRAE 式一等确认通道）
# ============================================================
BLOCK_DOC = (
    "结论段落。\n\n"
    "```medag-confirm\n"
    '{"items": [{"title": "样本量", "detail": "最终样本量需确认", "risk": "high"}, '
    '{"title": "数据源", "detail": "请确认数据源版本", "risk": "medium"}]}\n'
    "```\n"
)


def test_extract_block_strips_and_returns_items():
    body, items = extract_confirm_block(BLOCK_DOC)
    assert "medag-confirm" not in body
    assert body == "结论段落。"
    assert [it["title"] for it in items] == ["样本量", "数据源"]


def test_extract_block_absent_returns_original():
    src = "普通回复\n\n## 附：待确认事项\n\n1. 甲项\n"
    body, items = extract_confirm_block(src)
    assert body == src
    assert items == []


def test_extract_block_unclosed_fence_not_stripped():
    """围栏未闭合：不作剥离，避免误删正文。"""
    src = "正文\n\n```medag-confirm\n{\"items\": []}\n"
    body, items = extract_confirm_block(src)
    assert body == src
    assert items == []


def test_extract_block_repairs_lenient_json():
    """块内 JSON 有尾随逗号等小瑕疵时仍能解析（复用 loads_lenient）。"""
    src = "正文。\n\n```medag-confirm\n{\"items\": [{\"title\": \"A\", \"detail\": \"B\"},]}\n```\n"
    body, items = extract_confirm_block(src)
    assert items == [{"title": "A", "detail": "B"}]
    assert "```" not in body and "A" not in body


def test_extract_block_keeps_text_when_block_is_only_content():
    """除该块外没有正文时保留原文，避免交付物变成空文件。"""
    src = '```medag-confirm\n{"items": [{"title": "A", "detail": "B"}]}\n```'
    body, items = extract_confirm_block(src)
    assert body == src
    assert items[0]["detail"] == "B"


def test_prompt_declares_structured_confirm_block():
    """SOUL 人格提示词须声明 medag-confirm 结构化块，并禁止再写文本小节。"""
    from backend.core.prompt_assembly import PromptContext, SoulComponent

    prompt = SoulComponent().build(
        PromptContext(module="protocol_generation", message="x")
    )
    assert "medag-confirm" in prompt
    assert "附：待确认事项" in prompt  # 明确禁止再写该文本小节


def test_extracted_items_normalized_for_meta():
    """提取出的条目经 _normalize_confirm_items 归一后可直接落 meta。"""
    from backend.modules.task_orchestration.service import _normalize_confirm_items

    _, raw = extract_confirm_block(BLOCK_DOC)
    norm = _normalize_confirm_items(raw)
    assert norm == [
        {"title": "样本量", "detail": "最终样本量需确认", "risk": "high"},
        {"title": "数据源", "detail": "请确认数据源版本", "risk": "medium"},
    ]


# ============================================================
# 对话路径：剥离结构化块并把事项随响应下发（修复原始 JSON 回显）
# ============================================================
def test_chat_path_strips_block_and_exposes_items():
    """自由对话 / 重新生成路径须剥离 medag-confirm 块，事项挂到 data.confirm_items。"""
    from backend.main import _strip_chat_confirm_block

    result = {
        "reply": BLOCK_DOC,
        "module": "general",
        "suggestions": [],
        "data": {"trace_id": "t1"},
    }
    _strip_chat_confirm_block(result)

    assert "medag-confirm" not in result["reply"]
    assert result["reply"] == "结论段落。"
    assert result["data"]["confirm_items"] == [
        {"title": "样本量", "detail": "最终样本量需确认", "risk": "high"},
        {"title": "数据源", "detail": "请确认数据源版本", "risk": "medium"},
    ]
    # 不影响既有 data 字段
    assert result["data"]["trace_id"] == "t1"


def test_chat_path_without_block_is_untouched():
    """回复中没有结构化块时，结果对象保持原样（不新增 confirm_items）。"""
    from backend.main import _strip_chat_confirm_block

    result = {"reply": "普通回复，无确认块。", "module": "general", "data": {"trace_id": "t2"}}
    _strip_chat_confirm_block(result)

    assert result["reply"] == "普通回复，无确认块。"
    assert "confirm_items" not in result["data"]


def test_chat_path_tolerates_missing_data():
    """data 缺失时仍能剥离块，并补出可用的 data.confirm_items。"""
    from backend.main import _strip_chat_confirm_block

    result = {"reply": BLOCK_DOC, "module": "general", "data": None}
    _strip_chat_confirm_block(result)

    assert "medag-confirm" not in result["reply"]
    assert result["data"]["confirm_items"][0]["title"] == "样本量"


# ============================================================
# 结构化来源聚合（有块优先，无块回退文本）
# ============================================================
def test_structured_items_take_precedence_over_text(db, tmp_path):
    """存在结构化块时以其为准，不再解析交付物文本小节（避免同一事项计两次）。"""
    task = _make_task(db, tmp_path, meta_extra={
        "confirm_items_structured": [
            {"title": "结构化甲", "detail": "结构化甲内容", "risk": "high"},
        ]
    })
    res = get_confirmation_service().list_items(db, task)

    assert {it["source"] for it in res["items"]} == {"structured"}
    assert res["items"][0]["category"] == "待确认事项"
    assert res["items"][0]["item_key"].startswith("structured-1-")
    # 交付物中的 7 条文本小节未被计入
    assert res["progress"]["total"] == 1


def test_fallback_to_text_section_without_structured(db, tmp_path):
    """无结构化块时回退解析交付物文本小节（历史行为不变）。"""
    task = _make_task(db, tmp_path, doc=SAMPLE_DOC.replace("（纯文本）", ""))
    res = get_confirmation_service().list_items(db, task)

    assert res["progress"]["total"] == 7
    assert {it["source"] for it in res["items"]} == {"deliverable"}


def test_structured_and_node_sources_merge_with_continuous_seq(db, tmp_path):
    """结构化块与节点预置项合并后，展示序号连续且互不冲突。"""
    task = _make_task(db, tmp_path, meta_extra={
        "confirm_items": ["节点预置甲"],
        "confirm_items_structured": [
            {"title": "结构化甲", "detail": "结构化甲内容", "risk": "medium"},
        ],
    })
    res = get_confirmation_service().list_items(db, task)

    assert res["progress"]["total"] == 2
    assert [it["seq"] for it in res["items"]] == [1, 2]
    assert [it["source"] for it in res["items"]] == ["node", "structured"]
    assert res["items"][0]["category"] == "请确认事项"
    assert res["items"][1]["category"] == "待确认事项"


# ============================================================
# 序号一致性：多来源合并后统一编号（回归）
# ============================================================
def test_seq_is_continuous_across_sources(db, tmp_path):
    """节点预置项与交付物解析项合并后，展示序号必须连续且不重复。

    旧实现两类来源各自从 1 起编号，同屏会出现两个「#1」。"""
    task = _make_task(db, tmp_path, meta_extra={"confirm_items": ["节点预置甲", "节点预置乙"]})
    res = get_confirmation_service().list_items(db, task)

    total = res["progress"]["total"]
    assert total == 9  # 2 项节点预置 + 7 项交付物
    assert [it["seq"] for it in res["items"]] == list(range(1, total + 1))
    # item_key 仍以「来源内序号」拼装，不因合并顺序变化而漂移
    assert res["items"][0]["item_key"].startswith("node-1-")
    assert res["items"][1]["item_key"].startswith("node-2-")
    assert res["items"][2]["item_key"].startswith("deliverable-1-")


def test_seq_unchanged_for_deliverable_only(db, tmp_path):
    """无节点预置项时，序号与 item_key 均保持原样。"""
    items = get_confirmation_service().list_items(db, _make_task(db, tmp_path))["items"]
    assert [it["seq"] for it in items] == list(range(1, 8))
    assert items[0]["item_key"].startswith("deliverable-1-")


# ============================================================
# 节点预置确认事项的生产写入方（回归）
# ============================================================
def test_add_task_persists_confirm_items(db):
    """新增节点传入 confirm_items，应规范化为 meta.confirm_items 并落库。

    修复前：服务层会读 task.meta.confirm_items，但全仓库没有任何写入方，
    该来源实际永远为空。"""
    from backend.modules.task_orchestration.service import get_task_orchestration_service

    flow = TaskFlow(id=7, user_id=1, title="流", status="active")
    db.add(flow)
    db.commit()

    get_task_orchestration_service().add_task(
        db,
        7,
        {
            "title": "节点甲",
            "confirm_items": [
                "请提供本中心伦理委员会名称与批件号",
                "   ",
                {"title": "样本量", "detail": "最终样本量需确认", "risk": "high"},
                {"title": "无效风险", "detail": "风险取值非法", "risk": "urgent"},
            ],
        },
        user_id=1,
    )
    task = db.query(TaskItem).filter(TaskItem.flow_id == 7).one()
    ci = task.meta["confirm_items"]

    assert len(ci) == 3  # 空白项被丢弃
    assert ci[0] == "请提供本中心伦理委员会名称与批件号"
    assert ci[1]["risk"] == "high"
    assert ci[2]["risk"] == "medium"  # 非法 risk 归一为 medium

    # 端到端：确认事项服务能将其聚合并归入「请确认事项」
    res = get_confirmation_service().list_items(db, task)
    assert res["progress"]["total"] == 3
    assert {it["source"] for it in res["items"]} == {"node"}
    assert all(it["category"] == "请确认事项" for it in res["items"])


def test_update_task_replaces_and_clears_confirm_items(db):
    """更新节点可替换预置确认事项；传空列表表示清空。"""
    from backend.modules.task_orchestration.service import get_task_orchestration_service

    flow = TaskFlow(id=8, user_id=1, title="流2", status="active")
    db.add(flow)
    db.commit()
    svc = get_task_orchestration_service()
    svc.add_task(db, 8, {"title": "节点乙", "confirm_items": ["甲条", "乙条"]}, user_id=1)
    task = db.query(TaskItem).filter(TaskItem.flow_id == 8).one()

    svc.update_task(db, 8, task.id, {"confirm_items": ["仅此一条"]}, user_id=1)
    db.refresh(task)
    assert task.meta["confirm_items"] == ["仅此一条"]

    svc.update_task(db, 8, task.id, {"confirm_items": []}, user_id=1)
    db.refresh(task)
    assert "confirm_items" not in task.meta


def test_add_task_without_confirm_items_leaves_meta_untouched(db):
    """未传 confirm_items 时不应凭空写入该键。"""
    from backend.modules.task_orchestration.service import get_task_orchestration_service

    flow = TaskFlow(id=9, user_id=1, title="流3", status="active")
    db.add(flow)
    db.commit()
    get_task_orchestration_service().add_task(db, 9, {"title": "节点丙"}, user_id=1)
    task = db.query(TaskItem).filter(TaskItem.flow_id == 9).one()
    assert "confirm_items" not in (task.meta or {})


# ============================================================
# 服务层：聚合
# ============================================================
def test_list_items_merges_node_and_deliverable(db, tmp_path):
    task = _make_task(db, tmp_path, meta_extra={"confirm_items": ["是否采用盲法评估？"]})
    svc = get_confirmation_service()
    res = svc.list_items(db, task)

    assert res["deliverable"]["available"] is True
    # 7 项交付物 + 1 项节点预置
    assert res["progress"]["total"] == 8
    assert res["progress"]["pending"] == 8
    assert res["submitted"] is False
    assert res["next_steps"] == []
    sources = {it["source"] for it in res["items"]}
    assert sources == {"deliverable", "node"}
    node_item = [it for it in res["items"] if it["source"] == "node"][0]
    assert node_item["category"] == "请确认事项"


def test_list_items_without_deliverable_returns_message(db):
    flow = TaskFlow(id=2, user_id=1, title="空流", status="active")
    db.add(flow)
    task = TaskItem(id=99, flow_id=2, user_id=1, title="无模块节点", status="done", meta={})
    db.add(task)
    db.commit()
    res = get_confirmation_service().list_items(db, task)
    assert res["progress"]["total"] == 0
    assert "message" in res


# ============================================================
# 服务层：提交与规则映射
# ============================================================
def _decide_all(res, decision="agree", note=""):
    return [
        {"item_key": it["item_key"], "decision": decision, "note": note}
        for it in res["items"]
    ]


def test_submit_all_agree_proceeds(db, tmp_path):
    task = _make_task(db, tmp_path)
    svc = get_confirmation_service()
    listing = svc.list_items(db, task)
    out = svc.submit(db, task, _decide_all(listing), user_id=1)

    assert out["submitted"] is True
    assert out["progress"]["agree"] == 7
    assert out["progress"]["pending"] == 0
    codes = [s["code"] for s in out["next_steps"]]
    assert "proceed_next" in codes
    assert "revise_rejected" not in codes


def test_submit_with_reject_blocks(db, tmp_path):
    task = _make_task(db, tmp_path)
    svc = get_confirmation_service()
    listing = svc.list_items(db, task)
    decisions = _decide_all(listing)
    decisions[0]["decision"] = "reject"
    out = svc.submit(db, task, decisions, user_id=1)

    codes = {s["code"]: s for s in out["next_steps"]}
    assert "revise_rejected" in codes
    assert codes["revise_rejected"]["level"] == "high"
    assert codes["revise_rejected"]["blocking"] is True
    # 存在拒绝时不得给出「推进后续」建议
    assert "proceed_next" not in codes


def test_submit_supplement_requires_note(db, tmp_path):
    task = _make_task(db, tmp_path)
    svc = get_confirmation_service()
    listing = svc.list_items(db, task)
    decisions = _decide_all(listing)
    decisions[0]["decision"] = "supplement"
    decisions[0]["note"] = ""
    with pytest.raises(ConfirmationError) as ei:
        svc.submit(db, task, decisions, user_id=1)
    assert ei.value.status == 400
    assert "补充" in ei.value.message


def test_submit_supplement_with_note(tmp_path, db):
    task = _make_task(db, tmp_path)
    svc = get_confirmation_service()
    listing = svc.list_items(db, task)
    decisions = _decide_all(listing)
    decisions[0]["decision"] = "supplement"
    decisions[0]["note"] = "PICO 采用 NCCN 2024 定义"
    out = svc.submit(db, task, decisions, user_id=1)
    codes = {s["code"] for s in out["next_steps"]}
    assert "apply_supplements" in codes
    assert "proceed_next" in codes


def test_submit_unknown_item_key_conflict(db, tmp_path):
    task = _make_task(db, tmp_path)
    svc = get_confirmation_service()
    with pytest.raises(ConfirmationError) as ei:
        svc.submit(db, task, [{"item_key": "deliverable-1-deadbeef00",
                               "decision": "agree", "note": ""}], user_id=1)
    assert ei.value.status == 409


def test_submit_partial_is_rejected(db, tmp_path):
    task = _make_task(db, tmp_path)
    svc = get_confirmation_service()
    listing = svc.list_items(db, task)
    decisions = _decide_all(listing)
    decisions[0]["decision"] = "pending"  # 非法取值
    with pytest.raises(ConfirmationError) as ei:
        svc.submit(db, task, decisions, user_id=1)
    assert ei.value.status == 400


def test_submit_is_idempotent(db, tmp_path):
    task = _make_task(db, tmp_path)
    svc = get_confirmation_service()
    listing = svc.list_items(db, task)
    svc.submit(db, task, _decide_all(listing, "agree"), user_id=1)
    first = db.query(TaskConfirmation).filter(TaskConfirmation.task_id == task.id).count()

    listing2 = svc.list_items(db, task)
    svc.submit(db, task, _decide_all(listing2, "reject"), user_id=1)
    second = db.query(TaskConfirmation).filter(TaskConfirmation.task_id == task.id).count()

    assert first == second == 7  # 重复提交只更新，不新增


def test_deliverable_change_invalidates_decision(tmp_path, db):
    task = _make_task(db, tmp_path)
    svc = get_confirmation_service()
    listing = svc.list_items(db, task)
    svc.submit(db, task, _decide_all(listing), user_id=1)

    # 交付物被重新生成：事项内容改变 → 指纹改变 → 旧决策不再命中
    new_doc = SAMPLE_DOC.replace("实际 PICO 要素", "更新后的 PICO 要素定义")
    Path(task.meta["deliverable_path"]).write_text(new_doc, encoding="utf-8")

    res = svc.list_items(db, task)
    assert res["stale_decisions"] >= 1
    assert res["progress"]["pending"] >= 1
    assert res["submitted"] is False


# ============================================================
# §8.2 拟新增用例（后端）：边界、容错、审计与越权
# ============================================================
def test_list_items_node_only_without_deliverable(db):
    """TC-BE-01：只含节点预置事项（无交付物）→ 仅 node 来源，deliverable 不可用。"""
    flow = TaskFlow(id=3, user_id=1, title="节点流", status="active")
    db.add(flow)
    task = TaskItem(
        id=30, flow_id=3, user_id=1, title="无交付物节点", status="done",
        meta={"confirm_items": ["是否采用盲法评估？", {"title": "样本量", "detail": "请确认最终样本量"}]},
    )
    db.add(task)
    db.commit()

    res = get_confirmation_service().list_items(db, task)
    assert res["deliverable"]["available"] is False
    assert res["progress"]["total"] == 2
    assert {it["source"] for it in res["items"]} == {"node"}
    assert all(it["category"] == "请确认事项" for it in res["items"])


def test_node_items_invalid_risk_normalized(db):
    """TC-BE-02：节点预置 dict 带非法 risk → 归一为 medium。"""
    flow = TaskFlow(id=4, user_id=1, title="风险流", status="active")
    db.add(flow)
    task = TaskItem(
        id=31, flow_id=4, user_id=1, title="节点", status="done",
        meta={"confirm_items": [{"title": "x", "detail": "y", "risk": "urgent"}]},
    )
    db.add(task)
    db.commit()

    res = get_confirmation_service().list_items(db, task)
    assert res["progress"]["total"] == 1
    assert res["items"][0]["risk"] == "medium"


def test_node_items_blank_detail_dropped(db):
    """TC-BE-03：节点预置空 detail 被丢弃 → total==0 且返回 message。"""
    flow = TaskFlow(id=5, user_id=1, title="空流", status="active")
    db.add(flow)
    task = TaskItem(
        id=32, flow_id=5, user_id=1, title="节点", status="done",
        meta={"confirm_items": ["", "  ", {"detail": ""}]},
    )
    db.add(task)
    db.commit()

    res = get_confirmation_service().list_items(db, task)
    assert res["progress"]["total"] == 0
    assert "message" in res


def test_submit_patch_updates_only_given_items(db, tmp_path):
    """TC-BE-04：先全量 agree，再仅提交 1 条 reject（补丁式）→ 成功且其余保持。"""
    task = _make_task(db, tmp_path)
    svc = get_confirmation_service()
    listing = svc.list_items(db, task)
    svc.submit(db, task, _decide_all(listing, "agree"), user_id=1)
    rows_before = db.query(TaskConfirmation).filter(TaskConfirmation.task_id == task.id).count()

    key0 = listing["items"][0]["item_key"]
    out = svc.submit(db, task, [{"item_key": key0, "decision": "reject", "note": ""}], user_id=1)

    rows_after = db.query(TaskConfirmation).filter(TaskConfirmation.task_id == task.id).count()
    assert rows_before == rows_after == 7  # 只更新，不新增
    assert out["progress"]["reject"] == 1
    assert out["progress"]["agree"] == 6
    assert out["progress"]["pending"] == 0


def test_submit_empty_decisions_rejected(db, tmp_path):
    """TC-BE-05：空 decisions 且无既有决策 → 400，提示含未确认事项标题。"""
    task = _make_task(db, tmp_path)
    with pytest.raises(ConfirmationError) as ei:
        get_confirmation_service().submit(db, task, [], user_id=1)
    assert ei.value.status == 400
    assert "未确认事项" in ei.value.message


def test_list_items_missing_deliverable_file_keeps_node(db):
    """TC-BE-06：交付物文件缺失但有节点预置 → 不抛错，仅返回 node 事项。"""
    flow = TaskFlow(id=6, user_id=1, title="缺失文件流", status="active")
    db.add(flow)
    task = TaskItem(
        id=33, flow_id=6, user_id=1, title="节点", status="done",
        meta={
            "deliverable_path": "/nonexistent/交付物.md",
            "deliverable_file": "交付物.md",
            "confirm_items": ["节点事项甲"],
        },
    )
    db.add(task)
    db.commit()

    res = get_confirmation_service().list_items(db, task)
    assert res["progress"]["total"] == 1
    assert {it["source"] for it in res["items"]} == {"node"}


def test_list_items_invalid_utf8_deliverable_tolerated(db, tmp_path):
    """TC-BE-07：交付物为非法 UTF-8 字节 → errors=ignore，不抛错且可解析。"""
    flow = TaskFlow(id=7, user_id=1, title="乱码流", status="active")
    db.add(flow)
    fp = tmp_path / "乱码.md"
    # 前置两个非法字节，后接合法 UTF-8 正文：errors="ignore" 应丢弃非法字节并正常解析
    fp.write_bytes(b"\xff\xfe" + "## 待确认事项\n\n1. 甲项内容\n".encode("utf-8"))
    task = TaskItem(
        id=34, flow_id=7, user_id=1, title="节点", status="done",
        meta={"deliverable_path": str(fp), "deliverable_file": fp.name},
    )
    db.add(task)
    db.commit()

    res = get_confirmation_service().list_items(db, task)  # 不应抛异常
    assert res["deliverable"]["available"] is True
    assert [it["detail"] for it in res["items"]] == ["甲项内容"]


def test_partial_agree_rule_triggered(db, tmp_path):
    """TC-BE-08：1 条 reject、0 supplement、其余 agree → partial_agree，且无 proceed_next。"""
    task = _make_task(db, tmp_path)
    svc = get_confirmation_service()
    listing = svc.list_items(db, task)
    decisions = _decide_all(listing)
    decisions[0]["decision"] = "reject"
    out = svc.submit(db, task, decisions, user_id=1)

    codes = [s["code"] for s in out["next_steps"]]
    assert "partial_agree" in codes
    assert "proceed_next" not in codes
    assert "revise_rejected" in codes


def test_proceed_next_mentions_terminal_node(db, tmp_path):
    """TC-BE-09：末节点无下游 → proceed_next 描述为「末节点或无下游依赖」。"""
    task = _make_task(db, tmp_path)  # 测试流内仅此一节点，无下游
    svc = get_confirmation_service()
    listing = svc.list_items(db, task)
    out = svc.submit(db, task, _decide_all(listing), user_id=1)

    step = [s for s in out["next_steps"] if s["code"] == "proceed_next"][0]
    assert "末节点或无下游依赖" in step["description"]


def test_batch_id_consistent_within_and_across_batches(db, tmp_path):
    """TC-BE-10：同批提交 batch_id 一致；跨批不同。"""
    task = _make_task(db, tmp_path)
    svc = get_confirmation_service()

    listing = svc.list_items(db, task)
    out1 = svc.submit(db, task, _decide_all(listing, "agree"), user_id=1)
    rows1 = db.query(TaskConfirmation).filter(TaskConfirmation.task_id == task.id).all()
    assert {r.batch_id for r in rows1} == {out1["batch_id"]}

    listing2 = svc.list_items(db, task)
    out2 = svc.submit(db, task, _decide_all(listing2, "reject"), user_id=1)
    rows2 = db.query(TaskConfirmation).filter(TaskConfirmation.task_id == task.id).all()
    assert {r.batch_id for r in rows2} == {out2["batch_id"]}
    assert out1["batch_id"] != out2["batch_id"]


def test_confirmation_endpoint_denies_foreign_task(db, tmp_path):
    """TC-BE-11：任务归属与访问者不一致 → 404（越权与不存在同处理）。"""
    import types

    from fastapi import HTTPException

    from backend.main import _load_confirmation_task

    task = _make_task(db, tmp_path)  # user_id=1

    foreign = types.SimpleNamespace(id=999, user_kind="hospital")
    with pytest.raises(HTTPException) as ei:
        _load_confirmation_task(db, task.id, foreign)
    assert ei.value.status_code == 404

    owner = types.SimpleNamespace(id=1, user_kind="hospital")
    assert _load_confirmation_task(db, task.id, owner).id == task.id


def test_parse_heading_with_parentheses_and_fullwidth_colon():
    """TC-BE-12：标题带括号与全角冒号仍可解析，不误判。"""
    doc = "正文。\n\n## 附：待确认事项（纯文本）：\n\n1. 甲项内容。\n2. 乙项内容。\n"
    items = parse_confirmations(doc, source="deliverable")
    assert [it["detail"] for it in items] == ["甲项内容。", "乙项内容。"]
