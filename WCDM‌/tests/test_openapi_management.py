"""第三方开放接口 /api/openapi/v1/management* 的测试。

覆盖：
- 请求体/字段/参数组合校验与统一错误码（含 logusr 必填、英文状态枚举）；
- 患者不存在、计划不存在；
- 四种合法参数组合（new 生成、ACTIVE 计划+任务、仅计划、仅任务）；
- roadMap 输出对《管理路径_第三方AiAgent输出契约.md》的合规性；
- new 场景下生成入口的异常归一化（运行中/未配置/流水线异常）；
- 草稿读取接口（status=DRAFT）与 planMeta.status 英文归一化；
- 管理计划修改接口（DRAFT 草稿更新 / PUBLISHED 正式发布）全部分支；
- 接口审计日志（调用人、请求参数、返回参数、时间）。
"""
from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from app.db.connection import get_db
from app.db.models import HealthPlan, PlanGoal, ScaleBinding, ScaleDefinition, Task
from app.main import app
from app.services import auto_refresh_service, plan_service
from app.web.routes import openapi as openapi_routes
from conftest import make_task

URL = "/api/openapi/v1/management"
DRAFT_URL = "/api/openapi/v1/management/draft"
PLAN_URL = "/api/openapi/v1/management/plan"
USR = "openapi-tester"


def _payload(**kw):
    """统一补 logusr 的请求体构造器。"""
    base = {"logusr": USR}
    base.update(kw)
    return base


def _plan_body(content=None, **over):
    """修改接口的合法 plan 对象（结构对齐接口文档 4.2）。"""
    if content is None:
        content = {"planMeta": {"status": "草稿"}, "summary": "更新后的内容"}
    plan = {
        "planId": None,
        "title": "更新后的管理计划",
        "status": "DRAFT",
        "confirmation": "",
        "version": "v2",
        "source": "AI_AGENT",
        "oohPlanId": None,
        "validFrom": "",
        "validTo": "",
        "generatedAt": "",
        "planContent": content,
    }
    plan.update(over)
    return plan


def _make_draft(db, patient, title="草稿计划", content=None):
    plan = HealthPlan(
        patient_id=patient.id,
        ooh_patient_id=patient.ooh_patient_id,
        title=title,
        status="DRAFT",
        confirmation="",
        version="1.0",
        source="AI_AGENT",
        plan_content=content or {"summary": title},
    )
    db.add(plan)
    db.flush()
    return plan
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d:[0-5]\d$")
ALLOWED_JOB_TYPES = {0, 11, 13, 18, 19, 20}
TASK_ALLOWED_FIELDS = {
    "itemType", "itemTypeName", "itemTitle", "itemContent", "jobType", "jobName",
    "needFeedback", "needData", "isMust", "isCheck", "itemSendTime",
}
SCALE_ALLOWED_FIELDS = {
    "itemType", "itemTypeName", "itemId", "itemContent", "allEditL",
    "showType", "itemSendTime",
}
TYPE_NAMES = {0: "评估量表", 2: "提醒", 7: "任务"}


@pytest.fixture()
def client(db):
    """路由复用事务隔离会话，保证夹具内未提交数据对接口可见。"""
    app.dependency_overrides[get_db] = lambda: db
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture()
def seeded(db, patient, plan):
    """构造覆盖常规任务/量化任务/事件提醒/量表任务/跳过任务的数据集。"""
    period = "2026-11-24..2026-11-25"

    nutrition = make_task(db, patient, plan, "营养", "高蛋白饮食", "少量多餐，优质蛋白")
    nutrition.target = {}
    nutrition.period_key = period

    weight = make_task(db, patient, plan, "监测", "监测体重", "每日测量并记录体重")
    weight.target = {"metric": "体重", "unit": "kg", "value": None}
    weight.period_key = period

    event = make_task(db, patient, plan, "随访", "门诊复诊提醒", "请按时到门诊复诊")
    event.target = {"_taskType": "EVENT"}
    event.period_key = period

    scale_task = make_task(db, patient, plan, "量表填写", "HADS 情绪评估", "填写医院焦虑抑郁量表")
    scale_task.target = {"_taskType": "SCALE", "_scaleCode": "TEST-OPENAPI-HADS"}
    scale_task.period_key = period

    skipped = make_task(db, patient, plan, "运动", "应被排除的跳过任务", "SKIPPED 不导出")
    skipped.status = "SKIPPED"
    skipped.period_key = period

    definition = ScaleDefinition(
        code="TEST-OPENAPI-HADS",
        name="开放接口测试量表",
        version="1.0",
        source="SEED",
        dimension="心理作息",
        schema={"questions": []},
    )
    db.add(definition)
    db.flush()

    binding = ScaleBinding(
        task_id=scale_task.id,
        patient_id=patient.id,
        plan_id=plan.id,
        scale_id=definition.id,
        scale_code=definition.code,
        scale_name=definition.name,
        period_key=period,
    )
    db.add(binding)
    db.flush()
    scale_task.target = {
        "_taskType": "SCALE",
        "_scaleCode": definition.code,
        "_scaleBindingId": binding.id,
    }
    db.flush()
    return {"patient_id": patient.ooh_patient_id, "scale_id": definition.id, "plan_id": plan.id}


