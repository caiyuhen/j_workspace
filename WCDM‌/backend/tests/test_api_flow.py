"""API 全链路（Mock 离线）：登录 → 对话(SSE) → 计划 → 任务 → 完成 → 评估 → 图表。"""
from __future__ import annotations

import json

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def _sse_events(text: str) -> list[dict]:
    """把 SSE 响应体解析成事件列表（每帧 data 行是一个 JSON 事件）。"""
    events: list[dict] = []
    for block in text.split("\n\n"):
        for line in block.splitlines():
            if line.startswith("data:"):
                events.append(json.loads(line[5:].strip()))
    return events


def _login(
    phone: str = "13800001111",
    diseases: list[str] | None = None,
    ooh_patient_id: int | None = None,
    name: str = "测试患者",
) -> dict:
    payload: dict = {"phone": phone, "name": "测试患者"}
    payload["name"] = name
    if diseases is not None:
        payload["diseases"] = diseases
    if ooh_patient_id is not None:
        payload["oohPatientId"] = ooh_patient_id
    resp = client.post("/api/auth/login", json=payload)
    assert resp.status_code == 200
    return resp.json()["data"]


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _confirm(plan_id: int, decision: str = "CONFIRMED", **extra) -> dict:
    """调用内部确认接口（本地未配置密钥 → 放行）。"""
    payload = {"decision": decision, "reviewer": "医护A", **extra}
    resp = client.post(f"/api/plans/{plan_id}/confirm", json=payload)
    assert resp.status_code == 200
    return resp.json()["data"]


def test_health():
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_login_returns_token_and_patient():
    data = _login("13800002222")
    assert data["token"]
    assert data["patientId"]
    assert data["oohPatientId"]


def test_login_is_idempotent():
    first = _login("13800003333")
    second = _login("13800003333")
    assert first["patientId"] == second["patientId"]


def test_login_updates_existing_patient_ooh_id_when_explicit_value_is_provided():
    first = _login("13800008888")
    second = _login("13800008888", ooh_patient_id=80005489)

    assert second["patientId"] == first["patientId"]
    assert second["oohPatientId"] == 80005489


def test_login_prefers_explicit_ooh_patient_id_and_rebinds_phone():
    _login("13800009999")
    target = _login(
        "13880005489", ooh_patient_id=80005489, name="测试患者80005489"
    )

    switched = _login("13800009999", ooh_patient_id=80005489)
    again = _login("13800009999")

    assert switched["patientId"] == target["patientId"]
    assert switched["oohPatientId"] == 80005489
    assert again["patientId"] == target["patientId"]


def test_login_rebinds_new_phone_to_existing_ooh_patient():
    existing = _login("13800009998", ooh_patient_id=80005488)

    rebound = _login(
        "13880005488",
        ooh_patient_id=80005488,
        name="测试患者80005488",
        diseases=["diabetes", "hypertension"],
    )

    assert rebound["patientId"] == existing["patientId"]
    assert rebound["oohPatientId"] == 80005488
    assert rebound["name"] == "测试患者80005488"
    assert rebound["diseases"] == ["diabetes", "hypertension"]


def test_diseases_catalog():
    resp = client.get("/api/auth/diseases")
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["baseDimensions"] == ["用药依从", "运动", "饮食", "心理作息"]
    assert [d["code"] for d in data["diseases"]] == ["diabetes", "hypertension", "tumor"]
    tumor = next(d for d in data["diseases"] if d["code"] == "tumor")
    assert "关键指标监测" in tumor["dimensions"]


