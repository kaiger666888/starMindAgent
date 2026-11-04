-- 011_route_payload.sql：探索路线层 R1–R5 扩展载荷（Phase 5，ORCH-1 JSONB payload 裁定）。
--
-- 幂等语义：全文件只做条件式加列（IF NOT EXISTS），可无条件重放（dev_test_stack.sh
-- 每次启动无条件重放全部迁移，见脚本「迁移全幂等」约定）。禁止任何数据改写语句。
-- sqlite 侧由 ORM create_all 直接建列（_JSONB with_variant），无迁移依赖。
--
-- - explore_route_level.payload：R1–R5 每层扩展载荷（questions 列表 / teaser_question /
--   pretest_question / answer_len_cap / started_qa 显式 qa_id 映射；P6 的 checkpoint_qids /
--   remediation 直接进 payload 零迁移）。形状见 .planning/phases/5-exploration-route/PLAN.md。
-- - explore_route.planner：路线来源标记（'llm' | 'template'），LLM 失败静态模板兜底的判据（MH-2）。

ALTER TABLE explore_route_level ADD COLUMN IF NOT EXISTS payload JSONB NOT NULL DEFAULT '{}';
ALTER TABLE explore_route      ADD COLUMN IF NOT EXISTS planner TEXT NOT NULL DEFAULT 'llm';
