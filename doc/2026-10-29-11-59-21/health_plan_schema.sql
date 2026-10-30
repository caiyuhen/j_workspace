-- ============================================================
-- 健康管理计划 (Health Management Plan) 关系型数据库 Schema
-- 目标库 : PostgreSQL 14+
-- 数据源 : health_management_plan.json
-- 规范   : 第三范式(3NF)，临床数据保留 code / 原始状态，便于审计与标准术语映射
-- ============================================================

-- ---------- 1. 枚举类型（受控词表） ----------
CREATE TYPE plan_status         AS ENUM ('DRAFT','CONFIRMED','ACTIVE','ARCHIVED');
CREATE TYPE confirmation_status AS ENUM ('PENDING','CONFIRMED','REJECTED');
CREATE TYPE risk_level          AS ENUM ('HIGH','MEDIUM','LOW');
CREATE TYPE goal_phase          AS ENUM ('SHORT_TERM','MID_SHORT_TERM','MID_LONG_TERM','LONG_TERM');
CREATE TYPE goal_type           AS ENUM ('BEHAVIORAL','MEASURABLE','SCREENING');
CREATE TYPE comparison_operator AS ENUM ('<','<=','>','>=','=');

-- ---------- 2. 主表：健康计划 ----------
-- 对应 JSON: planMeta + baselineMetrics.recentTrend(计划级趋势)
CREATE TABLE health_plan (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    title           VARCHAR(120) NOT NULL,                 -- planMeta.title
    status          plan_status NOT NULL DEFAULT 'DRAFT',  -- planMeta.status: 草稿→DRAFT
    confirmation    confirmation_status NOT NULL DEFAULT 'PENDING', -- planMeta.confirmation: 待医护确认→PENDING
    version         VARCHAR(20)  NOT NULL DEFAULT 'draft', -- planMeta.version
    note            TEXT,                                  -- planMeta.note
    baseline_trend  TEXT,                                  -- basicHealthAssessment.baselineMetrics.recentTrend
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ---------- 3. 基线指标 ----------
-- 对应 JSON: basicHealthAssessment.baselineMetrics.{fastingGlucose,hbA1c,bloodPressure,bmi}
-- 血压特例: 用 systolic/diastolic 列承载，单值列 value 置 NULL
CREATE TABLE baseline_metric (
    id              BIGSERIAL PRIMARY KEY,
    plan_id         UUID NOT NULL REFERENCES health_plan(id) ON DELETE CASCADE,
    code            VARCHAR(40) NOT NULL,   -- GLU_FASTING / HBAC1C / BP / BMI（便于 LOINC 等术语映射）
    name            VARCHAR(60) NOT NULL,   -- 空腹血糖 / 糖化血红蛋白 / 血压 / 体质指数
    value           NUMERIC(10,3),          -- 单值指标；血压为 NULL
    systolic        INTEGER,                -- 仅血压使用
    diastolic       INTEGER,                -- 仅血压使用
    unit            VARCHAR(20),            -- mmol/L / % / mmHg / kg/m²
    reference_range VARCHAR(40),            -- 3.9–6.1 / <6.5 ...
    status          VARCHAR(20),            -- 偏高 / 超重（保留原始中文状态）
    UNIQUE (plan_id, code)
);

-- ---------- 4. 诊断 ----------
-- 对应 JSON: basicHealthAssessment.diagnoses[]
CREATE TABLE diagnosis (
    id          BIGSERIAL PRIMARY KEY,
    plan_id     UUID NOT NULL REFERENCES health_plan(id) ON DELETE CASCADE,
    disease     VARCHAR(120) NOT NULL,      -- 2型糖尿病 / 原发性高血压
    detail      TEXT                        -- 病程6年，口服药治疗 / 1级，高危
);

-- ---------- 5. 生活方式盘点 ----------
-- 对应 JSON: basicHealthAssessment.lifestyleInventory[]
CREATE TABLE lifestyle_inventory (
    id          BIGSERIAL PRIMARY KEY,
    plan_id     UUID NOT NULL REFERENCES health_plan(id) ON DELETE CASCADE,
    category    VARCHAR(40) NOT NULL,       -- 饮食 / 运动 / 作息
    finding     TEXT,                       -- 主食偏多、少蔬菜；盐摄入偏高
    issue       TEXT                        -- 高盐、低膳食纤维、精制碳水占比高
);

-- ---------- 6. 风险识别（数组扁平化） ----------
-- 对应 JSON: basicHealthAssessment.riskIdentification[] → {level, risks[]}
-- 每个 risk 文本拆成一行，level 作为枚举
CREATE TABLE risk_item (
    id          BIGSERIAL PRIMARY KEY,
    plan_id     UUID NOT NULL REFERENCES health_plan(id) ON DELETE CASCADE,
    level       risk_level NOT NULL,        -- 高 / 中 / 低
    risk_text   TEXT NOT NULL
);

-- ---------- 7. SMART 目标 ----------
-- 对应 JSON: goalSettingSMART.{shortTerm,midShortTerm,midLongTerm,longTerm}.goals[]
CREATE TABLE goal (
    id          BIGSERIAL PRIMARY KEY,
    plan_id     UUID NOT NULL REFERENCES health_plan(id) ON DELETE CASCADE,
    goal_code   VARCHAR(20) NOT NULL,       -- ST-1 / MS-2 / ML-1 / LT-3
    phase       goal_phase NOT NULL,        -- 短期 / 中短期 / 中长期 / 长期
    type        goal_type NOT NULL,         -- behavioral / measurable / screening
    category    VARCHAR(40),                -- 用药与监测 / 血糖 / 运动 ...
    description TEXT NOT NULL
);

-- ---------- 8. 目标量化指标（仅 measurable 目标有） ----------
-- 对应 JSON: goal.targets[] → {metric, code?, operator, value, unit}
CREATE TABLE goal_target (
    id          BIGSERIAL PRIMARY KEY,
    goal_id     BIGINT NOT NULL REFERENCES goal(id) ON DELETE CASCADE,
    metric      VARCHAR(60) NOT NULL,       -- 空腹血糖 / 步行频率 / 用药依从率
    code        VARCHAR(40),                -- 可空（如步行频率无 code）
    operator    comparison_operator,        -- < / >= ...
    value       NUMERIC(12,3),
    unit        VARCHAR(20)
);

-- ---------- 9. 疾病干预（1:1） ----------
-- 对应 JSON: coreExecutionPlan.diseaseIntervention
CREATE TABLE disease_intervention (
    id           BIGSERIAL PRIMARY KEY,
    plan_id      UUID NOT NULL REFERENCES health_plan(id) ON DELETE CASCADE,
    module       VARCHAR(40) NOT NULL,      -- 疾病干预
    drug         VARCHAR(120),              -- 二甲双胍
    dose         VARCHAR(40),               -- 0.5g
    frequency    VARCHAR(40),               -- 早晚餐后
    reminder     TEXT,                      -- App提醒按时服药
    review_cycle TEXT,                      -- 每月复评用药方案
    UNIQUE (plan_id)
);

-- ---------- 10. 营养管理规则（数组扁平化） ----------
-- 对应 JSON: coreExecutionPlan.nutritionManagement.rules[]
-- 规则分两类: 纯描述(rule='低GI') 或 阈值(operator+value+unit)
CREATE TABLE nutrition_rule (
    id          BIGSERIAL PRIMARY KEY,
    plan_id     UUID NOT NULL REFERENCES health_plan(id) ON DELETE CASCADE,
    item        VARCHAR(40) NOT NULL,       -- 主食 / 蔬菜 / 食盐
    rule        VARCHAR(60),                -- 低GI（无 operator 时填充）
    operator    comparison_operator,        -- 可空
    value       NUMERIC(12,3),              -- 可空
    unit        VARCHAR(20)                 -- 可空（g/日）
);

-- ---------- 11. 运动规划（1:1） ----------
-- 对应 JSON: coreExecutionPlan.exercisePlan
CREATE TABLE exercise_plan (
    id           BIGSERIAL PRIMARY KEY,
    plan_id      UUID NOT NULL REFERENCES health_plan(id) ON DELETE CASCADE,
    module       VARCHAR(40) NOT NULL,      -- 运动规划
    type         VARCHAR(40),               -- 步行
    timing       VARCHAR(40),               -- 晚餐后
    frequency    VARCHAR(40),               -- 每日
    duration_min INTEGER,                   -- 30
    split_option TEXT,                      -- 可拆为3×10分钟
    UNIQUE (plan_id)
);

-- ---------- 12. 心理与作息（1:1） ----------
-- 对应 JSON: coreExecutionPlan.psychologyAndRoutine
CREATE TABLE psychology_routine (
    id             BIGSERIAL PRIMARY KEY,
    plan_id        UUID NOT NULL REFERENCES health_plan(id) ON DELETE CASCADE,
    module         VARCHAR(40) NOT NULL,    -- 心理与作息
    sleep_before   VARCHAR(10),             -- 23:00
    relaxation     TEXT,                    -- 每周1次放松训练
    family_support TEXT,                    -- 家属陪伴督促
    UNIQUE (plan_id)
);

-- ---------- 13. 预测性干预（数组） ----------
-- 对应 JSON: coreExecutionPlan.predictiveIntervention[]
CREATE TABLE predictive_intervention (
    id          BIGSERIAL PRIMARY KEY,
    plan_id     UUID NOT NULL REFERENCES health_plan(id) ON DELETE CASCADE,
    type        VARCHAR(60) NOT NULL,       -- 低血糖风险预测 / 天气适应性调整
    action      TEXT NOT NULL
);

-- ---------- 14. 常规记录（周，数组） ----------
-- 对应 JSON: trackingAndAdjustment.routineRecording.weekly[]
CREATE TABLE routine_recording_weekly (
    id          BIGSERIAL PRIMARY KEY,
    plan_id     UUID NOT NULL REFERENCES health_plan(id) ON DELETE CASCADE,
    seq         SMALLINT NOT NULL,          -- 顺序
    item        TEXT NOT NULL               -- 记录饮食完成情况 / 记录运动完成情况
);

-- ---------- 15. 月度监测指标（数组） ----------
-- 对应 JSON: trackingAndAdjustment.routineRecording.monthlyMetrics[]
CREATE TABLE monthly_metric (
    id          BIGSERIAL PRIMARY KEY,
    plan_id     UUID NOT NULL REFERENCES health_plan(id) ON DELETE CASCADE,
    metric      VARCHAR(60) NOT NULL,       -- 空腹血糖 / 血压 / 体重
    code        VARCHAR(40)                 -- GLU_FASTING / BP / WEIGHT
);

-- ---------- 16. 动态调整（1:1） ----------
-- 对应 JSON: trackingAndAdjustment.dynamicAdjustment
CREATE TABLE dynamic_adjustment (
    id          BIGSERIAL PRIMARY KEY,
    plan_id     UUID NOT NULL REFERENCES health_plan(id) ON DELETE CASCADE,
    principle   TEXT,                       -- 根据阶段性数据动态调整...
    UNIQUE (plan_id)
);

-- ---------- 17. 动态调整依据（数组） ----------
-- 对应 JSON: trackingAndAdjustment.dynamicAdjustment.basis[]
CREATE TABLE dynamic_adjustment_basis (
    id          BIGSERIAL PRIMARY KEY,
    plan_id     UUID NOT NULL REFERENCES health_plan(id) ON DELETE CASCADE,
    basis_text  TEXT NOT NULL               -- 任务完成度 / 指标趋势
);

-- ---------- 18. 评估触发（1:1） ----------
-- 对应 JSON: trackingAndAdjustment.assessmentTrigger
CREATE TABLE assessment_trigger (
    id          BIGSERIAL PRIMARY KEY,
    plan_id     UUID NOT NULL REFERENCES health_plan(id) ON DELETE CASCADE,
    trigger     VARCHAR(60),                -- plan-assess 七维评估
    action      TEXT,                       -- 超标即经 HITL 迭代计划
    UNIQUE (plan_id)
);

-- ============================================================
-- 索引（加速按 plan 检索与级联查询）
-- ============================================================
CREATE INDEX idx_baseline_metric_plan        ON baseline_metric(plan_id);
CREATE INDEX idx_diagnosis_plan              ON diagnosis(plan_id);
CREATE INDEX idx_lifestyle_plan              ON lifestyle_inventory(plan_id);
CREATE INDEX idx_risk_item_plan              ON risk_item(plan_id);
CREATE INDEX idx_goal_plan                   ON goal(plan_id);
CREATE INDEX idx_goal_target_goal            ON goal_target(goal_id);
CREATE INDEX idx_nutrition_rule_plan         ON nutrition_rule(plan_id);
CREATE INDEX idx_predictive_plan             ON predictive_intervention(plan_id);
CREATE INDEX idx_routine_weekly_plan         ON routine_recording_weekly(plan_id);
CREATE INDEX idx_monthly_metric_plan         ON monthly_metric(plan_id);
CREATE INDEX idx_dynamic_basis_plan          ON dynamic_adjustment_basis(plan_id);

-- ============================================================
-- updated_at 自动维护
-- ============================================================
CREATE OR REPLACE FUNCTION set_updated_at() RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = now();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_health_plan_updated
BEFORE UPDATE ON health_plan
FOR EACH ROW EXECUTE FUNCTION set_updated_at();