def test_login_persists_diseases_and_drives_dimensions():
    phone = "13800006666"
    resp = client.post(
        "/api/auth/login",
        json={"phone": phone, "name": "肿瘤患者", "diseases": ["肿瘤", "糖尿病"]},
    )
    data = resp.json()["data"]
    assert data["diseases"] == ["tumor", "diabetes"]

    headers = _headers(data["token"])
    plan = client.post("/api/plans/generate", headers=headers).json()["data"]
    # 计划须经人工确认后方可生成任务与评估
    _confirm(plan["id"])
    client.post("/api/tasks/generate", headers=headers)
    result = client.post("/api/assess/evaluate", headers=headers).json()["data"]

    names = [d["dimension"] for d in result["dimensions"]]
    assert names == [
        "用药依从",
        "运动",
        "饮食",
        "心理作息",
        "治疗依从",
        "症状管理",
        "复查随访与检验",
        "营养与体重",
        "关键指标监测",
        "血糖",
        "体重BMI",
    ]
    assert abs(sum(d["weight"] for d in result["dimensions"]) - 1.0) < 0.001

    # 复登更新疾病标签：仅基础集
    again = client.post(
        "/api/auth/login", json={"phone": phone, "diseases": []}
    ).json()["data"]
    assert again["diseases"] == []
    assert again["patientId"] == data["patientId"]


def test_requires_auth():
    resp = client.get("/api/plans/latest")
    assert resp.status_code == 401


def test_plans_latest_returns_404_when_missing():
    data = _login("13800004444")
    resp = client.get("/api/plans/latest", headers=_headers(data["token"]))
    assert resp.status_code == 404


def test_plans_generate_streams_each_stage_when_missing():
    data = _login("13800004449")
    headers = _headers(data["token"])

    resp = client.post("/api/plans/generate/stream", headers=headers)
    assert resp.status_code == 200
    events = _sse_events(resp.text)

    assert events[0]["event"] == "start"
    assert events[-1]["event"] == "done"
    stage_events = [e["data"] for e in events if e["event"] == "stage"]
    assert [e["stage"] for e in stage_events[:3]] == ["patient_data", "patient_summary", "rag"]
    assert any(e["stage"] == "plan_generation" and e["status"] == "running" for e in stage_events)
    assert any("重连重试" in "；".join(e["issues"]) for e in stage_events if e["stage"] == "plan_generation")
    assert any(e["stage"] == "plan_generation" and e["status"] == "passed" for e in stage_events)
    assert stage_events[-1]["stage"] == "ooh_sync"

    plan = events[-1]["data"]
    assert plan["id"]
    assert plan["status"] == "DRAFT"
    latest = client.get("/api/plans/latest", headers=headers).json()["data"]
    assert latest["id"] == plan["id"]


def test_plans_generate_creates_plan_with_stage_log():
    data = _login("13800004445")
    resp = client.post("/api/plans/generate", headers=_headers(data["token"]))
    assert resp.status_code == 200
    plan = resp.json()["data"]
    assert plan["id"]
    assert plan["status"] == "DRAFT"
    assert len(plan["goals"]) == 12
    assert len(plan["baselineMetrics"]) == 4
    assert [entry["stage"] for entry in plan["stageLog"]] == [
        "patient_data",
        "patient_summary",
        "rag",
        "plan_generation",
        "ooh_sync",
    ]


def test_plans_generate_returns_existing_plan_when_latest_is_still_valid():
    data = _login("13800004446")
    headers = _headers(data["token"])

    first = client.post("/api/plans/generate", headers=headers)
    assert first.status_code == 200
    first_plan = first.json()["data"]

    second = client.post("/api/plans/generate", headers=headers)
    assert second.status_code == 200
    second_plan = second.json()["data"]

    assert second_plan["id"] == first_plan["id"]
    assert second_plan["createTime"] == first_plan["createTime"]


def test_plans_regenerate_streams_each_stage_then_returns_new_draft():
    data = _login("13800004447")
    headers = _headers(data["token"])

    first = client.post("/api/plans/generate", headers=headers).json()["data"]

    resp = client.post("/api/plans/regenerate", headers=headers)
    assert resp.status_code == 200
    events = _sse_events(resp.text)

    # 事件序列：start 开头、done 结尾，中间按五环节顺序逐个推送进度
    assert events[0]["event"] == "start"
    assert events[-1]["event"] == "done"
    stage_events = [e["data"] for e in events if e["event"] == "stage"]
    assert [e["stage"] for e in stage_events[:3]] == ["patient_data", "patient_summary", "rag"]
    assert any(e["stage"] == "plan_generation" and e["status"] == "running" for e in stage_events)
    assert any("重连重试" in "；".join(e["issues"]) for e in stage_events if e["stage"] == "plan_generation")
    assert any(e["stage"] == "plan_generation" and e["status"] == "passed" for e in stage_events)
    assert stage_events[-1]["stage"] == "ooh_sync"
    assert stage_events[-1]["status"] == "passed"

    # 重新生成必须产出新计划，且为待确认草稿
    second = events[-1]["data"]
    assert second["id"] != first["id"]
    assert second["status"] == "DRAFT"
    assert second["confirmation"] == "PENDING"

    # 最新计划指向新版本，旧版被归档
    latest = client.get("/api/plans/latest", headers=headers).json()["data"]
    assert latest["id"] == second["id"]
    old = client.get(f"/api/plans/{first['id']}", headers=headers).json()["data"]
    assert old["status"] == "ARCHIVED"

    # 归档旧版不应再出现在待医护确认队列中
    pending = client.get("/api/plans/pending").json()["data"]
    assert all(item["id"] != first["id"] for item in pending)


