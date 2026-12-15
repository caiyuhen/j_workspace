"""聊天内容任务编排测试。

覆盖需求（对应产品设计的 2/3/4/5 项）：
2. **聊天内容解析模块**：从用户与助手聊天历史中提取任务标题 / 执行人 /
   截止时间 / 优先级 / 关联模块 / 来源消息，LLM 通道失败时回退确定性规则通道。
3. **聊天内容转任务流程的编排能力**：由提取结果落成任务流，支持节点新增 /
   调整 / 删除 / 排序 / 依赖配置，并做环检测与拓扑排序。
4. **聊天内容与生成任务的关联绑定**：节点保留来源会话与来源消息，可按节点
   回溯原始聊天上下文。
5. **集成稳定性**：端点层在真实 FastAPI 应用上跑通「提取 → 转任务流 →
   查看详情 → 回溯上下文 → 调整节点」的全链路，并校验跨用户隔离。

测试基建：
- 提取模块为同步纯函数（`use_llm=False` 时零外部依赖），故大部分用例直接调用。
- 服务层与端点层各起一个内存 SQLite（`Base.metadata.create_all`），
  不读写 data/medag.db；异步用例按项目惯例用 `asyncio.run` 包装
  （项目未引入 pytest-asyncio，见 tests/conftest.py 说明）。
"""
from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from backend.database.models import (
    Base,
    Conversation,
    ConversationMessage,
    TaskFlow,
    TaskItem,
    User,
)
from backend.modules.auth.service import get_auth_service
from backend.modules.task_orchestration import chat_task_extractor as cte
from backend.modules.task_orchestration.service import (
    TaskOrchestrationError,
    build_graph,
    compute_ready_status,
    find_cycles,
    get_task_orchestration_service,
    topological_order,
    unmet_dependencies,
)


# ============================================================
# 通用工具
# ============================================================
def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def _extract(messages, now=None, use_llm=False, llm_service=None):
    return _run(cte.extract_tasks(
        messages, llm_service=llm_service, now=now, use_llm=use_llm))


def _mk_engine():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False,
                           expire_on_commit=False)
    return engine, Session()


def _mk_user(db, username="orch_user", kind="personal"):
    return get_auth_service()._create_user(
        db, username, "secret123", user_kind=kind, role="member",
        display_name=username)


NOW = datetime(2026, 11, 11, 10, 0, 0)  # 周三


# ============================================================
# 一、聊天内容解析：规则通道（提取准确率基线）
# ============================================================
class TestRuleExtraction:
    def test_multi_field_message_extracted(self):
        """一句典型指派：标题 / 执行人 / 截止时间 / 优先级 / 模块全部到位。"""
        res = _extract(
            [{"id": 1, "role": "user",
              "content": "帮我生成一份研究方案，由张三负责，下周五前完成，这个比较紧急"}],
            now=NOW,
        )
        assert res["method"] == "rule"
        assert res["task_count"] == 1
        t = res["tasks"][0]
        assert t["title"] == "生成一份研究方案"
        assert t["assignee"] == "张三"
        assert t["due_text"] == "下周五"
        assert t["priority"] == "high"
        assert t["module"] == "protocol_generation"
        assert t["source_message_id"] == 1
        # due_at 已序列化为 ISO 字符串且落在未来
        assert datetime.fromisoformat(t["due_at"]).date() == datetime(2026, 11, 20).date()

    def test_comma_kept_inside_sentence_keeps_ownership(self):
        """逗号分隔的是同一任务的要素，不得被切成多个任务而丢归属。"""
        res = _extract(
            [{"id": 1, "role": "user",
              "content": "另外请李四负责eCRF设计，月底前提交"}],
            now=NOW,
        )
        assert res["task_count"] == 1
        t = res["tasks"][0]
        assert t["assignee"] == "李四"
        assert t["due_text"] == "月底"
        assert t["module"] == "ecrf_design"
        # 连接词前缀已清理
        assert not t["title"].startswith("另外")

    def test_multiline_enumeration_splits_tasks(self):
        """换行 / 序号枚举的多条待办要各自成任务。"""
        content = "1. 3天内完成样本量计算\n2. 请王五检索文献，本周五前"
        res = _extract([{"id": 3, "role": "user", "content": content}], now=NOW)
        assert res["task_count"] == 2
        modules = {t["module"] for t in res["tasks"]}
        assert modules == {"sample_size", "literature_search"}
        dues = {t["due_text"] for t in res["tasks"]}
        assert dues == {"3天内", "本周五"}

    def test_question_sentence_not_extracted(self):
        res = _extract([{"id": 1, "role": "user", "content": "我们下一步怎么做比较好？"}])
        assert res["task_count"] == 0

    def test_assistant_completion_statement_not_extracted(self):
        """助手的完成陈述「研究方案已经生成」不得被误抽为待办。"""
        res = _extract([
            {"id": 2, "role": "ai", "content": "好的，研究方案已经生成。您还需要做什么？"},
        ])
        assert res["task_count"] == 0

    def test_assistant_suggestion_with_due_extracted(self):
        """助手提出的、带明确截止时间的建议应被采纳。"""
        res = _extract([
            {"id": 5, "role": "ai",
             "content": "建议王五在下周五前完成统计分析计划，务必优先处理。"},
        ], now=NOW)
        assert res["task_count"] == 1
        t = res["tasks"][0]
        assert t["module"] == "sap_generation"
        assert t["due_text"] == "下周五"
        assert t["priority"] == "high"

    def test_no_fabrication_without_evidence(self):
        """无明确依据时不臆造执行人与截止时间。"""
        res = _extract([{"id": 1, "role": "user", "content": "整理一下入组名单"}])
        assert res["task_count"] == 1
        t = res["tasks"][0]
        assert t["assignee"] == ""
        assert t["due_text"] == ""
        assert t["due_at"] is None
        assert t["module"] is None

    def test_no_task_message_yields_warning(self):
        res = _extract([{"id": 1, "role": "user", "content": "你好"}])
        assert res["task_count"] == 0
        assert any("未从聊天内容中识别出可执行任务" in w for w in res["warnings"])

    def test_empty_messages_warns(self):
        res = _extract([])
        assert res["task_count"] == 0
        assert any("没有可用于提取的消息" in w for w in res["warnings"])

    def test_normalize_messages_accepts_orm_like(self):
        class _M:
            def __init__(self, i, r, c):
                self.id, self.role, self.content = i, r, c

        msgs = cte.normalize_messages([_M(1, "user", "写标书"), _M(2, "ai", "好的")])
        assert msgs[0] == {"id": 1, "role": "user", "content": "写标书"}
        assert msgs[1]["role"] == "ai"