def _assert_roadmap_contract(road_map):
    """对 roadMap 执行契约校验规则（契约文档第 5 节）。"""
    assert isinstance(road_map, list) and road_map
    for idx, stage in enumerate(road_map, start=1):
        # 规则 2/3：阶段字段齐全且 schemeStageNo 从 1 连续
        assert set(stage) == {"schemeStageNo", "stageSendTime", "stageSendTimeUnit", "list"}
        assert stage["schemeStageNo"] == idx
        assert isinstance(stage["stageSendTime"], int) and stage["stageSendTime"] > 0
        assert stage["stageSendTimeUnit"] in {1, 2, 3, 4}
        assert isinstance(stage["list"], list) and stage["list"]  # 规则 5
        for item in stage["list"]:
            assert TIME_RE.match(item["itemSendTime"])  # 规则 7
            item_type = item["itemType"]
            assert item["itemTypeName"] == TYPE_NAMES[item_type]  # 规则 6
            if item_type == 0:  # 规则 8
                assert set(item) == SCALE_ALLOWED_FIELDS
                assert item["itemId"] > 0
                assert item["allEditL"] in {0, 1}
                assert item["showType"] in {1, 2}
            else:  # 规则 10-12：提醒/任务
                assert set(item) == TASK_ALLOWED_FIELDS
                assert item["itemTitle"] in {"1", "2", "3", "4"}
                assert item["jobType"] in ALLOWED_JOB_TYPES
                assert item["needFeedback"] is (item["jobType"] > 0)
                if item["jobType"] > 0:
                    assert item["needData"] > 0
                else:
                    assert item["needData"] == 0
                assert isinstance(item["isMust"], bool)
                assert isinstance(item["isCheck"], bool)


# ---------------- 参数校验 ----------------
def test_malformed_json(client):
    resp = client.post(URL, content="{not-json", headers={"Content-Type": "application/json"})
    assert resp.status_code == 400
    body = resp.json()
    assert body["code"] == 40001 and body["data"] is None


def test_body_must_be_object(client):
    resp = client.post(URL, json=["not", "object"])
    assert resp.status_code == 400
    assert resp.json()["code"] == 40001


@pytest.mark.parametrize(
    "payload",
    [
        _payload(manage_plan="Y", manage_task="Y", status="ACTIVE"),        # 缺 patient_id
        _payload(patient_id=1, manage_task="Y", status="ACTIVE"),           # 缺 manage_plan
        _payload(patient_id=1, manage_plan="Y", status="ACTIVE"),           # 缺 manage_task
        _payload(patient_id=1, manage_plan="Y", manage_task="Y"),           # 缺 status
        _payload(patient_id=0, manage_plan="Y", manage_task="Y", status="ACTIVE"),
        _payload(patient_id="abc", manage_plan="Y", manage_task="Y", status="ACTIVE"),
        _payload(patient_id=1, manage_plan="X", manage_task="Y", status="ACTIVE"),
        _payload(patient_id=1, manage_plan="Y", manage_task="n", status="ACTIVE"),
        _payload(patient_id=1, manage_plan="Y", manage_task="Y", status="edit"),
        # 旧枚举 read / 草稿 已废弃，必须拒绝
        _payload(patient_id=1, manage_plan="Y", manage_task="Y", status="read"),
        _payload(patient_id=1, manage_plan="Y", manage_task="Y",
                 status="ACTIVE", extra=1),                                  # 未定义字段
    ],
)
def test_field_validation(client, payload):
    resp = client.post(URL, json=payload)
    assert resp.status_code == 400
    assert resp.json()["code"] == 40001


