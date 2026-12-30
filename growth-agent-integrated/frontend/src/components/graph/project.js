import { EMPTY, keyOf } from './model.js'

const PRIORITY = { user_click: 0, domain_graph: 1, co_occurrence: 2, suggestion: 3 }

const latin = ch => /[a-z0-9_]/.test(ch || '')
function containsTerm(text, term) {
  for (let at=text.indexOf(term); at>=0; at=text.indexOf(term,at+1)) {
    if (latin(term[0]) && latin(text[at-1])) continue
    if (latin(term.at(-1)) && latin(text[at+term.length])) continue
    return true
  }
  return false
}

export function focusFor(layer, graph, manual) {
  const byId = new Map(graph.nodes.map(n => [n.concept_id, n]))
  if (byId.has(manual)) return manual
  const origin = graph.redirect?.get(layer?.sourceConceptId) || layer?.sourceConceptId
  if (byId.has(origin)) return origin
  const question = keyOf(layer?.question)
  const title = keyOf(layer?.displayLabel)
  const own = (layer?.concepts || []).map(c => byId.get(graph.redirect?.get(c.concept_id) || c.concept_id)).filter(Boolean)
  const terms = n => [n.canonical_name,...(n.aliases || [])].map(keyOf).filter(Boolean)
  if (title) {
    const exact = graph.nodes.filter(n => !n.suggestion && terms(n).includes(title))
    if (exact.length === 1) return exact[0].concept_id
  }
  // Check the most specific unambiguous phrase. A letter inside an English
  // word is not a match, and a shared alias does not identify one concept.
  const best = new Set()
  let length = 0
  for (const n of own) {
    for (const term of terms(n)) {
      if (term.length < length || !containsTerm(question,term)) continue
      if (term.length > length) best.clear()
      length = term.length
      best.add(n.concept_id)
    }
  }
  if (best.size === 1) return [...best][0]
  if (own.length === 1) return own[0].concept_id
}

// With no focal term, retain a spanning forest of genuine links instead of
// painting a co-occurrence clique or an empty set. Keep all records for notes.
function among(ids, links, neighbors) {
  const roots = new Map([...ids].map(id => [id,id]))
  const edges = []
  const ranked = links.filter(e => e.source_id !== e.target_id && ids.has(e.source_id) && ids.has(e.target_id))
    .sort((a,b) => PRIORITY[a.origin]-PRIORITY[b.origin])
  for (const edge of ranked) {
    for (const id of [edge.source_id,edge.target_id]) {
      if (!neighbors.has(id)) neighbors.set(id,[])
      neighbors.get(id).push(edge)
    }
    const a=roots.get(edge.source_id), b=roots.get(edge.target_id)
    if (a===b) continue
    edges.push(edge)
    for (const [id,root] of roots) if (root===a) roots.set(id,b)
  }
  return edges
}

export function neighborhood(graph, layer, focus, { limit = 7, onlyLinks, currentOnly } = {}) {
  const byId = new Map(graph.nodes.map(n => [n.concept_id,n]))
  const own = new Set((layer?.concepts || []).map(c => graph.redirect?.get(c.concept_id) || c.concept_id))
  const neighbors = new Map()
  for (const edge of graph.edges) {
    if (edge.source_id !== focus && edge.target_id !== focus) continue
    const id = edge.source_id === focus ? edge.target_id : edge.source_id
    if (id === focus || !byId.has(id) || (currentOnly && !own.has(id))) continue
    if (!neighbors.has(id)) neighbors.set(id, [])
    neighbors.get(id).push(edge)
  }
  for (const list of neighbors.values()) list.sort((a,b) => PRIORITY[a.origin] - PRIORITY[b.origin])
  const nearby = Array.from(neighbors.keys())
  const rank = id => {
    if (byId.get(id).suggestion) return -1
    return (own.has(id) ? 0 : 5) + PRIORITY[neighbors.get(id)[0].origin]
  }
  nearby.sort((a,b) => rank(a) - rank(b))
  const ideas = nearby.filter(id => byId.get(id).suggestion)
  const ids = new Set()
  if (byId.has(focus)) ids.add(focus)
  for (const id of nearby) {
    if (byId.get(id).suggestion && ideas.indexOf(id) > 1) continue
    if (ids.size < limit) ids.add(id)
  }
  // A current mention can be useful without an edge. Never invent one.
  for (const id of onlyLinks && focus ? [] : own) {
    if (ids.size < limit && byId.has(id)) ids.add(id)
  }
  if (!ids.size) {
    for (const n of graph.nodes.slice(0,limit)) ids.add(n.concept_id)
  }
  const nodes = Array.from(ids,id => byId.get(id))
  const edges = focus ? nodes.flatMap(n => neighbors.get(n.concept_id)?.slice(0,1) || [])
    : among(ids,graph.edges,neighbors)
  // A quick response can introduce a higher-priority edge before the first
  // paint. Keep positions in reading order whether or not that happened.
  const slotIds = [...new Set([focus, ...own, ...ids])].filter(id => ids.has(id))
  return { nodes, edges, neighbors, slotIds }
}

export function project(graph, layer, { full, manual, extra = EMPTY, limit, origin, route, refreshingLayer }) {
  const combined = extra.nodes.length ? {
    ...graph, nodes: graph.nodes.concat(extra.nodes), edges: graph.edges.concat(extra.edges),
  } : graph
  const all = origin ? { ...combined, edges:combined.edges.filter(e => e.origin === origin) } : combined
  const focus = route ? null : focusFor(layer, all, manual)
  const local = full ? all : neighborhood(all,layer,focus,{
    limit, onlyLinks:!!origin, currentOnly:refreshingLayer && !manual && !origin,
  })
  return { ...local, all, focus, full, route, origin, transient: !!manual && manual===focus, remaining: all.nodes.length - local.nodes.length }
}
