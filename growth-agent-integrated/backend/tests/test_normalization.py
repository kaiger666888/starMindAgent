"""归一化三级流水线逻辑测试（桩 embedder/judge，不依赖 DB embedding 服务）。"""
import pytest
from app.concept.thresholds import Thresholds
from app.concept.service import _color_tier


def test_thresholds_defaults():
    t = Thresholds()
    assert t.embedding_high >= t.embedding_low  # 灰区合法
    assert t.embedding_recall_topk >= 1
    # 门禁目标
    assert t.target_merge_precision >= 0.95
    assert t.target_merge_recall >= 0.85


def test_color_tier_mapping():
    """技术架构文档 4.4 热度色彩映射规则。"""
    assert _color_tier(0) == "gray"
    assert _color_tier(1) == "green"
    # >=2 按 1/2/4/8 四档对数映射 淡红->深红
    assert _color_tier(2) == "red_2"
    assert _color_tier(3) == "red_2"
    assert _color_tier(4) == "red_3"
    assert _color_tier(7) == "red_3"
    assert _color_tier(8) == "red_4"
    assert _color_tier(100) == "red_4"


# ---------------------------------------------------------------------------
# P4 追加：域 guard 用例（只追加，不改既有用例）
# ---------------------------------------------------------------------------

from sqlalchemy import select

from app.db import session_scope
from app.models.tables import ConceptNode, QASession
from app.schemas import ConceptItem


async def _make_session() -> str:
    async with session_scope() as s:
        sess = QASession(user_id=None, domain_tag="imported")
        s.add(sess)
        await s.flush()
        return str(sess.session_id)


async def _add_node(name: str, *, domain_tag: str | None, source="llm_extracted",
                    aliases=None) -> str:
    async with session_scope() as s:
        node = ConceptNode(canonical_name=name, aliases=list(aliases or []),
                           source=source, domain_tag=domain_tag)
        s.add(node)
        await s.flush()
        return str(node.concept_id)


async def _node_tag(concept_id: str) -> str | None:
    async with session_scope() as s:
        row = (await s.execute(
            select(ConceptNode).where(ConceptNode.concept_id == concept_id)
        )).scalar_one_or_none()
        return row.domain_tag if row is not None else None


async def test_domain_guard_blocks_other_project_alias_match(mem_db):
    """异 project:* 域节点不命中：项目 B 抽 'Engine' 不合并项目 A 的 'Engine'。"""
    sid = await _make_session()
    id_a = await _add_node("Engine", domain_tag="project:a")
    from app.concept.normalization import normalizer

    hit = await normalizer._alias_exact_match("Engine", sid, domain_tag="project:b")
    assert hit is None or str(hit["concept_id"]) != id_a, "异项目节点被 guard 排除"


async def test_domain_guard_allows_preset_and_null_domain(mem_db):
    """传入 domain_tag 时 preset/NULL 域节点仍可命中合并（全局知识复用）。"""
    sid = await _make_session()
    id_preset = await _add_node("Engine", domain_tag=None, source="preset")
    id_imported = await _add_node("Raft", domain_tag="imported")
    from app.concept.normalization import normalizer

    hit = await normalizer._alias_exact_match("Engine", sid, domain_tag="project:b")
    assert hit is not None and str(hit["concept_id"]) == id_preset
    hit2 = await normalizer._alias_exact_match("Raft", sid, domain_tag="project:b")
    assert hit2 is not None and str(hit2["concept_id"]) == id_imported


async def test_no_domain_tag_keeps_legacy_global_match(mem_db):
    """不传 domain_tag（QA 导入路径）旧行为不变：全局匹配（含 project:* 节点）。"""
    sid = await _make_session()
    id_a = await _add_node("Engine", domain_tag="project:a")
    from app.concept.normalization import normalizer

    hit = await normalizer._alias_exact_match("Engine", sid)  # 无 domain_tag
    assert hit is not None and str(hit["concept_id"]) == id_a, "旧行为：全局命中"


async def test_normalize_with_domain_tag_merges_into_preset(mem_db, no_audit):
    """normalize 传入 domain_tag：preset 域同名节点命中合并（第一级 alias）。"""
    sid = await _make_session()
    id_preset = await _add_node("Engine", domain_tag=None, source="preset")
    await _add_node("Engine", domain_tag="project:a")  # 异项目同名（应被排除）
    from app.concept.normalization import normalizer

    res = await normalizer.normalize(
        ConceptItem(name="Engine", aliases=[], confidence=0.9),
        qa_id=None, session_id=sid, domain_tag="project:b")
    assert str(res["concept_id"]) == id_preset, "合并进 preset 域节点而非异项目节点"


async def test_filter_recall_project_firewall(mem_db):
    """_filter_recall：异 project 候选剔除；preset/NULL/同 project 保留；None 原样。"""
    id_a = await _add_node("A", domain_tag="project:a")
    id_b = await _add_node("B", domain_tag="project:b")
    id_null = await _add_node("C", domain_tag=None)
    from app.concept.normalization import normalizer

    cands = [(id_a, 0.9), (id_b, 0.8), (id_null, 0.7)]
    filtered = await normalizer._filter_recall(list(cands), "project:b")
    assert [c[0] for c in filtered] == [id_b, id_null], "仅剔除异 project:* 候选"
    # domain_tag=None（QA 路径）原样返回
    same = await normalizer._filter_recall(list(cands), None)
    assert same == cands
    # 空候选
    assert await normalizer._filter_recall([], "project:b") == []


async def test_create_node_sets_domain_tag(mem_db):
    """_create_node：带 domain_tag 落库；不带（None）与历史一致。"""
    from app.concept.normalization import normalizer

    sid = await _make_session()
    node = await normalizer._create_node(
        ConceptItem(name="新概念", aliases=["x"], confidence=0.8), sid, "project:z")
    assert await _node_tag(str(node.concept_id)) == "project:z"
    node2 = await normalizer._create_node(
        ConceptItem(name="新概念2", aliases=[], confidence=0.8), sid)
    assert await _node_tag(str(node2.concept_id)) is None