@pytest.mark.parametrize(
    "payload",
    [
        # 缺 logusr / 空串 / 非字符串
        {"patient_id": 1, "manage_plan": "Y", "manage_task": "Y", "status": "ACTIVE"},
        _payload(patient_id=1, manage_plan="Y", manage_task="Y",
                 status="ACTIVE", logusr=""),
        _payload(patient_id=1, manage_plan="Y", manage_task="Y",
                 status="ACTIVE", logusr=123),
    ],
)
def test_logusr_required(client, payload):
    resp = client.post(URL, json=payload)
    assert resp.status_code == 400
    assert resp.json()["code"] == 40001


def test_task_id_accepts_max_length(client):
    resp = client.post(URL, json=_payload(
        patient_id=999000999,
        manage_plan="Y", manage_task="N", status="ACTIVE",
        task_id="t" * 64))
    assert resp.status_code == 404
    assert resp.json()["code"] == 40401


def test_task_id_rejects_over_length(client):
    resp = client.post(URL, json=_payload(
        patient_id=999000999,
        manage_plan="Y", manage_task="N", status="ACTIVE",
        task_id="t" * 65))
    assert resp.status_code == 400
    body = resp.json()
    assert body["code"] == 40001
    assert "64" in body["message"]


def test_invalid_combinations(client):
    # new 场景必须 plan=Y 且 task=Y
    resp = client.post(URL, json=_payload(
        patient_id=1, manage_plan="Y", manage_task="N", status="new"))
    assert resp.status_code == 400 and resp.json()["code"] == 40001
    # ACTIVE 场景不能两个都不要
    resp = client.post(URL, json=_payload(
        patient_id=1, manage_plan="N", manage_task="N", status="ACTIVE"))
    assert resp.status_code == 400 and resp.json()["code"] == 40001


# ---------------- 数据不存在 ----------------
def test_patient_not_found(client):
    resp = client.post(URL, json=_payload(
        patient_id=999000999, manage_plan="Y", manage_task="Y", status="ACTIVE"))
    assert resp.status_code == 404
    assert resp.json()["code"] == 40401


def test_plan_not_found(client, patient):
    resp = client.post(URL, json=_payload(
        patient_id=patient.ooh_patient_id,
        manage_plan="Y", manage_task="Y", status="ACTIVE"))
    assert resp.status_code == 404
    assert resp.json()["code"] == 40402


# ---------------- 四种合法组合 ----------------
def test_read_plan_and_task(client, db, seeded):
    resp = client.post(URL, json=_payload(
        patient_id=seeded["patient_id"],
        manage_plan="Y", manage_task="Y", status="ACTIVE",
        task_id="task-active-ignored"))
    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 0 and body["message"] == "success"
    data = body["data"]
    assert data["patientId"] == seeded["patient_id"]
    assert data["plan"]["planId"] == seeded["plan_id"]
    assert data["plan"]["taskId"] is None
    assert data["plan"]["planContent"] == {}  # 夹具未给 plan_content
    db.expire_all()
    assert db.get(HealthPlan, seeded["plan_id"]).task_id is None

    road_map = data["roadMap"]
    _assert_roadmap_contract(road_map)
    # 两条执行日 → 两个阶段，偏移从 1 开始
    assert [s["schemeStageNo"] for s in road_map] == [1, 2]
    assert [s["stageSendTime"] for s in road_map] == [1, 2]
    # 每阶段 4 项（SKIPPED 已排除）：营养任务/体重任务/复诊提醒/量表
    assert all(len(s["list"]) == 4 for s in road_map)

    first_stage = road_map[0]["list"]
    scale_item = next(i for i in first_stage if i["itemType"] == 0)
    assert scale_item["itemId"] == seeded["scale_id"]
    assert scale_item["itemContent"] == "开放接口测试量表"

    weight_item = next(i for i in first_stage if i["itemType"] == 7 and i["jobType"] == 20)
    assert weight_item["needFeedback"] is True and weight_item["needData"] == 1
    assert weight_item["jobName"] == "记录体重"

    plain_task = next(i for i in first_stage if i["itemType"] == 7 and i["jobType"] == 0)
    assert plain_task["needFeedback"] is False and plain_task["needData"] == 0

    reminder = next(i for i in first_stage if i["itemType"] == 2)
    assert reminder["itemTitle"] == "3" and reminder["isCheck"] is False


