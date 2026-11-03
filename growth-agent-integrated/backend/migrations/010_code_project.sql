-- 010_code_project.sql
-- 代码工程导入：project = 1 份特殊 learning_material（content=综合报告 md）+ code_project 元数据行
-- 全幂等（IF NOT EXISTS 系）：dev_test_stack.sh 每次启动无条件重放全部迁移，重放安全。
-- 目标库：已应用 001-009 的 PG16（pgvector 由 009 装好）。

-- 工程主表：1 个工程 = 1 份特殊 learning_material（content=综合报告 md）+ 本表元数据行
CREATE TABLE IF NOT EXISTS code_project (
    project_id      UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    material_id     UUID        NOT NULL REFERENCES learning_material(material_id) ON DELETE CASCADE,
    user_id         TEXT        NOT NULL REFERENCES app_user(user_id) ON DELETE CASCADE,
    name            TEXT        NOT NULL,
    source_type     TEXT        NOT NULL DEFAULT 'zip',
    source_ref      TEXT,
    status          TEXT        NOT NULL DEFAULT 'pending',
    stage_progress  JSONB       NOT NULL DEFAULT '{}',
    stats           JSONB       NOT NULL DEFAULT '{}',
    error           TEXT,
    session_id      UUID,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_project_status CHECK (status IN (
        'pending','walking','chunking','embedding','summarizing',
        'synthesizing','extracting','planning','done','failed','cancelled'))
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_code_project_material ON code_project (material_id);
CREATE INDEX IF NOT EXISTS idx_code_project_user ON code_project (user_id, created_at DESC);

-- 工程文件清单（断点续跑单元：rel_path 唯一，summary/is_summarized 支撑摘要缓存）
CREATE TABLE IF NOT EXISTS project_file (
    file_id         UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id      UUID        NOT NULL REFERENCES code_project(project_id) ON DELETE CASCADE,
    rel_path        TEXT        NOT NULL,
    module_path     TEXT        NOT NULL DEFAULT '.',
    language        VARCHAR(32),
    size_bytes      INT         NOT NULL DEFAULT 0,
    sha1            CHAR(40)    NOT NULL,
    chunk_count     INT         NOT NULL DEFAULT 0,
    summary         TEXT,
    is_summarized   BOOLEAN     NOT NULL DEFAULT FALSE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_project_file UNIQUE (project_id, rel_path)
);
CREATE INDEX IF NOT EXISTS idx_project_file_module ON project_file (project_id, module_path);

-- 模块级摘要（map-reduce 的 map 层产物）
CREATE TABLE IF NOT EXISTS project_module (
    module_id       UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id      UUID        NOT NULL REFERENCES code_project(project_id) ON DELETE CASCADE,
    module_path     TEXT        NOT NULL,
    file_count      INT         NOT NULL DEFAULT 0,
    summary         TEXT,
    mechanisms      JSONB       NOT NULL DEFAULT '[]',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_project_module UNIQUE (project_id, module_path)
);

-- knowledge_chunk 增列：代码分块定位（文件相对路径 + 顶层符号名）
ALTER TABLE knowledge_chunk ADD COLUMN IF NOT EXISTS module_path VARCHAR(512);
ALTER TABLE knowledge_chunk ADD COLUMN IF NOT EXISTS symbol_name VARCHAR(256);
CREATE INDEX IF NOT EXISTS idx_chunk_module ON knowledge_chunk (material_id, module_path);

-- 探索路线头表（plan_version 预留路线重规划）
CREATE TABLE IF NOT EXISTS explore_route (
    route_id        UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id      UUID        NOT NULL REFERENCES code_project(project_id) ON DELETE CASCADE,
    plan_version    INT         NOT NULL DEFAULT 1,
    rationale       TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_route_project UNIQUE (project_id)
);

-- 探索路线分层（L1 全景 -> L2 子系统 -> L3 机制 -> ...；层 = 引导问题，点击发起 QA 探索）
CREATE TABLE IF NOT EXISTS explore_route_level (
    id                   UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    route_id             UUID        NOT NULL REFERENCES explore_route(route_id) ON DELETE CASCADE,
    level_index          INT         NOT NULL,
    title                TEXT        NOT NULL,
    guiding_question     TEXT        NOT NULL,
    target_concept_ids   JSONB       NOT NULL DEFAULT '[]',
    target_concept_names JSONB       NOT NULL DEFAULT '[]',
    root_qa_id           UUID,
    started_at           TIMESTAMPTZ,
    CONSTRAINT uq_route_level UNIQUE (route_id, level_index)
);
