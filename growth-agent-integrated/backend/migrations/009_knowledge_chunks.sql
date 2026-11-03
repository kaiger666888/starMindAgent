-- 009_knowledge_chunks.sql（手写幂等版）
-- 历史：原文件丢失被空目录顶替破坏容器挂载后，2026-10-16 曾用 pg_dump 还原件
-- （\restrict/\unrestrict 伪指令 + OWNER TO + 非幂等 DDL）顶上；老库重放必炸。
-- 本版手写全幂等（IF NOT EXISTS 系），形状与现库完全一致：
--   - BIGSERIAL 生成同名序列 knowledge_chunk_id_seq
--   - UNIQUE (material_id, chunk_index) 生成同名约束 knowledge_chunk_material_id_chunk_index_key
--   - FK 自动命名 knowledge_chunk_material_id_fkey
CREATE EXTENSION IF NOT EXISTS vector;  -- embedding 列依赖；旧库为 no-op

CREATE TABLE IF NOT EXISTS knowledge_chunk (
    id          BIGSERIAL   PRIMARY KEY,
    material_id UUID        NOT NULL REFERENCES learning_material(material_id) ON DELETE CASCADE,
    chunk_index INT         NOT NULL,
    content     TEXT        NOT NULL,
    chunk_type  VARCHAR(32) NOT NULL DEFAULT 'doc',
    source_path VARCHAR(512),
    language    VARCHAR(32),
    embedding   vector(1024),
    embed_model VARCHAR(64) NOT NULL DEFAULT 'bge-m3',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (material_id, chunk_index)   -- 生成约束名与 pg_dump 版一致
);
CREATE INDEX IF NOT EXISTS idx_knowledge_chunk_embedding
    ON knowledge_chunk USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS idx_knowledge_chunk_material ON knowledge_chunk (material_id);