def test_read_plan_only(client, seeded):
    resp = client.post(URL, json=_payload(
        patient_id=seeded["patient_id"],
        manage_plan="Y", manage_task="N", status="ACTIVE"))
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert "plan" in data and "roadMap" not in data


def test_read_task_only(client, seeded):
    resp = client.post(URL, json=_payload(
        patient_id=seeded["patient_id"],
        manage_plan="N", manage_task="Y", status="ACTIVE"))
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert "roadMap" in data and "plan" not in data
    _assert_roadmap_contract(data["roadMap"])


def test_new_generates_then_returns(client, seeded, monkeypatch):
    calls = []

    def _fake_ensure(ooh_patient_id, progress=None, task_id=None):
        calls.append((ooh_patient_id, task_id))
        return {"status": "done", "result": {"plan_id": seeded["plan_id"]}}

    monkeypatch.setattr(auto_refresh_service, "ensure_refresh", _fake_ensure)

    resp = client.post(URL, json=_payload(
        patient_id=seeded["patient_id"],
        manage_plan="Y", manage_task="Y", status="new",
        task_id="task-10001"))
    assert resp.status_code == 200
    body = resp.json()
    assert body == {"code": 0, "message": "success"}
    assert calls == [(seeded["patient_id"], "task-10001")]


def test_new_validation_error_omits_data(client):
    resp = client.post(URL, json=_payload(
        patient_id=1, manage_plan="X", manage_task="Y", status="new"))
    assert resp.status_code == 400
    assert set(resp.json()) == {"code", "message"}


def test_new_already_running(client, seeded, monkeypatch):
    monkeypatch.setattr(
        auto_refresh_service, "ensure_refresh",
        lambda ooh_id, progress=None: {"status": "skipped", "reason": "already_running"})
    resp = client.post(URL, json=_payload(
        patient_id=seeded["patient_id"],
        manage_plan="Y", manage_task="Y", status="new"))
    assert resp.status_code == 409
    assert resp.json()["code"] == 40901


def test_new_ooh_not_configured(client, seeded, monkeypatch):
    monkeypatch.setattr(
        auto_refresh_service, "ensure_refresh",
        lambda ooh_id, progress=None: {"status": "skipped", "reason": "ooh_not_configured"})
    resp = client.post(URL, json=_payload(
        patient_id=seeded["patient_id"],
        manage_plan="Y", manage_task="Y", status="new"))
    assert resp.status_code == 503
    assert resp.json()["code"] == 50301


def test_new_pipeline_exception(client, seeded, monkeypatch):
    def _boom(ooh_id, progress=None):
        raise RuntimeError("LLM 网关超时")

    monkeypatch.setattr(auto_refresh_service, "ensure_refresh", _boom)
    resp = client.post(URL, json=_payload(
        patient_id=seeded["patient_id"],
        manage_plan="Y", manage_task="Y", status="new"))
    assert resp.status_code == 500
    assert resp.json()["code"] == 50001


def test_new_already_running_returns_40901(client, db, seeded, monkeypatch):
    calls = []

    def _skipped(ooh_id, progress=None, task_id=None):
        calls.append((ooh_id, task_id))
        return {"status": "skipped", "reason": "already_running"}

    monkeypatch.setattr(auto_refresh_service, "ensure_refresh", _skipped)
    resp = client.post(URL, json=_payload(
        patient_id=seeded["patient_id"],
        manage_plan="Y", manage_task="Y", status="new",
        task_id="task-busy-10001"))
    assert resp.status_code == 409
    body = resp.json()
    assert body["code"] == 40901
    assert set(body) == {"code", "message"}
    assert calls == [(seeded["patient_id"], "task-busy-10001")]
    db.expire_all()
    assert db.get(HealthPlan, seeded["plan_id"]).task_id is None


