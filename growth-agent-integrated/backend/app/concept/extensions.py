"""One explicit, read-only suggestion request against the visible session graph."""
from __future__ import annotations

from collections import Counter
import json
import logging
import unicodedata

log = logging.getLogger(__name__)
LIMIT = 12


class MissingSeed(ValueError):
    """The reader chose a stale or out-of-scope term."""


def _key(value):
    return unicodedata.normalize("NFKC", value).casefold().strip() if isinstance(value, str) else ""


def _choose(graph, seed_id):
    hidden = {str(p["absorbed_id"]) for p in graph["display_merges"]}
    nodes = [n for n in graph["nodes"] if str(n["concept_id"]) not in hidden and _key(n["canonical_name"])]
    if seed_id is not None:
        chosen = [n for n in nodes if str(n["concept_id"]) == seed_id]
        if not chosen:
            raise MissingSeed("请从当前会话重新选择概念")
        return chosen
    names = Counter(_key(n["canonical_name"]) for n in nodes)
    unique = [n for n in nodes if names[_key(n["canonical_name"])] == 1]
    unique.sort(key=lambda n: (-int(n.get("explore_count") or 0), n["canonical_name"]))
    return unique[:LIMIT]


def _parse(raw, seeds, known):
    # Tolerate a Markdown fence. Never trust a model-supplied ID or an invented seed.
    data = json.loads(raw[raw.index("["):raw.rindex("]")+1])
    by_name = {_key(n["canonical_name"]): n for n in seeds}
    result = {}
    seen = set()
    for row in data:
        if not isinstance(row, dict) or not isinstance(row.get("related"), list):
            continue
        seed = by_name.get(_key(row.get("seed")))
        if seed is None:
            continue
        sid = str(seed["concept_id"])
        for item in row["related"]:
            if not isinstance(item, dict):
                continue
            name = _key(item.get("name"))
            if not name or (sid, name) in seen:
                continue
            group = result.setdefault(sid, {"seed_id": sid, "seed": seed["canonical_name"], "related": []})
            seen.add((sid, name))
            reason = item.get("reason")
            group["related"].append({"name": item["name"].strip(),
                                     "reason": reason.strip() if isinstance(reason, str) else "",
                                     "is_explored": name in known})
    if data and not result:
        raise ValueError("no verifiable suggestions")
    return list(result.values())


async def suggest(graph: dict, hops: int, seed_id: str | None) -> dict:
    from app.inference.backend import default_backend

    seeds = _choose(graph, seed_id)
    names = [n["canonical_name"] for n in seeds]
    output = {"session_id": graph["session_id"], "seeds": names, "extensions": []}
    if not seeds:
        return {**output, "note": "还没有可区分的概念，请先选一个词。"}
    known = {_key(text) for n in graph["nodes"]
             for text in [n["canonical_name"], *(n.get("aliases") or [])]}
    system = (
        "你是知识图谱扩展助手。输入数组里每个字符串都是概念名。对每个种子列出 2-3 个紧密关联的概念。"
        "只输出 JSON 数组，每项 {seed, related:[{name, reason}]}。seed 原样保留，name 用概念规范名，"
        "reason 用一句话说明关联。"
    )
    user = f"种子概念：{json.dumps(names, ensure_ascii=False)}\n扩展 {hops} 跳。"
    try:
        backend = default_backend()
        if not hasattr(backend, "complete_text"):
            return {**output, "note": "当前模型不支持联想。"}
        raw = await backend.complete_text(system, user, timeout=30.0)
    except Exception as exc:
        log.warning("Graph extension unavailable (%s)", type(exc).__name__)
        return {**output, "error": "生成联想失败，请稍后再试。"}
    try:
        output["extensions"] = _parse(raw, seeds, known)
    except (TypeError, ValueError, AttributeError):
        return {**output, "error": "无法确认联想来源，请重试。"}
    return output