def test_plans_regenerate_creates_plan_when_none_exists():
    data = _login("13800004448")
    headers = _headers(data["token"])

    events = _sse_events(client.post("/api/plans/regenerate", headers=headers).text)
    assert events[0]["event"] == "start"
    assert events[-1]["event"] == "done"
    plan = events[-1]["data"]
    assert plan["id"]
    assert plan["status"] == "DRAFT"


def test_plans_generate_guard_blocks_concurrent_run_for_same_patient():
    """同一患者同一时刻只允许一个生成任务，避免并发写入多份计划。"""
    from app.api import plans as plans_api

    try:
        assert plans_api._acquire_inflight(987654) is True
        assert plans_api._acquire_inflight(987654) is False
    finally:
        plans_api._release_inflight(987654)

    # 释放后应可再次占用
    assert plans_api._acquire_inflight(987654) is True
    plans_api._release_inflight(987654)


def test_tasks_generate_and_complete_then_assess():
    data = _login("13800005555", diseases=["diabetes", "hypertension"])
    headers = _headers(data["token"])

    # 先确保有计划，并经人工确认后任务/评估才可用
    plan = client.post("/api/plans/generate", headers=headers).json()["data"]
    _confirm(plan["id"])

    tasks_resp = client.post("/api/tasks/generate", headers=headers)
    tasks = tasks_resp.json()["data"]["tasks"]
    assert len(tasks) == 6

    # 完成前两个任务
    for task in tasks[:2]:
        done = client.post(
            f"/api/tasks/{task['id']}/complete", json={"value": 6.1}, headers=headers
        )
        assert done.status_code == 200
        assert done.json()["data"]["taskId"] == task["id"]

    listed = client.get("/api/tasks", headers=headers).json()["data"]
    assert sum(1 for t in listed["tasks"] if t["status"] == "DONE") == 2

    # 七维评估
    assess = client.post("/api/assess/evaluate?period=weekly", headers=headers)
    assert assess.status_code == 200
    result = assess.json()["data"]
    assert len(result["dimensions"]) == 7
    assert result["level"] in {"优", "良", "中", "差"}

    # 评估图表
    chart = client.get(f"/api/assess/{result['id']}/chart", headers=headers)
    assert chart.status_code == 200
    assert set(chart.json()["data"]["charts"].keys()) == {"radar", "completion", "trend"}

    # 历史评估
    history = client.get("/api/assess/history", headers=headers)
    assert len(history.json()["data"]) >= 1


def test_agent_chat_sse_stream():
    data = _login("13800006666")
    headers = _headers(data["token"])

    with client.stream(
        "POST", "/api/agent/chat", json={"message": "我的健康管理计划是什么"}, headers=headers
    ) as resp:
        assert resp.status_code == 200
        body = "".join(resp.iter_text())

    assert "event: start" in body
    assert "event: done" in body
    assert "conversationId" in body


def test_prompts_endpoints():
    data = _login("13800007777")
    headers = _headers(data["token"])

    listing = client.get("/api/prompts", headers=headers)
    assert listing.status_code == 200
    scenes = {p["scene"] for p in listing.json()["data"]}
    assert "agent_system" in scenes

    one = client.get("/api/prompts/agent_system", headers=headers).json()["data"]
    assert "全病程健康管理助手" in one["content"]