# ---------------- 草稿计划读取接口 ----------------
def test_read_draft_plan_success(client, db, patient):
    draft = _make_draft(db, patient, title="待确认草稿", content={"summary": "草稿内容"})
    resp = client.post(DRAFT_URL, json=_payload(
        patient_id=patient.ooh_patient_id,
        manage_plan="Y", manage_task="N", status="DRAFT"))
    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 0
    data = body["data"]
    assert set(data) == {"patientId", "plan"}  # 不返回 roadMap
    plan_payload = data["plan"]
    assert plan_payload["planId"] == draft.id
    assert plan_payload["status"] == "DRAFT"
    assert plan_payload["title"] == "待确认草稿"
    assert plan_payload["planContent"] == {"summary": "草稿内容"}


def test_read_draft_returns_latest_draft(client, db, patient):
    older = _make_draft(db, patient, title="旧草稿")
    newer = _make_draft(db, patient, title="新草稿")
    resp = client.post(DRAFT_URL, json=_payload(
        patient_id=patient.ooh_patient_id,
        manage_plan="Y", manage_task="N", status="DRAFT"))
    plan_payload = resp.json()["data"]["plan"]
    assert plan_payload["planId"] == newer.id
    assert plan_payload["planId"] != older.id


def test_read_draft_ignores_non_draft(client, patient, plan):
    # plan 夹具创建的是 ACTIVE 计划，草稿接口不得返回它
    assert plan.status == "ACTIVE"
    resp = client.post(DRAFT_URL, json=_payload(
        patient_id=patient.ooh_patient_id,
        manage_plan="Y", manage_task="N", status="DRAFT"))
    assert resp.status_code == 404
    body = resp.json()
    assert body["code"] == 40402
    assert "草稿" in body["message"]


def test_read_draft_patient_not_found(client):
    resp = client.post(DRAFT_URL, json=_payload(
        patient_id=999000999,
        manage_plan="Y", manage_task="N", status="DRAFT"))
    assert resp.status_code == 404
    assert resp.json()["code"] == 40401


@pytest.mark.parametrize(
    "payload",
    [
        _payload(patient_id=1, manage_plan="Y", manage_task="N", status="ACTIVE"),
        _payload(patient_id=1, manage_plan="Y", manage_task="Y", status="DRAFT"),
        _payload(patient_id=1, manage_plan="N", manage_task="N", status="DRAFT"),
        _payload(patient_id=1, manage_plan="Y", status="DRAFT"),
        # 旧中文枚举必须拒绝
        _payload(patient_id=1, manage_plan="Y", manage_task="N", status="草稿"),
        _payload(patient_id=1, manage_plan="Y", manage_task="N",
                 status="DRAFT", extra=1),
    ],
)
def test_read_draft_param_validation(client, payload):
    resp = client.post(DRAFT_URL, json=payload)
    assert resp.status_code == 400
    assert resp.json()["code"] == 40001


def test_save_plan_persists_task_id(db, patient):
    plan = plan_service.save_plan(
        db,
        patient.id,
        patient.ooh_patient_id,
        _plan_body()["planContent"],
        trace_id="trace-task-id",
        task_id="task-10001",
    )

    db.expire_all()
    row = db.get(HealthPlan, plan.id)
    assert row.task_id == "task-10001"


def test_draft_plan_returns_associated_task_id(client, db, patient):
    draft = _make_draft(db, patient)
    draft.task_id = "task-10001"

    resp = client.post(DRAFT_URL, json=_payload(
        patient_id=patient.ooh_patient_id,
        manage_plan="Y", manage_task="N", status="DRAFT"))

    assert resp.status_code == 200
    plan = resp.json()["data"]["plan"]
    assert plan["planId"] == draft.id
    assert plan["taskId"] == "task-10001"


# ---------------- planMeta.status 英文归一化 ----------------
def test_draft_plan_meta_normalized_to_draft(client, db, patient):
    _make_draft(db, patient, content={
        "planMeta": {"title": "草稿", "status": "草稿", "confirmation": "待医护确认"},
        "summary": "x",
    })
    resp = client.post(DRAFT_URL, json=_payload(
        patient_id=patient.ooh_patient_id,
        manage_plan="Y", manage_task="N", status="DRAFT"))
    meta = resp.json()["data"]["plan"]["planContent"]["planMeta"]
    assert meta["status"] == "DRAFT"
    # confirmation 同样以主表为准，避免历史中文/旧状态继续漂移
    assert meta["confirmation"] == ""


