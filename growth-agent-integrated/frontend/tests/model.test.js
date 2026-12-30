import test from 'node:test'
import assert from 'node:assert/strict'
import { includeLayer, suggestionsFor, elements, EMPTY } from '../src/components/graph/model.js'

const graph = {
  nodes: [
    { concept_id: 'a', canonical_name: '向量', aliases: ['V', '重名'] },
    { concept_id: 'b', canonical_name: '点积', aliases: ['dot', '重名'] },
  ], edges: [],
}
const suggestion = (seed, name) => ({ seed, related: [{ name, reason: '真实依据' }] })

test('layer-only concepts survive without inventing links or leaking temporary candidates', () => {
  const updated = includeLayer(graph,[{name:'新词',concept_id:'c'}, {name:'新词',concept_id:'c'}, {candidate:true}])
  assert.equal(updated.nodes.length,3)
  assert.equal(updated.nodes[2].canonical_name,'新词')
  assert.equal(updated.edges.length,0)
  assert.equal(graph.nodes.length,2)
  assert.equal(includeLayer(graph,graph.nodes),graph)
})

test('suggestions require the same session and exactly one seed', () => {
  const response={session_id:'s',extensions:[suggestion('向量','投影'),suggestion('v',' 投影 '),
    suggestion('重名','夹角'),suggestion('未知','无效'),suggestion('向量','DOT')]}
  const part=suggestionsFor(graph,response,'s')
  assert.equal(suggestionsFor(graph,response,'t'),EMPTY)
  assert.deepEqual(part.unlinked,['夹角','无效'])
  assert.equal(part.nodes.length,1)
  assert.equal(part.edges.length,1)
  assert.equal(part.edges[0].source_id,'a')
  assert.equal(part.edges[0].target_id,part.nodes[0].concept_id)
  assert.equal(elements(part).nodes[0].data.reason,'真实依据')
})

test('two seeds may explain the same phrase without an ID collision', () => {
  const response={session_id:'s',extensions:[suggestion('v','投影'),suggestion('dot','投影')]}
  const part=suggestionsFor(graph,response,'s')
  assert.equal(new Set(part.nodes.map(n=>n.concept_id)).size,2)
  assert.deepEqual(part.edges.map(e=>e.source_id),['a','b'])
})

test('returned seed ID and name must agree, and a chosen seed scopes legacy responses too', () => {
  const response={session_id:'s',extensions:[
    { ...suggestion('向量','投影'),seed_id:'b' },
    { ...suggestion('重名','夹角'),seed_id:'a' },
    { ...suggestion('向量','误连'),seed_id:'stale' },
    suggestion('dot','点乘'), null, {related:[{}]},
  ]}
  const part=suggestionsFor(graph,response,'s','a')
  assert.deepEqual(part.nodes.map(n=>n.canonical_name),['夹角'])
  assert.deepEqual(part.unlinked,['投影','误连','点乘'])
  assert.equal(suggestionsFor(graph,{session_id:'s',extensions:{}},'s'),EMPTY)
})