class TestDueParsing:
    @pytest.mark.parametrize("text,expected", [
        ("今天", datetime(2026, 11, 11, 10, 0)),
        ("明天", datetime(2026, 11, 12, 10, 0)),
        ("3天内", datetime(2026, 11, 14, 10, 0)),
        ("五天后", datetime(2026, 11, 16, 10, 0)),
        ("本周五", datetime(2026, 11, 13, 23, 59)),
        ("下周五", datetime(2026, 11, 20, 23, 59)),
        ("月底", datetime(2026, 11, 30, 23, 59)),
    ])
    def test_relative_expressions(self, text, expected):
        assert cte.parse_due_text(text, now=NOW) == expected

    def test_absolute_date_rolls_to_next_year_when_past(self):
        # 11月11日提到「9月30日」→ 已过，视为明年
        got = cte.parse_due_text("9月30日", now=NOW)
        assert got is not None and got.year == 2027 and got.month == 9 and got.day == 30

    @pytest.mark.parametrize("text", ["尽快", "有结果后再说", "", "下周"])
    def test_unparseable_returns_none(self, text):
        assert cte.parse_due_text(text, now=NOW) is None


class TestPriorityAndModule:
    @pytest.mark.parametrize("raw,expected", [
        ("high", "high"), ("紧急", "high"), ("尽快处理", "high"), ("P1", "high"),
        ("low", "low"), ("低优先级", "low"), ("不急", "low"),
        ("medium", "medium"), ("普通", "medium"), ("", "medium"), (None, "medium"),
    ])
    def test_normalize_priority(self, raw, expected):
        assert cte.normalize_priority(raw) == expected

    @pytest.mark.parametrize("text,expected", [
        ("生成统计分析计划", "sap_generation"),
        ("写个课题标书", "proposal_writing"),
        ("做一份eCRF设计", "ecrf_design"),
        ("检索相关文献", "literature_search"),
        ("随便聊聊", None),
    ])
    def test_detect_module(self, text, expected):
        assert cte.detect_module(text) == expected


# ============================================================
# 二、聊天内容解析：LLM 通道与回退
# ============================================================
class _FakeLLM:
    def __init__(self, payload, *, available=True):
        self._payload = payload
        self._available = available
        self.calls = 0

    def is_available(self):
        return self._available

    async def chat_completion(self, messages=None, **kwargs):
        self.calls += 1
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class TestLlmChannel:
    def test_llm_json_used_when_available(self):
        payload = json.dumps({"tasks": [{
            "title": "生成研究方案", "description": "写方案",
            "assignee": "张三", "due_text": "下周五",
            "priority": "高", "module": "protocol_generation",
            "source_message_id": 7, "depends_on_index": [],
        }]}, ensure_ascii=False)
        llm = _FakeLLM(payload)
        res = _extract(
            [{"id": 7, "role": "user", "content": "帮我生成研究方案"}],
            now=NOW, use_llm=True, llm_service=llm,
        )
        assert res["method"] == "llm"
        assert llm.calls == 1
        t = res["tasks"][0]
        assert t["title"] == "生成研究方案"
        assert t["priority"] == "high"          # 「高」被归一化
        assert t["source_message_id"] == 7
        assert t["due_at"] is not None

    def test_llm_bad_json_falls_back_to_rule(self):
        llm = _FakeLLM("这不是 JSON，模型跑偏了")
        res = _extract(
            [{"id": 1, "role": "user", "content": "3天内完成样本量计算"}],
            now=NOW, use_llm=True, llm_service=llm,
        )
        assert res["method"] == "rule"
        assert res["task_count"] == 1
        assert any("回退规则提取" in w for w in res["warnings"])

    def test_llm_exception_falls_back_to_rule(self):
        llm = _FakeLLM(RuntimeError("上游 500"))
        res = _extract(
            [{"id": 1, "role": "user", "content": "3天内完成样本量计算"}],
            now=NOW, use_llm=True, llm_service=llm,
        )
        assert res["method"] == "rule"
        assert res["task_count"] == 1

    def test_llm_unavailable_falls_back(self):
        llm = _FakeLLM("{}", available=False)
        res = _extract(
            [{"id": 1, "role": "user", "content": "写个标书"}],
            now=NOW, use_llm=True, llm_service=llm,
        )
        assert res["method"] == "rule"
        assert llm.calls == 0

    def test_llm_rows_sanitized(self):
        """模型编造的模块 / 来源 id / 越界依赖序号必须被清理。"""
        payload = json.dumps({"tasks": [{
            "title": "整理数据", "assignee": "",
            "module": "不存在的模块", "priority": "unknown",
            "source_message_id": 999,           # 不在本次记录中
            "depends_on_index": [5],            # 超出任务总数
        }]}, ensure_ascii=False)
        res = _extract(
            [{"id": 1, "role": "user", "content": "整理数据"}],
            now=NOW, use_llm=True, llm_service=_FakeLLM(payload),
        )
        t = res["tasks"][0]
        assert t["module"] is None
        assert t["priority"] == "medium"
        assert t["source_message_id"] is None
        assert t["depends_on_index"] == []