def test_active_plan_meta_normalized_to_active(client, db, patient, plan):
    # 历史脏数据：JSON 元信息与主表状态、确认状态、版本不一致
    plan.version = "36"
    plan.confirmation = "CONFIRMED"
    plan.plan_content = {"planMeta": {
        "status": "草稿", "confirmation": "PENDING", "version": "1",
    }, "summary": "正式计划"}
    db.flush()
    resp = client.post(URL, json=_payload(
        patient_id=patient.ooh_patient_id,
        manage_plan="Y", manage_task="N", status="ACTIVE"))
    payload = resp.json()["data"]["plan"]
    assert payload["status"] == "ACTIVE"
    meta = payload["planContent"]["planMeta"]
    assert meta["status"] == "ACTIVE"
    assert meta["confirmation"] == "CONFIRMED"
    assert meta["version"] == "36"


# ---------------- 管理计划修改接口：DRAFT 草稿更新 ----------------
def test_update_draft_keeps_status_and_updates_content(client, db, patient):
    draft = _make_draft(db, patient, content={
        "planMeta": {"status": "草稿"}, "old": True})
    resp = client.post(PLAN_URL, json=_payload(
        patient_id=patient.ooh_patient_id,
        status="DRAFT",
        plan=_plan_body(),
    ))
    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 0
    plan_payload = body["data"]["plan"]
    assert plan_payload["planId"] == draft.id
    assert plan_payload["status"] == "DRAFT"
    assert plan_payload["title"] == "更新后的管理计划"
    assert plan_payload["version"] == "v2"
    assert plan_payload["planContent"] == {
        "planMeta": {"status": "DRAFT"}, "summary": "更新后的内容"}

    # 库表行状态保持不变（DRAFT、confirmation 不动）
    row = db.get(HealthPlan, draft.id)
    assert row.status == "DRAFT"
    assert row.confirmation == ""
    assert row.title == "更新后的管理计划"


def test_update_plan_backfills_goal_code_in_response_and_goal_table(client, db, patient):
    draft = _make_draft(db, patient)
    content = {
        "planMeta": {"status": "DRAFT"},
        "goalSettingSMART": {
            "shortTerm": {
                "phase": "SHORT_TERM",
                "period": "7天",
                "goals": [{
                    "type": "BEHAVIORAL",
                    "category": "监测",
                    "description": "缺少编码的第三方目标",
                    "targets": [],
                }],
            },
        },
    }

    resp = client.post(PLAN_URL, json=_payload(
        patient_id=patient.ooh_patient_id,
        status="DRAFT",
        plan=_plan_body(content=content),
    ))

    assert resp.status_code == 200
    response_goals = resp.json()["data"]["plan"]["planContent"][
        "goalSettingSMART"
    ]["shortTerm"]["goals"]
    row = db.query(PlanGoal).filter(PlanGoal.plan_id == draft.id).one()
    assert response_goals[0]["goalCode"] == row.goal_code == "G1"


def test_update_draft_without_draft_returns_40402(client, patient, plan):
    # 患者只有 ACTIVE 计划，没有草稿
    resp = client.post(PLAN_URL, json=_payload(
        patient_id=patient.ooh_patient_id, status="DRAFT", plan=_plan_body()))
    assert resp.status_code == 404
    assert resp.json()["code"] == 40402


# ---------------- 管理计划修改接口：PUBLISHED 正式发布 ----------------
def test_update_published_sets_active(client, db, patient):
    draft = _make_draft(db, patient, content={"planMeta": {"status": "草稿"}})
    resp = client.post(PLAN_URL, json=_payload(
        patient_id=patient.ooh_patient_id,
        status="PUBLISHED",
        plan=_plan_body(status="PUBLISHED"),
    ))
    assert resp.status_code == 200
    plan_payload = resp.json()["data"]["plan"]
    assert plan_payload["status"] == "ACTIVE"
    assert plan_payload["confirmation"] == "CONFIRMED"
    assert plan_payload["planContent"]["planMeta"]["status"] == "ACTIVE"

    row = db.get(HealthPlan, draft.id)
    assert row.status == "ACTIVE"
    assert row.confirmation == "CONFIRMED"


