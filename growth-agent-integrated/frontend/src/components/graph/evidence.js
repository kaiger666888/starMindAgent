const refersTo = (c,node) => c.concept_id === node.concept_id ||
  (!!node.group && c.concept_id === node.group.absorbed_id)

const ends = /[。！？!?；;\n]|[.](?=\s|$)/g

// Preserve spelling and punctuation. An alias is not a unique identifier.
// Only quote its text when the layer was also tagged with the selected ID.
export function excerpt(layer, node) {
  if (!node || node.suggestion || !layer?.answer) return ''
  const tagged = layer.concepts?.some(c => refersTo(c,node))
  const names = [node.canonical_name, ...(tagged ? node.aliases || [] : [])].filter(Boolean)
  const text = layer.answer
  for (const name of names) {
    const escaped = name.replace(/[.*+?^{}$()|[\]\\]/g, '\\$&')
    // A single Latin letter inside a longer word is not evidence.
    const pattern = (/^\w/.test(name) ? '(?<!\\w)' : '') + escaped + (/\w$/.test(name) ? '(?!\\w)' : '')
    const found = new RegExp(pattern, 'iu').exec(text)
    if (!found) continue
    let start = 0
    let end = text.length
    for (const stop of text.matchAll(ends)) {
      if (stop.index < found.index) start = stop.index + 1
      if (stop.index >= found.index + found[0].length) {
        end = stop.index + 1
        break
      }
    }
    const left = Math.max(start, found.index - 45)
    const right = Math.min(end, found.index + found[0].length + 80)
    return (left > start ? '…' : '') + text.slice(left,right).trim() + (right < end ? '…' : '')
  }
  return ''
}

// Prefer the nearest ancestor, then another visited branch. Use an existing QA
// containing this concept ID, never an inferred parent or a generated summary.
export function mentionsFor(node, tree, path, history) {
  if (!node || !tree || node.suggestion) return []
  const current = path.at(-1)
  const matches = new Map()
  const walk = (layer, depth) => {
    if (layer.qa_id && layer.qa_id !== current && layer.concepts?.some(c => refersTo(c,node))) {
      matches.set(layer.qa_id, { layer, depth })
    }
    for (const child of layer.children || []) walk(child, depth + 1)
  }
  walk(tree, 1)
  const ids = new Set([...path.slice(0,-1).reverse(), ...history.slice().reverse(), ...matches.keys()])
  return Array.from(ids, id => matches.get(id)).filter(Boolean)
}

function describe(edge, name, peer) {
  if (edge.origin === 'co_occurrence') return '与' + name(peer) + '共现'
  if (edge.origin === 'user_click') {
    return edge.relation_type === 'follow_up'
      ? '从' + name(edge.source_id) + '追问' + name(edge.target_id) : '下钻记录 · 旧起点未核实'
  }
  if (edge.origin === 'domain_graph') {
    return '项目 · ' + name(edge.source_id) + ' ' + (edge.relation_type || '关联') + ' ' + name(edge.target_id)
  }
}

// On demand, include parallel links that share one stroke on the reading map.
export function connections(scene, node) {
  if (node.suggestion) return [relationship(scene,node)]
  const id = node.concept_id
  const names = new Map(scene.all.nodes.map(n => [n.concept_id,n.canonical_name]))
  const edges = scene.neighbors?.get(id) || scene.edges.filter(e => e.source_id === id || e.target_id === id)
  const labels = edges.map(e => describe(e, key => names.get(key), e.source_id === id ? e.target_id : e.source_id))
  return [...new Set(labels.filter(Boolean))]
}

export function relationship(scene, node) {
  if (!node) return ''
  const name = id => scene.all.nodes.find(n => n.concept_id === id)?.canonical_name
  if (node.suggestion) return '来自 ' + name(node.seed)
  const edges = scene.neighbors?.get(node.concept_id) || []
  const edge = edges[0]
  const peer = edge?.source_id === node.concept_id ? edge?.target_id : edge?.source_id
  const origins = new Set(edges.map(e => e.origin))
  if (origins.size > 1) {
    const structural = edges.find(e => e.origin === 'domain_graph')
    return [origins.has('user_click') && '有下钻记录', origins.has('co_occurrence') && '共现',
      structural && '项目 ' + (structural.relation_type || '关系')].filter(Boolean).join(' · ')
  }
  const label = edge && describe(edge,name,peer)
  if (label) return label
  const count = node.explore_count
  return [node.understood && '已理解', count != null && '探索 ' + count + ' 次'].filter(Boolean).join(' · ')
}

// The overview draws every edge. Group by the opposite endpoint so a term
// present under two sources appears once without discarding the distinction.
export function directPeers(graph, selected) {
  if (!selected) return []
  const anchor = selected.concept_id
  const peers = new Map()
  for (const edge of graph.edges) {
    const out = edge.source_id === anchor
    if (!out && edge.target_id !== anchor) continue
    const id = out ? edge.target_id : edge.source_id
    if (id === anchor) continue
    let label
    if (edge.origin === 'co_occurrence') label = '共现'
    if (edge.origin === 'user_click') {
      label = edge.relation_type === 'follow_up' ? (out ? '从当前词追问' : '由这个词追问到当前词')
        : '下钻记录 · 旧起点未核实'
    }
    if (edge.origin === 'domain_graph') {
      label = (out ? '项目 → ' : '项目 ← ') + (edge.relation_type || '关联')
    }
    if (!label) continue
    if (!peers.has(id)) peers.set(id,new Set())
    peers.get(id).add(label)
  }
  return graph.nodes.filter(n => peers.has(n.concept_id))
    .map(n => ({ ...n, links:[...peers.get(n.concept_id)] }))
}
