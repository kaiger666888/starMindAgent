export const EMPTY = { nodes: [], edges: [] }

export const keyOf = value => String(value ?? '').normalize('NFKC').toLowerCase().trim()

// Session edges need not include every concept mentioned in the current answer.
export function includeLayer(graph, concepts) {
  if (!concepts?.length) return graph
  const ids = new Set(graph.nodes.map(n => n.concept_id))
  const additions = []
  for (const c of concepts) {
    const name = c.canonical_name || c.name
    if (!c.concept_id || !name || c.candidate || ids.has(c.concept_id)) continue
    ids.add(c.concept_id)
    additions.push({ ...c, canonical_name: name, aliases: c.aliases || [] })
  }
  return additions.length ? { ...graph, nodes: [...graph.nodes, ...additions] } : graph
}

// Temporary suggestions are only valid for this session and an unambiguous
// seed. Never convert a generated name into a persistent concept ID.
export function suggestionsFor(graph, response, sid, requested) {
  if (!response || response.session_id !== sid) return EMPTY
  if (!Array.isArray(response.extensions)) return EMPTY
  const byName = new Map()
  const byId = new Map(graph.nodes.map(n => [n.concept_id,n]))
  const resolve = id => graph.redirect?.get(id) || id
  for (const n of graph.nodes) {
    for (const text of [n.canonical_name, ...(n.aliases || [])]) {
      const name = keyOf(text)
      if (!name) continue
      const prior = byName.get(name)
      byName.set(name, prior === undefined || prior === n.concept_id ? n.concept_id : null)
    }
  }
  const nodes = new Map()
  const edges = []
  const unlinked = new Set()
  for (const item of response.extensions || []) {
    if (!Array.isArray(item?.related)) continue
    const key = keyOf(item.seed)
    // Older responses carry only the seed name. Prefer a verified response
    // ID and reject a mismatched name or an unsolicited seed.
    let source = byName.get(key)
    if (item.seed_id != null) {
      const seed = byId.get(resolve(item.seed_id))
      source = seed && key && [seed.canonical_name, ...(seed.aliases || [])]
        .some(text => keyOf(text) === key) ? seed.concept_id : null
    }
    if (requested && resolve(requested) !== source) source = null
    for (const r of item.related) {
      const name = typeof r?.name === 'string' && r.name.trim()
      if (!name || r.is_explored || byName.has(keyOf(name))) continue
      if (!source) {
        unlinked.add(name)
        continue
      }
      const id = 'idea:' + sid + ':' + source + ':' + keyOf(name)
      if (nodes.has(id)) continue
      nodes.set(id, { concept_id: id, canonical_name: name, aliases: [],
        suggestion: true, seed: source, reason: typeof r.reason === 'string' ? r.reason : '' })
      edges.push({ edge_id: 'link:' + id, source_id: source, target_id: id, origin: 'suggestion' })
    }
  }
  return { nodes: Array.from(nodes.values()), edges, unlinked: Array.from(unlinked) }
}

export function elements(graph) {
  return {
    nodes: graph.nodes.map(n => ({
      data: { id: n.concept_id, label: n.canonical_name, aliases: n.aliases || [],
        understood: n.understood, explore_count: n.explore_count || 0,
        route_state: n.route_state, is_extension: !!n.suggestion, reason: n.reason },
      classes: n.route_state || (n.suggestion ? 'suggestion' : n.understood ? 'known' : ''),
    })),
    edges: graph.edges.map(e => ({
      data: { id: e.edge_id, source: e.source_id, target: e.target_id,
        origin: e.origin, relation: e.relation_type },
      classes: e.origin === 'suggestion' ? 'suggestion' : '',
    })),
  }
}