def test_published_update_persists_meta_and_archives_previous_plan_json(client, db, patient):
    previous = HealthPlan(
        patient_id=patient.id,
        ooh_patient_id=patient.ooh_patient_id,
        title="旧正式计划",
        status="ACTIVE",
        confirmation="CONFIRMED",
        version="v1",
        source="AI_AGENT",
        plan_content={"planMeta": {
            "status": "ACTIVE", "confirmation": "CONFIRMED", "version": "v1",
        }},
    )
    db.add(previous)
    db.flush()
    draft = _make_draft(db, patient, content={
        "planMeta": {"status": "草稿", "confirmation": "PENDING", "version": "v1"},
    })

    resp = client.post(PLAN_URL, json=_payload(
        patient_id=patient.ooh_patient_id,
        status="PUBLISHED",
        plan=_plan_body(content={"planMeta": {
            "status": "草稿", "confirmation": "PENDING", "version": "v1",
        }}),
    ))
    assert resp.status_code == 200

    db.expire_all()
    current = db.get(HealthPlan, draft.id)
    assert current.status == "ACTIVE"
    assert current.confirmation == "CONFIRMED"
    assert current.plan_content["planMeta"] == {
        "status": "ACTIVE", "confirmation": "CONFIRMED", "version": "v2",
    }
    archived = db.get(HealthPlan, previous.id)
    assert archived.status == "ARCHIVED"
    assert archived.plan_content["planMeta"]["status"] == "ARCHIVED"


def test_update_published_without_any_plan_returns_40402(client, patient):
    resp = client.post(PLAN_URL, json=_payload(
        patient_id=patient.ooh_patient_id, status="PUBLISHED", plan=_plan_body()))
    assert resp.status_code == 404
    assert resp.json()["code"] == 40402


def test_update_plan_patient_not_found(client):
    resp = client.post(PLAN_URL, json=_payload(
        patient_id=999000999, status="DRAFT", plan=_plan_body()))
    assert resp.status_code == 404
    assert resp.json()["code"] == 40401


# ---------------- 修改接口参数/内容校验 ----------------
def test_update_plan_new_status_only_returns_code_and_message(client, patient):
    resp = client.post(PLAN_URL, json=_payload(
        patient_id=patient.ooh_patient_id,
        status="new",
        plan=_plan_body(),
    ))
    assert resp.status_code == 400
    assert set(resp.json()) == {"code", "message"}


def test_update_plan_bad_datetime_returns_40003(client, db, patient):
    _make_draft(db, patient)
    resp = client.post(PLAN_URL, json=_payload(
        patient_id=patient.ooh_patient_id,
        status="DRAFT",
        plan=_plan_body(validFrom="not-a-date"),
    ))
    assert resp.status_code == 400
    body = resp.json()
    assert body["code"] == 40003
    assert "validFrom" in body["message"]


def test_update_plan_meta_not_object_returns_40003(client, db, patient):
    _make_draft(db, patient)
    resp = client.post(PLAN_URL, json=_payload(
        patient_id=patient.ooh_patient_id,
        status="DRAFT",
        plan=_plan_body(content={"planMeta": "oops", "summary": "x"}),
    ))
    assert resp.status_code == 400
    assert resp.json()["code"] == 40003


@pytest.mark.parametrize(
    "baseline",
    ["bad", ["bad"], {"glucose": "bad"}, 42],
)
def test_update_plan_invalid_baseline_structure_returns_40003(
    client, db, patient, baseline
):
    _make_draft(db, patient)
    resp = client.post(PLAN_URL, json=_payload(
        patient_id=patient.ooh_patient_id,
        status="DRAFT",
        plan=_plan_body(content={
            "planMeta": {"status": "DRAFT"},
            "basicHealthAssessment": {"baselineMetrics": baseline},
        }),
    ))
    assert resp.status_code == 400
    assert resp.json()["code"] == 40003


def test_update_plan_rejects_unknown_confirmation(client, db, patient):
    _make_draft(db, patient)
    resp = client.post(PLAN_URL, json=_payload(
        patient_id=patient.ooh_patient_id,
        status="DRAFT",
        plan=_plan_body(confirmation="NOT_A_STATUS"),
    ))
    assert resp.status_code == 400
    assert resp.json()["code"] == 40001


