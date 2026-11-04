-- 012_route_cards.sql：路线记忆卡片扩展列（Phase 6，R10 明文授权「复用现有卡片表 + 新增字段」）。
--
-- 幂等语义：全文件只做条件式加列（IF NOT EXISTS），可无条件重放（dev_test_stack.sh
-- 每次启动无条件重放全部迁移，见脚本「迁移全幂等」约定）。禁止任何数据改写语句。
-- 全部可空：加性无害，旧行为不读不写（普通卡三列恒 NULL，路线卡才有值）。
-- sqlite 侧由 ORM create_all 直接建列，无迁移依赖。
--
-- - memory_card.card_type：卡型（locate|module|why|trace|tradeoff|what_if），R7 级别配额映射；
--   普通卡（worker/选段建卡）恒 NULL。
-- - memory_card.source_level：来源路线级 1..4，route_cards 生成时写入；普通卡恒 NULL。
-- - memory_card.evidence_pointer："path#symbol" 代码证据指针（R7 卡背）；普通卡恒 NULL。

ALTER TABLE memory_card ADD COLUMN IF NOT EXISTS card_type        TEXT;
ALTER TABLE memory_card ADD COLUMN IF NOT EXISTS source_level     INTEGER;
ALTER TABLE memory_card ADD COLUMN IF NOT EXISTS evidence_pointer TEXT;