# ============================================================
# 三、编排：依赖计算纯函数
# ============================================================
class TestDependencyMath:
    @staticmethod
    def _tasks():
        # 1 → 2 → 4；3 独立
        return [
            {"id": 1, "depends_on": [], "status": "done", "order_index": 0},
            {"id": 2, "depends_on": [1], "status": "pending", "order_index": 1},
            {"id": 3, "depends_on": [], "status": "pending", "order_index": 2},
            {"id": 4, "depends_on": [2], "status": "pending", "order_index": 3},
        ]

    def test_build_graph_drops_foreign_and_self(self):
        tasks = self._tasks()
        tasks[0]["depends_on"] = [99, 1]  # 不存在 + 自依赖
        g = build_graph(tasks)
        assert g[1] == []
        assert g[2] == [1]

    def test_topological_order_respects_dependencies(self):
        order = topological_order(self._tasks())
        assert order.index(1) < order.index(2) < order.index(4)

    def test_cycle_detected(self):
        tasks = [
            {"id": 1, "depends_on": [2], "status": "pending"},
            {"id": 2, "depends_on": [1], "status": "pending"},
        ]
        cycles = find_cycles(build_graph(tasks))
        assert set(cycles) == {1, 2}
        with pytest.raises(TaskOrchestrationError):
            topological_order(tasks)

    def test_unmet_dependencies_and_ready_status(self):
        tasks = self._tasks()
        # 1 已 done → 无未完成前置
        assert unmet_dependencies(tasks[1], tasks) == []
        # 把 1 改回未完成 → 2 被阻塞
        tasks[0]["status"] = "pending"
        assert unmet_dependencies(tasks[1], tasks) == [1]
        # 1、2 完成后，3、4 无未完成前置 → ready
        tasks[0]["status"] = "done"
        tasks[1]["status"] = "done"
        compute_ready_status(tasks)
        by_id = {t["id"]: t["status"] for t in tasks}
        assert by_id[3] == "ready"
        assert by_id[4] == "ready"

    def test_ready_status_does_not_touch_running(self):
        tasks = [
            {"id": 1, "depends_on": [], "status": "running"},
            {"id": 2, "depends_on": [], "status": "done"},
            {"id": 3, "depends_on": [], "status": "failed"},
        ]
        compute_ready_status(tasks)
        assert [t["status"] for t in tasks] == ["running", "done", "failed"]


# ============================================================
# 四、编排服务：任务流 CRUD / 依赖 / 回溯
# ============================================================
@pytest.fixture()
def db():
    engine, session = _mk_engine()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture()
def svc():
    return get_task_orchestration_service()


