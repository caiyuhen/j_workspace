# Health Plan Loop Pipeline Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把“发起健康管理计划”升级为显式接口与分阶段 LOOP 校验流水线，并把执行状态展示到 Web/小程序计划页。

**Architecture:** 保留现有 `PlanService.generate()` 作为计划入库与 OOH 同步核心，前置增加患者数据提取/画像整理/RAG 准备三段 LOOP，并把每段尝试结果记录到 `stage_log`。新增 `POST /api/plans/generate` 作为显式发起入口，`GET /api/plans/latest` 改为纯查询；前端据 `stageLog` 渲染步骤状态。

**Tech Stack:** FastAPI, SQLAlchemy, PostgreSQL JSONB, pytest, React + TanStack Query + Ant Design, 微信小程序

---

### Task 1: 后端测试先行锁定新行为

**Files:**
- Modify: `backend/tests/test_plan_service.py`
- Modify: `backend/tests/test_api_flow.py`

- [ ] **Step 1: 写发起计划与分阶段日志的失败测试**

```python
def test_generate_collects_stage_log_from_data_pipeline(db):
    ...
    assert [s["stage"] for s in plan.stage_log] == [
        "patient_data",
        "patient_summary",
        "rag",
        "plan_generation",
        "ooh_sync",
    ]
```

- [ ] **Step 2: 运行定向测试确认失败**

Run: `pytest tests/test_plan_service.py -q`
Expected: FAIL，提示 `HealthPlan`/`PlanService` 尚无 `stage_log` 或新生成行为未实现

- [ ] **Step 3: 写显式发起接口与 latest 只读的失败测试**

```python
def test_plans_generate_creates_plan():
    resp = client.post("/api/plans/generate", headers=headers)
    assert resp.status_code == 200

def test_plans_latest_returns_404_when_missing():
    resp = client.get("/api/plans/latest", headers=headers)
    assert resp.status_code == 404
```

- [ ] **Step 4: 运行 API 定向测试确认失败**

Run: `pytest tests/test_api_flow.py -q`
Expected: FAIL，提示 `/api/plans/generate` 不存在、`/api/plans/latest` 仍会自动生成

- [ ] **Step 5: 继续实现，不提交**


### Task 2: 实现后端分阶段 LOOP、阶段日志与断点续跑

**Files:**
- Modify: `backend/app/models/plan.py`
- Create: `backend/alembic/versions/1f6b2c7d8e9f_plan_stage_log.py`
- Modify: `backend/app/services/plan_service.py`
- Modify: `backend/app/api/plans.py`

- [ ] **Step 1: 为健康计划模型增加 `stage_log` 字段**

```python
stage_log: Mapped[list | None] = mapped_column(JSONType, nullable=True)
```

- [ ] **Step 2: 增加 Alembic 迁移**

Run: `alembic revision -m "plan stage log"`
Expected: 生成增加 `health_plan.stage_log` JSONB 列的迁移文件

- [ ] **Step 3: 在 `PlanService` 中拆出五段流水线**

```python
context, stage_log = self._build_plan_context(patient, patient_context, feedback)
validated, validation_log, stage_log = self._generate_plan_with_loop(...)
plan = HealthPlan(..., stage_log=stage_log, validation_log=validation_log)
```

- [ ] **Step 4: 为各阶段增加 validator 与 attempt 日志**

```python
{"stage": "patient_data", "attempt": 1, "status": "passed", "issues": []}
```

- [ ] **Step 5: 让 OOH 同步写入 `ooh_sync` 阶段，而不是吞掉结果**

```python
stage_log.append({"stage": "ooh_sync", "status": "failed", "issues": [str(exc)]})
```

- [ ] **Step 6: 新增显式发起接口并让 latest 仅查询**

```python
@router.post("/generate")
def generate_plan(...):
    ...

@router.get("/latest")
def latest_plan(...):
    if plan is None:
        raise HTTPException(status_code=404, detail="计划不存在")
```

- [ ] **Step 7: 跑后端定向测试**

Run: `pytest tests/test_plan_service.py tests/test_api_flow.py -q`
Expected: PASS


### Task 3: 前端计划页接一键生成与步骤展示

**Files:**
- Modify: `web/src/api/endpoints.ts`
- Modify: `web/src/api/types.ts`
- Modify: `web/src/pages/PlanPage.tsx`
- Modify: `miniprogram/utils/api.js`
- Modify: `miniprogram/pages/plan/plan.js`
- Modify: `miniprogram/pages/plan/plan.wxml`

- [ ] **Step 1: 增加发起计划 API**

```ts
export const generatePlan = () => post<PlanDetail>('/api/plans/generate')
```

- [ ] **Step 2: 为计划类型增加 `stageLog`**

```ts
export interface StageEntry {
  stage: string
  attempt: number
  status: string
  issues: string[]
}
```

- [ ] **Step 3: Web 计划页改为“查询不到则展示发起卡片”**

```tsx
if (isMissingPlan) {
  return <GeneratePlanCard onGenerate={...} />
}
```

- [ ] **Step 4: Web 计划页展示步骤状态**

```tsx
{plan.stageLog.map((item) => ...)}
```

- [ ] **Step 5: 小程序计划页增加发起按钮和步骤渲染**

```js
api.generatePlan().then(...)
```

- [ ] **Step 6: 本地联调页面**

Run: `npm test` or project-specific checks if available
Expected: 计划页可显式发起、可查看步骤、已有计划时正常展示详情


### Task 4: 全量回归与服务验证

**Files:**
- Modify: `backend/tests/test_plan_service.py`
- Modify: `backend/tests/test_api_flow.py`

- [ ] **Step 1: 跑后端全量测试**

Run: `pytest -q`
Expected: PASS

- [ ] **Step 2: 重启后端**

Run: `.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000`
Expected: `/health` 返回 `{"status":"ok"}`

- [ ] **Step 3: 手工验证显式发起链路**

Run:

```powershell
Invoke-WebRequest -Uri "http://127.0.0.1:8000/health" -UseBasicParsing
```

Expected: 健康检查正常，计划页可发起生成且步骤状态可见
