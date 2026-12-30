import { keyOf } from './model.js'
import { neighborhood } from './project.js'

export function searchIndex(nodes) {
  return nodes.map(node => ({
    node,
    name: keyOf(node.canonical_name),
    aliases: [...new Set((node.aliases || []).map(keyOf).filter(Boolean))],
  }))
}

// One result per concept. Exact names precede aliases, then prefixes and infix
// matches. Within a rank preserve the source order so Enter is predictable.
export function findHits(index, query) {
  const key = keyOf(query)
  if (!key) return []
  const groups = [[],[],[],[]]
  for (const { node,name,aliases } of index) {
    if (name === key) groups[0].push(node)
    else if (aliases.includes(key)) groups[1].push(node)
    else if (name.startsWith(key) || aliases.some(a => a.startsWith(key))) groups[2].push(node)
    else if (name.includes(key) || aliases.some(a => a.includes(key))) groups[3].push(node)
  }
  return groups.flat()
}

export function advance(index, count, delta) {
  return count ? ((index + delta) % count + count) % count : 0
}

export function reveal(scene, layer, id) {
  if (!id || scene.full || scene.nodes.some(n => n.concept_id === id)) return scene
  const local = neighborhood(scene.all,layer,id,{ onlyLinks:!!scene.origin })
  return { ...scene, ...local, focus: id, transient: true, remaining: scene.all.nodes.length - local.nodes.length }
}

export function byTopic(nodes) {
  const groups = new Map()
  for (const n of nodes) {
    const tag = typeof n.domain_tag === 'string' && n.domain_tag.trim() || '未标领域'
    if (!groups.has(tag)) groups.set(tag,[])
    groups.get(tag).push(n)
  }
  return [...groups]
}