class TestFlowService:
    def test_create_flow_maps_depends_on_index_to_real_ids(self, db, svc):
        uid = _mk_user(db).id
        flow = svc.create_flow(
            db, user_id=uid, title="聊天任务流",
            tasks=[
                {"title": "检索文献", "module": "literature_search"},
                {"title": "计算样本量", "module": "sample_size", "depends_on_index": [1]},
                {"title": "生成 SAP", "module": "sap_generation", "depends_on_index": [2]},
            ],
        )
        tasks = flow["tasks"]
        assert flow["task_count"] == 3
        ids = [t["id"] for t in tasks]
        assert tasks[1]["depends_on"] == [ids[0]]
        assert tasks[2]["depends_on"] == [ids[1]]
        # 拓扑执行顺序 = 提交顺序（链式依赖）
        assert flow["execution_order"] == ids
        assert flow["progress"] == {"total": 3, "done": 0, "percent": 0.0}

    def test_create_flow_with_cycle_raises_and_rolls_back(self, db, svc):
        uid = _mk_user(db).id
        with pytest.raises(TaskOrchestrationError):
            svc.create_flow(
                db, user_id=uid, title="环",
                tasks=[
                    {"title": "A", "depends_on_index": [2]},
                    {"title": "B", "depends_on_index": [1]},
                ],
            )
        assert db.query(TaskFlow).count() == 0

    def test_add_update_delete_task(self, db, svc):
        uid = _mk_user(db).id
        flow = svc.create_flow(db, user_id=uid, title="流")
        fid = flow["id"]

        flow = svc.add_task(db, fid, {"title": "新增节点", "module": "sap_generation"}, user_id=uid)
        new_id = [t["id"] for t in flow["tasks"] if t["title"] == "新增节点"][0]
        assert flow["task_count"] == 1
        assert flow["tasks"][0]["meta"].get("origin") == "manual"

        flow = svc.update_task(db, fid, new_id, {
            "assignee": "李四", "priority": "high", "status": "done",
            "due_text": "月底",
        }, user_id=uid)
        t = flow["tasks"][0]
        assert t["assignee"] == "李四"
        assert t["priority"] == "high"
        assert t["status"] == "done"
        assert flow["progress"]["percent"] == 100.0

        flow = svc.delete_task(db, fid, new_id, user_id=uid)
        assert flow["task_count"] == 0

    def test_delete_task_removes_dangling_dependency(self, db, svc):
        uid = _mk_user(db).id
        flow = svc.create_flow(db, user_id=uid, title="流", tasks=[
            {"title": "A"}, {"title": "B", "depends_on_index": [1]},
        ])
        ids = [t["id"] for t in flow["tasks"]]
        flow = svc.delete_task(db, flow["id"], ids[0], user_id=uid)
        assert flow["tasks"][0]["depends_on"] == []   # 悬空依赖被摘除

    def test_update_task_dependency_cycle_rejected(self, db, svc):
        uid = _mk_user(db).id
        flow = svc.create_flow(db, user_id=uid, title="流", tasks=[
            {"title": "A"}, {"title": "B"},
        ])
        a, b = [t["id"] for t in flow["tasks"]]
        svc.update_task(db, flow["id"], b, {"depends_on": [a]}, user_id=uid)
        with pytest.raises(TaskOrchestrationError):
            svc.update_task(db, flow["id"], a, {"depends_on": [b]}, user_id=uid)

    def test_reorder_tasks(self, db, svc):
        uid = _mk_user(db).id
        flow = svc.create_flow(db, user_id=uid, title="流", tasks=[
            {"title": "A"}, {"title": "B"}, {"title": "C"},
        ])
        ids = [t["id"] for t in flow["tasks"]]
        flow = svc.reorder_tasks(db, flow["id"], [ids[2], ids[0], ids[1]], user_id=uid)
        assert [t["id"] for t in flow["tasks"]] == [ids[2], ids[0], ids[1]]

    def test_ownership_isolation(self, db, svc):
        ua, ub = _mk_user(db, "ua").id, _mk_user(db, "ub").id
        fid = svc.create_flow(db, user_id=ua, title="甲的流")["id"]
        assert svc.get_flow(db, fid, user_id=ua) is not None
        assert svc.get_flow(db, fid, user_id=ub) is None       # 越权看不到
        assert svc.list_flows(db, user_id=ub) == []
        with pytest.raises(TaskOrchestrationError):
            svc.add_task(db, fid, {"title": "x"}, user_id=ub)

    def test_list_flows_filters(self, db, svc):
        uid = _mk_user(db).id
        svc.create_flow(db, user_id=uid, title="流1", conversation_id=11)
        svc.create_flow(db, user_id=uid, title="流2", conversation_id=22)
        assert len(svc.list_flows(db, user_id=uid)) == 2
        assert len(svc.list_flows(db, user_id=uid, conversation_id=11)) == 1

    def test_get_task_context_returns_source_window(self, db, svc):
        uid = _mk_user(db).id
        conv = Conversation(title="研究讨论", user_id=uid, message_count=0)
        db.add(conv)
        db.flush()
        msgs = []
        for i in range(10):
            m = ConversationMessage(
                conversation_id=conv.id, role="user" if i % 2 == 0 else "ai",
                content=f"消息{i}", module="general")
            db.add(m)
            db.flush()
            msgs.append(m.id)
        db.commit()

        anchor = msgs[5]
        flow = svc.create_flow(db, user_id=uid, title="流", conversation_id=conv.id, tasks=[
            {"title": "任务A", "source_message_id": anchor},
        ])
        tid = flow["tasks"][0]["id"]

        ctx = svc.get_task_context(db, tid, user_id=uid, window=2)
        assert ctx["conversation_title"] == "研究讨论"
        assert ctx["source_message_id"] == anchor
        # 以锚点为中心的前后各 2 条，共 5 条
        assert len(ctx["messages"]) == 5
        assert [m["id"] for m in ctx["messages"]] == msgs[3:8]
        assert sum(1 for m in ctx["messages"] if m["is_source"]) == 1
        # 越权回溯落空
        assert svc.get_task_context(db, tid, user_id=uid + 999) is None

    def test_get_task_context_manual_task_has_note(self, db, svc):
        uid = _mk_user(db).id
        flow = svc.create_flow(db, user_id=uid, title="流", tasks=[{"title": "手工"}] )
        tid = flow["tasks"][0]["id"]
        ctx = svc.get_task_context(db, tid, user_id=uid)
        assert ctx["messages"] == []
        assert "未绑定来源会话" in ctx["note"]