@pytest.mark.parametrize(
    "payload",
    [
        # 缺 logusr
        {"patient_id": 1, "status": "DRAFT", "plan": _plan_body()},
        # 非法 status 枚举
        _payload(patient_id=1, status="read", plan=_plan_body()),
        _payload(patient_id=1, status="ACTIVE", plan=_plan_body()),
        # 缺 plan / plan 非对象 / 空 planContent / 未定义字段
        _payload(patient_id=1, status="DRAFT"),
        _payload(patient_id=1, status="DRAFT", plan="oops"),
        _payload(patient_id=1, status="DRAFT", plan=_plan_body(content={})),
        _payload(patient_id=1, status="DRAFT", plan=_plan_body(), extra=1),
    ],
)
def test_update_plan_param_validation(client, payload):
    resp = client.post(PLAN_URL, json=payload)
    assert resp.status_code == 400
    assert resp.json()["code"] == 40001


def test_update_plan_valid_datetime_written(client, db, patient):
    draft = _make_draft(db, patient)
    resp = client.post(PLAN_URL, json=_payload(
        patient_id=patient.ooh_patient_id,
        status="DRAFT",
        plan=_plan_body(validFrom="2026-12-14T09:00:00+08:00",
                        validTo="2027-12-14T09:00:00+08:00"),
    ))
    assert resp.status_code == 200
    payload = resp.json()["data"]["plan"]
    assert payload["validFrom"].startswith("2026-12-14T09:00:00")
    assert payload["validTo"].startswith("2027-12-14T09:00:00")
    row = db.get(HealthPlan, draft.id)
    assert row.valid_from is not None and row.valid_to is not None


def test_update_plan_accepts_task_id_echo_without_rebinding(client, db, patient):
    draft = _make_draft(db, patient)

    resp = client.post(PLAN_URL, json=_payload(
        patient_id=patient.ooh_patient_id,
        status="DRAFT",
        plan=_plan_body(taskId="task-from-ooh"),
    ))

    assert resp.status_code == 200
    payload = resp.json()["data"]["plan"]
    assert payload["taskId"] is None
    db.expire_all()
    assert db.get(HealthPlan, draft.id).task_id is None


# ---------------- 审计日志 ----------------
def test_audit_log_records_success_call(client, seeded, monkeypatch):
    records = []
    monkeypatch.setattr(
        openapi_routes.audit_service, "write_audit",
        lambda **kw: records.append(kw))

    resp = client.post(URL, json=_payload(
        patient_id=seeded["patient_id"],
        manage_plan="Y", manage_task="N", status="ACTIVE"))
    assert resp.status_code == 200
    assert len(records) == 1
    rec = records[0]
    assert rec["logusr"] == USR
    assert rec["path"] == URL
    assert rec["method"] == "POST"
    assert rec["http_status"] == 200
    assert rec["code"] == 0
    assert rec["duration_ms"] >= 0
    assert rec["request"]["patient_id"] == seeded["patient_id"]
    assert rec["request"]["logusr"] == USR
    assert rec["response"]["code"] == 0
    assert "plan" in rec["response"]["data"]


def test_audit_log_records_error_call(client, monkeypatch):
    records = []
    monkeypatch.setattr(
        openapi_routes.audit_service, "write_audit",
        lambda **kw: records.append(kw))

    resp = client.post(URL, json=_payload(
        patient_id=999000999, manage_plan="Y", manage_task="Y", status="ACTIVE"))
    assert resp.status_code == 404
    rec = records[0]
    assert rec["http_status"] == 404 and rec["code"] == 40401
    assert rec["response"]["data"] is None


def test_audit_log_records_update_call(client, db, patient, monkeypatch):
    _make_draft(db, patient)
    records = []
    monkeypatch.setattr(
        openapi_routes.audit_service, "write_audit",
        lambda **kw: records.append(kw))

    resp = client.post(PLAN_URL, json=_payload(
        patient_id=patient.ooh_patient_id, status="DRAFT", plan=_plan_body()))
    assert resp.status_code == 200
    rec = records[0]
    assert rec["path"] == PLAN_URL and rec["logusr"] == USR
    assert rec["request"]["status"] == "DRAFT"
    assert rec["request"]["plan"]["planContent"]
    assert rec["response"]["data"]["plan"]["status"] == "DRAFT"
