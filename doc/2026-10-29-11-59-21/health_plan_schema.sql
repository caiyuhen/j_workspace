-- ============================================================
-- 健康管理计划 —— 单表可扩展 Schema
-- 目标库 : PostgreSQL 14+
-- 数据源 : health_management_plan.json
-- 设计   : 1 张主表，核心检索字段提升为列，完整结构整存于 JSONB
--          新增计划板块 / 字段 → 只改 JSON，不动表结构
-- ============================================================

CREATE TABLE health_plan (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    -- ---- 提升为列的核心字段（便于检索 / 过滤 / 审计，无需解析 JSON）----
    title         VARCHAR(120) NOT NULL,                 -- planMeta.title
    status        VARCHAR(20)  NOT NULL DEFAULT 'DRAFT', -- 草稿 / 已确认 / 执行中 / 归档（用 VARCHAR 保持可扩展）
    confirmation  VARCHAR(20)  NOT NULL DEFAULT 'PENDING',-- 待医护确认 / 已确认 / 已驳回
    version       VARCHAR(20)  NOT NULL DEFAULT 'draft', -- planMeta.version
    plan_type     VARCHAR(40)  NOT NULL DEFAULT 'HEALTH_MANAGEMENT', -- 计划类型，预留扩展多类计划
    patient_ref   VARCHAR(64),                            -- 患者标识（外部引用，真实系统必填）

    -- ---- 可扩展载荷：完整计划结构整存整取 ----
    payload       JSONB NOT NULL,                         -- 整份 health_management_plan.json

    -- ---- 审计字段（满足 GCP / 21 CFR Part 11 可追溯）----
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_by    VARCHAR(64)
);

-- ============================================================
-- 索引
-- ============================================================
-- GIN：对 JSONB 内任意键/路径做高效检索（如 planMeta、goalSettingSMART 等）
CREATE INDEX idx_health_plan_payload ON health_plan USING GIN (payload jsonb_path_ops);
-- 常用检索列
CREATE INDEX idx_health_plan_status      ON health_plan (status);
CREATE INDEX idx_health_plan_patient     ON health_plan (patient_ref);
CREATE INDEX idx_health_plan_type        ON health_plan (plan_type);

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

-- ============================================================
-- 用法示例
-- ============================================================
-- 1) 写入（整存 JSON）
-- INSERT INTO health_plan (title, status, payload)
-- VALUES ('健康管理计划核心模板', 'DRAFT', '{"planMeta":{...}, "basicHealthAssessment":{...}, ...}'::jsonb);

-- 2) 检索某患者全部计划
-- SELECT id, title, status, payload->'goalSettingSMART' FROM health_plan WHERE patient_ref = 'PT-0001';

-- 3) 按 JSON 内字段过滤（如 HbA1c 目标 < 7）
-- SELECT id, payload->'goalSettingSMART'->'midLongTerm'
-- FROM health_plan
-- WHERE payload @@ '$.goalSettingSMART.midLongTerm.goals[*].targets[*].value < 7';

-- 4) 扩展：新增一个计划板块，无需 ALTER TABLE
--   UPDATE health_plan SET payload = payload || '{"newModule": {...}}'::jsonb WHERE id = '...';