class TestTaskExecutionGating:
    def test_task_without_module_rejected(self, db, svc):
        uid = _mk_user(db).id
        flow = svc.create_flow(db, user_id=uid, title="流", tasks=[{"title": "无模块"}])
        tid = flow["tasks"][0]["id"]
        res = _run(svc.execute_task(db, tid, user_id=uid))
        assert res["success"] is False
        assert "未关联可执行模块" in res["error"]

    def test_task_blocked_by_unfinished_dependency(self, db, svc):
        uid = _mk_user(db).id
        flow = svc.create_flow(db, user_id=uid, title="流", tasks=[
            {"title": "前置", "module": "literature_search"},
            {"title": "后续", "module": "sap_generation", "depends_on_index": [1]},
        ])
        first, second = [t["id"] for t in flow["tasks"]]
        res = _run(svc.execute_task(db, second, user_id=uid))
        assert res["success"] is False
        assert res["blocked_by"] == [first]

    def test_mark_done_unlocks_dependent_node(self, db, svc):
        """无模块节点「标记完成」后，依赖它的后续节点应自动变为可执行。

        对应前端「标记完成」按钮：无模块节点无法被引擎执行，只能手动置 done，
        置 done 后 serialize_flow 重算就绪态，后续 pending 节点转为 ready。
        """
        uid = _mk_user(db).id
        flow = svc.create_flow(db, user_id=uid, title="流", tasks=[
            {"title": "整理资料"},                                # 无模块，无依赖
            {"title": "撰写方案", "depends_on_index": [1]},        # 无模块，依赖 #1
        ])
        first, second = [t["id"] for t in flow["tasks"]]
        by_id = {t["id"]: t for t in flow["tasks"]}
        # 初始：前置无依赖 → ready；后续有未完成前置 → pending
        assert by_id[first]["status"] == "ready"
        assert by_id[second]["status"] == "pending"
        assert flow["progress"]["done"] == 0

        res = svc.update_task(db, flow["id"], first, {"status": "done"})
        marked = {t["id"]: t for t in res["tasks"]}
        assert marked[first]["status"] == "done"
        assert marked[second]["status"] == "ready"     # 依赖已满足，解锁
        assert marked[second]["blocked_by"] == []
        assert res["progress"]["done"] == 1

    def test_execute_rejects_not_ready_node(self, db, svc):
        """依赖未满足的节点即使有模块也不可执行（与前端按钮置灰一致）。"""
        uid = _mk_user(db).id
        flow = svc.create_flow(db, user_id=uid, title="流", tasks=[
            {"title": "前置", "module": "literature_search"},
            {"title": "后续", "module": "literature_search", "depends_on_index": [1]},
        ])
        first, second = [t["id"] for t in flow["tasks"]]
        blocked = _run(svc.execute_task(db, second, user_id=uid))
        assert blocked["success"] is False
        assert blocked["blocked_by"] == [first]


class TestAutoExecuteFlow:
    """整条流「自动执行」：无模块节点标记完成、有模块节点依次执行、失败即停。"""

    @staticmethod
    def _stub_execute(monkeypatch, svc, fail_module=None):
        """把真实引擎执行替换为确定性桩，避免单测触发 LLM。"""
        from backend.database.models import TaskItem

        async def _fake(db, task_id, *, user_id=None, project_context="", **kwargs):
            task = db.query(TaskItem).filter(TaskItem.id == task_id).first()
            if fail_module and task.module == fail_module:
                task.status = "failed"
                db.commit()
                return {"success": False, "task_id": task_id, "error": "桩：模拟执行失败"}
            task.status = "done"
            db.commit()
            return {"success": True, "task_id": task_id, "status": "done", "reply": "内容"}

        monkeypatch.setattr(svc, "execute_task", _fake, raising=False)

    def test_auto_execute_advances_all_nodes_in_dependency_order(self, db, svc, monkeypatch):
        uid = _mk_user(db).id
        flow = svc.create_flow(db, user_id=uid, title="流", tasks=[
            {"title": "A 无模块"},
            {"title": "B 有模块", "module": "literature_search", "depends_on_index": [1]},
            {"title": "C 无模块", "depends_on_index": [2]},
        ])
        self._stub_execute(monkeypatch, svc)

        res = _run(svc.auto_execute_flow(db, flow["id"], user_id=uid))

        assert res["success"] is True
        assert res["remaining"] == []
        # 推进顺序严格遵循依赖：A → B → C，且无模块节点走 mark_done、有模块走 execute
        assert [(e["title"], e["action"]) for e in res["executed"]] == [
            ("A 无模块", "mark_done"),
            ("B 有模块", "execute"),
            ("C 无模块", "mark_done"),
        ]
        assert {t["status"] for t in res["flow"]["tasks"]} == {"done"}
        assert res["flow"]["progress"]["percent"] == 100.0
        # 全部完成后流状态自动置 completed，避免停在进行中
        assert res["flow"]["status"] == "completed"

    def test_auto_execute_skips_already_done_nodes(self, db, svc, monkeypatch):
        """重跑应跳过已完成节点（失败后重跑可续做，不重复生成）。"""
        uid = _mk_user(db).id
        flow = svc.create_flow(db, user_id=uid, title="流", tasks=[
            {"title": "A 无模块"},
            {"title": "B 有模块", "module": "literature_search", "depends_on_index": [1]},
        ])
        self._stub_execute(monkeypatch, svc)

        _run(svc.auto_execute_flow(db, flow["id"], user_id=uid))
        again = _run(svc.auto_execute_flow(db, flow["id"], user_id=uid))

        assert again["success"] is True
        assert again["executed"] == []          # 均已 done，无节点被重复处理

    def test_auto_execute_stops_at_failed_node(self, db, svc, monkeypatch):
        uid = _mk_user(db).id
        flow = svc.create_flow(db, user_id=uid, title="流", tasks=[
            {"title": "前置", "module": "literature_search"},
            {"title": "后续", "module": "sap_generation", "depends_on_index": [1]},
        ])
        by_title = {t["title"]: t["id"] for t in flow["tasks"]}
        self._stub_execute(monkeypatch, svc, fail_module="literature_search")

        res = _run(svc.auto_execute_flow(db, flow["id"], user_id=uid))

        assert res["success"] is False
        assert res["failed_task_id"] == by_title["前置"]
        assert len(res["executed"]) == 1        # 失败即停，不再推进后续节点
        status = {t["title"]: t["status"] for t in res["flow"]["tasks"]}
        assert status["前置"] == "failed"
        assert status["后续"] != "done"
        assert res["flow"]["status"] != "completed"

    def test_auto_execute_missing_flow(self, db, svc):
        res = _run(svc.auto_execute_flow(db, 999999, user_id=1))
        assert res["success"] is False
        assert "不存在" in res["error"]


