// Equal titles can refer to different domains. Prefer a readable distinction
// over internal IDs. A short unique suffix is the final fallback only.
export function pairTitles(a,b) {
  const names = [a?.canonical_name,b?.canonical_name]
  if (!a || !b || names[0] !== names[1] || a.concept_id === b.concept_id) return names
  for (const identify of [n => n.domain_tag, n => n.aliases?.[0]]) {
    const tags = [identify(a),identify(b)]
    if (tags.every(Boolean) && tags[0] !== tags[1]) return names.map((name,i) => name + ' · ' + tags[i])
  }
  let n = 5
  while (a.concept_id.slice(-n) === b.concept_id.slice(-n)) n++
  return [a,b].map(node => node.canonical_name + ' · 编号 ' + node.concept_id.slice(-n))
}

// Display-only, reversible view. Keep the original graph and each node's own
// learning state intact. A collapsed name is also searchable as an alias.
export function groupedGraph(graph) {
  const groups = graph.display_merges
  if (!groups?.length) return graph
  const byId = new Map(graph.nodes.map(n => [n.concept_id,n]))
  const redirect = new Map()
  const visibleGroups = []
  for (const pair of groups) {
    const a = byId.get(pair.survivor_id)
    const b = byId.get(pair.absorbed_id)
    if (!a || !b || a === b || a.group || b.group) continue
    const [first,second] = pairTitles(a,b)
    const group = { ...pair, first, second }
    visibleGroups.push(group)
    const aliases = [...new Set([...(a.aliases || []), b.canonical_name, ...(b.aliases || [])])]
    byId.set(a.concept_id, { ...a, aliases, group })
    byId.delete(b.concept_id)
    redirect.set(b.concept_id,a.concept_id)
  }
  const edges = []
  const seen = new Set()
  for (const edge of graph.edges) {
    const source = redirect.get(edge.source_id) || edge.source_id
    const target = redirect.get(edge.target_id) || edge.target_id
    if (source === target) continue
    const pair = [source,target]
    if (edge.origin === 'co_occurrence') pair.sort()
    const key = JSON.stringify([...pair,edge.origin,edge.relation_type])
    if (seen.has(key)) continue
    seen.add(key)
    edges.push({ ...edge, source_id:source, target_id:target })
  }
  return { ...graph, nodes:[...byId.values()], edges, redirect, display_merges:visibleGroups }
}

export function changeGroups(graph, pair, undo) {
  const groups = (graph.display_merges || []).filter(p => p.merge_id !== pair.merge_id)
  return { ...graph, display_merges: undo ? groups : [...groups,pair] }
}
