-- ============================================================
-- 科研全流程 AI-Agent 数据库 Schema (PostgreSQL 15+)
-- 生产环境使用 PostgreSQL，开发环境使用 SQLite (自动创建)
-- ============================================================

-- 用户表
CREATE TABLE IF NOT EXISTS users (
    id SERIAL PRIMARY KEY,
    username VARCHAR(100) UNIQUE NOT NULL,
    email VARCHAR(255) UNIQUE,
    full_name VARCHAR(100),
    hospital VARCHAR(200),
    department VARCHAR(100),
    title VARCHAR(50),
    role VARCHAR(20) DEFAULT 'user',
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 研究项目表
CREATE TABLE IF NOT EXISTS projects (
    id SERIAL PRIMARY KEY,
    user_id INTEGER REFERENCES users(id),
    title VARCHAR(500) NOT NULL,
    description TEXT,
    specialty VARCHAR(100),
    study_type VARCHAR(50),
    status VARCHAR(20) DEFAULT 'draft',
    metadata JSONB,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 文献表
CREATE TABLE IF NOT EXISTS literatures (
    id SERIAL PRIMARY KEY,
    project_id INTEGER REFERENCES projects(id),
    title TEXT NOT NULL,
    authors TEXT,
    journal VARCHAR(200),
    year INTEGER,
    doi VARCHAR(100),
    abstract TEXT,
    source VARCHAR(50),
    url TEXT,
    pico JSONB,
    is_duplicate BOOLEAN DEFAULT FALSE,
    duplicate_of INTEGER REFERENCES literatures(id),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 论文表
CREATE TABLE IF NOT EXISTS papers (
    id SERIAL PRIMARY KEY,
    project_id INTEGER REFERENCES projects(id),
    literature_id INTEGER REFERENCES literatures(id),
    title TEXT NOT NULL,
    doi VARCHAR(100),
    file_path TEXT,
    sections JSONB,
    structured_abstract JSONB,
    key_data JSONB,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 研究方案表
CREATE TABLE IF NOT EXISTS protocols (
    id SERIAL PRIMARY KEY,
    project_id INTEGER REFERENCES projects(id),
    title TEXT NOT NULL,
    research_idea TEXT,
    specialty VARCHAR(100),
    study_type VARCHAR(50),
    sections JSONB,
    references JSONB,
    version INTEGER DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 标书表
CREATE TABLE IF NOT EXISTS proposals (
    id SERIAL PRIMARY KEY,
    project_id INTEGER REFERENCES projects(id),
    protocol_id INTEGER REFERENCES protocols(id),
    title TEXT NOT NULL,
    template VARCHAR(50) DEFAULT 'national_fund',
    sections JSONB,
    word_count INTEGER,
    checklist JSONB,
    version INTEGER DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- eCRF 表单表
CREATE TABLE IF NOT EXISTS ecrf_forms (
    id SERIAL PRIMARY KEY,
    project_id INTEGER REFERENCES projects(id),
    study_title VARCHAR(500),
    form_schema JSONB,
    data_dictionary JSONB,
    cdisc_compliant BOOLEAN DEFAULT TRUE,
    version INTEGER DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 临床数据表
CREATE TABLE IF NOT EXISTS clinical_data (
    id SERIAL PRIMARY KEY,
    project_id INTEGER REFERENCES projects(id),
    ecrf_id INTEGER REFERENCES ecrf_forms(id),
    subject_id VARCHAR(50),
    visit VARCHAR(50),
    data JSONB,
    qc_status VARCHAR(20) DEFAULT 'pending',
    qc_issues JSONB,
    is_locked BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 审计日志表
CREATE TABLE IF NOT EXISTS audit_logs (
    id SERIAL PRIMARY KEY,
    user_id INTEGER REFERENCES users(id),
    project_id INTEGER REFERENCES projects(id),
    action VARCHAR(100),
    entity_type VARCHAR(50),
    entity_id INTEGER,
    old_value JSONB,
    new_value JSONB,
    ip_address VARCHAR(45),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- SAP 统计分析计划表
CREATE TABLE IF NOT EXISTS saps (
    id SERIAL PRIMARY KEY,
    project_id INTEGER REFERENCES projects(id),
    protocol_id INTEGER REFERENCES protocols(id),
    title TEXT NOT NULL,
    template VARCHAR(50) DEFAULT 'ich_e9',
    sections JSONB,
    ich_compliant BOOLEAN DEFAULT TRUE,
    version INTEGER DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- CSR 临床总结报告表
CREATE TABLE IF NOT EXISTS csrs (
    id SERIAL PRIMARY KEY,
    project_id INTEGER REFERENCES projects(id),
    sap_id INTEGER REFERENCES saps(id),
    title TEXT NOT NULL,
    template VARCHAR(50) DEFAULT 'ich_e3',
    sections JSONB,
    figures JSONB,
    tables JSONB,
    ich_compliant BOOLEAN DEFAULT TRUE,
    version INTEGER DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 对话历史表
CREATE TABLE IF NOT EXISTS chat_history (
    id SERIAL PRIMARY KEY,
    user_id INTEGER REFERENCES users(id),
    project_id INTEGER REFERENCES projects(id),
    module VARCHAR(50),
    role VARCHAR(20),
    content TEXT,
    context JSONB,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 索引
CREATE INDEX IF NOT EXISTS idx_literatures_project ON literatures(project_id);
CREATE INDEX IF NOT EXISTS idx_literatures_doi ON literatures(doi);
CREATE INDEX IF NOT EXISTS idx_papers_project ON papers(project_id);
CREATE INDEX IF NOT EXISTS idx_protocols_project ON protocols(project_id);
CREATE INDEX IF NOT EXISTS idx_clinical_data_project ON clinical_data(project_id);
CREATE INDEX IF NOT EXISTS idx_clinical_data_subject ON clinical_data(subject_id);
CREATE INDEX IF NOT EXISTS idx_chat_history_user ON chat_history(user_id);
CREATE INDEX IF NOT EXISTS idx_audit_logs_project ON audit_logs(project_id);