class TestTaskDeliverable:
    """节点产出落盘：任务流执行不写对话消息，交付物由 _persist_deliverable 落文件。"""

    @staticmethod
    def _task(module):
        from backend.database.models import TaskItem

        return TaskItem(title="节点", module=module, status="done")

    def test_deliverable_module_saved_to_disk(self, svc, tmp_path, monkeypatch):
        import backend.core.deliverable_storage as ds

        monkeypatch.setattr(ds.settings, "OUTPUT_DIR", tmp_path)
        path = svc._persist_deliverable(
            self._task("literature_search"), "## 文献检索结果\n\n正文内容", None,
            "测试项目", None,
        )
        assert path and Path(path).is_file()
        assert Path(path).name.startswith("文献检索_")
        assert "文献检索结果" in Path(path).read_text(encoding="utf-8")

    def test_deliverable_module_not_saved(self, svc, tmp_path, monkeypatch):
        """非交付物模块（如项目管理）不落盘，避免把操作回执当正式文档。"""
        import backend.core.deliverable_storage as ds

        monkeypatch.setattr(ds.settings, "OUTPUT_DIR", tmp_path)
        path = svc._persist_deliverable(
            self._task("project_management"), "已切换项目", None, "独立对话", None,
        )
        assert path is None
        assert list(tmp_path.glob("*.md")) == []

    def test_engine_file_path_reused_without_rewrite(self, svc):
        """引擎（命中生成器）已落盘时直接复用，不重复写一份。"""
        path = svc._persist_deliverable(
            self._task("literature_search"), "内容", {"file_path": "/tmp/engine.md"},
            "独立对话", None,
        )
        assert path == "/tmp/engine.md"

    def test_empty_reply_not_saved(self, svc):
        assert svc._persist_deliverable(
            self._task("literature_search"), "   ", None, "独立对话", None) is None


# ============================================================
# 四·五、结构化确认通道（TRAE 式一等确认通道）
# ============================================================
class TestStructuredConfirmChannel:
    """模型输出 medag-confirm 块 → 解析为一等事项落 meta，并从交付物正文剥离。"""

    @staticmethod
    def _stub_engine(monkeypatch, reply: str):
        import backend.core.engine as eng

        class _StubEngine:
            def __init__(self, *args, **kwargs):
                pass

            async def process(self, request):
                return {"reply": reply, "data": {}}

        monkeypatch.setattr(eng, "HookLoopEngine", _StubEngine)

    def test_block_extracted_persisted_and_stripped(self, db, svc, tmp_path, monkeypatch):
        import backend.core.deliverable_storage as ds
        from backend.database.models import TaskItem

        monkeypatch.setattr(ds.settings, "OUTPUT_DIR", tmp_path)
        self._stub_engine(
            monkeypatch,
            "# 文献检索结果\n\n正文内容。\n\n"
            "```medag-confirm\n"
            '{"items": [{"title": "样本量", "detail": "最终样本量需确认", "risk": "high"}]}\n'
            "```\n",
        )

        uid = _mk_user(db).id
        flow = svc.create_flow(db, user_id=uid, title="流", tasks=[
            {"title": "检索", "module": "literature_search"},
        ])
        tid = flow["tasks"][0]["id"]
        res = _run(svc.execute_task(db, tid, user_id=uid))

        assert res["success"] is True
        # 结构化块已从返回正文剥离（不再以原始 JSON 形式出现在对话文本）
        assert "medag-confirm" not in res["reply"]
        # 解析结果落 meta，供确认服务以 source=structured 聚合
        task = db.query(TaskItem).filter(TaskItem.id == tid).one()
        assert task.meta["confirm_items_structured"] == [
            {"title": "样本量", "detail": "最终样本量需确认", "risk": "high"}
        ]
        # 交付物文件同样不含该块（不污染交付物/质检）
        saved = Path(res["deliverable_path"]).read_text(encoding="utf-8")
        assert "medag-confirm" not in saved

    def test_no_block_leaves_meta_clean(self, db, svc, tmp_path, monkeypatch):
        import backend.core.deliverable_storage as ds
        from backend.database.models import TaskItem

        monkeypatch.setattr(ds.settings, "OUTPUT_DIR", tmp_path)
        self._stub_engine(monkeypatch, "# 结果\n\n正文，无确认块。\n")

        uid = _mk_user(db).id
        flow = svc.create_flow(db, user_id=uid, title="流2", tasks=[
            {"title": "检索", "module": "literature_search"},
        ])
        tid = flow["tasks"][0]["id"]
        _run(svc.execute_task(db, tid, user_id=uid))

        task = db.query(TaskItem).filter(TaskItem.id == tid).one()
        assert "confirm_items_structured" not in (task.meta or {})


# ============================================================
# 五、集成：真实 FastAPI 应用上的全链路
# ============================================================
@pytest.fixture()
def api(monkeypatch):
    """在 backend.main 的真实 app 上跑端点，仅替换 DB 与当前用户依赖。

    注意：backend.main 注册了全局登录守卫中间件，它直接调用
    `get_request_user(request, db)` 校验登录态。测试里把该函数
    替换为固定返回夹具用户，从而绕过真实令牌 / 真实库。
    """
    import backend.main as main

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False,
                           expire_on_commit=False)
    db = Session()
    get_auth_service()._purge_user_files = lambda uid: None
    actor = {}

    def _override_db():
        try:
            yield db
        finally:
            pass

    def _override_user():
        return db.query(User).filter(User.id == actor["uid"]).first()

    def _fake_request_user(request, _db):
        return db.query(User).filter(User.id == actor["uid"]).first()

    monkeypatch.setattr(main, "get_request_user", _fake_request_user)
    main.app.dependency_overrides[main.get_db] = _override_db
    main.app.dependency_overrides[main.get_optional_user] = _override_user
    client = TestClient(main.app)

    ua = _mk_user(db, "api_a")
    ub = _mk_user(db, "api_b")
    conv = Conversation(title="研究方案讨论", user_id=ua.id, message_count=0)
    db.add(conv)
    db.flush()
    m1 = ConversationMessage(conversation_id=conv.id, role="user",
                             content="帮我生成一份研究方案，由张三负责，下周五前完成，比较紧急",
                             module="general")
    m2 = ConversationMessage(conversation_id=conv.id, role="ai",
                             content="好的，研究方案已经生成。", module="general")
    m3 = ConversationMessage(conversation_id=conv.id, role="user",
                             content="3天内完成样本量计算", module="general")
    db.add_all([m1, m2, m3])
    db.commit()
    actor["uid"] = ua.id

    yield {
        "client": client, "db": db, "actor": actor,
        "conv_id": conv.id, "m3_id": m3.id,
        "ua": ua.id, "ub": ub.id,
    }
    client.close()
    main.app.dependency_overrides.clear()
    db.close()
    engine.dispose()


def _as(api, uid):
    api["actor"]["uid"] = uid


class TestApiIntegration:
    def test_full_flow_extract_to_context(self, api):
        c = api["client"]

        # 1) 提取候选（规则通道，避免触网）
        r = c.post(f"/api/v1/conversations/{api['conv_id']}/extract-tasks",
                   json={"use_llm": False, "limit": 40})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["success"] is True
        assert body["task_count"] == 2           # 助手完成陈述被排除

        # 2) 落成任务流
        r = c.post(f"/api/v1/conversations/{api['conv_id']}/task-flows",
                   json={"use_llm": False, "limit": 40})
        assert r.status_code == 200, r.text
        flow = r.json()["flow"]
        fid = flow["id"]
        assert flow["task_count"] == 2

        # 3) 查看详情（含拓扑执行顺序）
        r = c.get(f"/api/v1/task-flows/{fid}")
        assert r.status_code == 200, r.text
        flow = r.json()["flow"]
        assert flow["execution_order"]
        assert len(flow["execution_order"]) == 2

        # 4) 回溯来源聊天上下文
        task = next(t for t in flow["tasks"] if t["source_message_id"] == api["m3_id"])
        r = c.get(f"/api/v1/tasks/{task['id']}/context", params={"window": 3})
        assert r.status_code == 200, r.text
        ctx = r.json()["context"]
        assert ctx["conversation_title"] == "研究方案讨论"
        assert any(m["id"] == api["m3_id"] and m["is_source"] for m in ctx["messages"])

        # 5) 调整节点 + 新增带依赖的节点
        r = c.put(f"/api/v1/task-flows/{fid}/tasks/{task['id']}",
                  json={"priority": "high", "assignee": "李四"})
        assert r.status_code == 200, r.text
        updated = [t for t in r.json()["flow"]["tasks"] if t["id"] == task["id"]][0]
        assert updated["priority"] == "high" and updated["assignee"] == "李四"

        r = c.post(f"/api/v1/task-flows/{fid}/tasks",
                   json={"title": "生成 SAP", "module": "sap_generation",
                         "depends_on": [task["id"]]})
        assert r.status_code == 200, r.text
        assert r.json()["flow"]["task_count"] == 3

        # 6) 列表可见
        r = c.get("/api/v1/task-flows", params={"conversation_id": api["conv_id"]})
        assert r.status_code == 200
        assert r.json()["total"] == 1

    def test_cross_user_isolation_on_api(self, api):
        c = api["client"]
        r = c.post(f"/api/v1/conversations/{api['conv_id']}/task-flows",
                   json={"use_llm": False, "limit": 40})
        fid = r.json()["flow"]["id"]

        _as(api, api["ub"])
        # 乙看不到甲的会话，也拿不到甲的任务流
        assert c.post(f"/api/v1/conversations/{api['conv_id']}/extract-tasks",
                      json={"use_llm": False}).status_code == 404
        assert c.get(f"/api/v1/task-flows/{fid}").status_code == 404
        assert c.get("/api/v1/task-flows").json()["total"] == 0

    def test_extract_from_empty_conversation_returns_warning(self, api):
        c = api["client"]
        db = api["db"]
        empty = Conversation(title="空会话", user_id=api["ua"], message_count=0)
        db.add(empty)
        db.commit()
        r = c.post(f"/api/v1/conversations/{empty.id}/extract-tasks",
                   json={"use_llm": False})
        assert r.status_code == 200
        assert r.json()["task_count"] == 0

    def test_mark_node_done_via_api_unlocks_next(self, api):
        """前端「标记完成」实际走的 PUT 节点接口：置 done 后后续节点转 ready。"""
        c = api["client"]
        r = c.post("/api/v1/task-flows", json={"title": "手工流"})
        assert r.status_code == 200, r.text
        fid = r.json()["flow"]["id"]

        r = c.post(f"/api/v1/task-flows/{fid}/tasks", json={"title": "整理资料"})
        first = r.json()["flow"]["tasks"][0]["id"]
        r = c.post(f"/api/v1/task-flows/{fid}/tasks",
                   json={"title": "撰写方案", "depends_on": [first]})
        flow = r.json()["flow"]
        by_id = {t["id"]: t for t in flow["tasks"]}
        second = [tid for tid in by_id if tid != first][0]
        assert by_id[first]["status"] == "ready"
        assert by_id[second]["status"] == "pending"

        r = c.put(f"/api/v1/task-flows/{fid}/tasks/{first}", json={"status": "done"})
        assert r.status_code == 200, r.text
        flow = r.json()["flow"]
        by_id = {t["id"]: t for t in flow["tasks"]}
        assert by_id[first]["status"] == "done"
        assert by_id[second]["status"] == "ready"
        assert flow["progress"]["done"] == 1

    def test_auto_execute_endpoint_runs_whole_flow(self, api, monkeypatch):
        """前端「自动执行」端点：一条请求按依赖顺序把整条流推进到全部完成。"""
        from backend.database.models import TaskItem
        from backend.modules.task_orchestration.service import (
            get_task_orchestration_service,
        )

        c = api["client"]
        r = c.post("/api/v1/task-flows", json={"title": "自动流"})
        assert r.status_code == 200, r.text
        fid = r.json()["flow"]["id"]
        r = c.post(f"/api/v1/task-flows/{fid}/tasks", json={"title": "A 无模块"})
        a = r.json()["flow"]["tasks"][0]["id"]
        r = c.post(f"/api/v1/task-flows/{fid}/tasks",
                   json={"title": "B 有模块", "module": "literature_search",
                         "depends_on": [a]})
        assert r.status_code == 200, r.text

        # 桩掉真实引擎，避免端点测试触发 LLM
        svc = get_task_orchestration_service()

        async def _fake(db, task_id, *, user_id=None, project_context="", **kwargs):
            t = db.query(TaskItem).filter(TaskItem.id == task_id).first()
            t.status = "done"
            db.commit()
            return {"success": True, "task_id": task_id, "status": "done", "reply": "ok"}

        monkeypatch.setattr(svc, "execute_task", _fake, raising=False)

        r = c.post(f"/api/v1/task-flows/{fid}/auto-execute")
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["success"] is True
        assert body["remaining"] == []
        assert body["flow"]["progress"]["percent"] == 100.0
        assert body["flow"]["status"] == "completed"

    def test_auto_execute_endpoint_cross_user_404(self, api):
        c = api["client"]
        r = c.post("/api/v1/task-flows", json={"title": "私密流"})
        assert r.status_code == 200, r.text
        fid = r.json()["flow"]["id"]

        _as(api, api["ub"])
        assert c.post(f"/api/v1/task-flows/{fid}/auto-execute").status_code == 404
        _as(api, api["ua"])

    def test_task_deliverable_download(self, api, tmp_path):
        """节点交付物下载端点：按 meta.deliverable_path 回传文件，并做跨用户隔离。"""
        from backend.database.models import TaskItem

        c = api["client"]
        db = api["db"]
        r = c.post("/api/v1/task-flows", json={"title": "交付物流"})
        fid = r.json()["flow"]["id"]
        r = c.post(f"/api/v1/task-flows/{fid}/tasks",
                   json={"title": "检索", "module": "literature_search"})
        tid = r.json()["flow"]["tasks"][0]["id"]

        # 尚未执行 -> 无交付物
        assert c.get(f"/api/v1/tasks/{tid}/deliverable").status_code == 404

        f = tmp_path / "文献检索_20261116_010000.md"
        f.write_text("## 文献检索结果\n\n正文", encoding="utf-8")
        task = db.query(TaskItem).filter(TaskItem.id == tid).first()
        task.meta = {**(task.meta or {}), "deliverable_path": str(f),
                     "deliverable_file": f.name}
        db.commit()

        r = c.get(f"/api/v1/tasks/{tid}/deliverable")
        assert r.status_code == 200, r.text
        assert "文献检索结果" in r.content.decode("utf-8")

        # 跨用户不可下载
        _as(api, api["ub"])
        assert c.get(f"/api/v1/tasks/{tid}/deliverable").status_code == 404
        _as(api, api["ua"])


# ============================================================
# 六、模型一致性（表结构可用）
# ============================================================
class TestModels:
    def test_task_flow_and_item_columns(self, db):
        uid = _mk_user(db, "model_user").id
        flow = TaskFlow(user_id=uid, title="t", status="active")
        db.add(flow)
        db.flush()
        item = TaskItem(flow_id=flow.id, user_id=uid, title="节点",
                        depends_on=[1, 2], priority="high", status="pending")
        db.add(item)
        db.commit()
        assert item.id is not None
        assert db.query(TaskItem).filter(TaskItem.flow_id == flow.id).count() == 1
        # 级联删除：删流后节点一并消失
        db.delete(flow)
        db.commit()
        assert db.query(TaskItem).count() == 0
