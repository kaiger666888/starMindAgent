import test from 'node:test'
import assert from 'node:assert/strict'
import { searchIndex, findHits, advance, reveal, byTopic } from '../src/components/graph/search.js'
import { project } from '../src/components/graph/project.js'

const nodes = [
  { concept_id:'a', canonical_name:'不重复的名字', aliases:['café','CAFÉ','其他'] },
  { concept_id:'b', canonical_name:'Café List' },
  { concept_id:'c', canonical_name:'café', aliases:['咖啡'] },
  { concept_id:'h', canonical_name:'其他信息', aliases:['饮用 café'] },
]
const index = searchIndex(nodes)

test('exact matches before aliases before prefix before anywhere. Normalize without duplicates', () => {
  assert.deepEqual(findHits(index,'  ＣＡＦé  '), [nodes[2], nodes[0], nodes[1], nodes[3]])
  assert.deepEqual(findHits(index,'咖啡'), [nodes[2]])
  assert.deepEqual(findHits(index,'其他'), [nodes[0],nodes[3]])
  assert.deepEqual(findHits(index,' '), [])
  assert.deepEqual(findHits(index,'abc'), [])
})

test('circular cursor handles backwards and updated search counts', () => {
  assert.equal(advance(2,3,1),0)
  assert.equal(advance(0,3,-1),2)
  assert.equal(advance(1,0,1),0)
  assert.equal(advance(12,2,0),0)
})

test('hidden search can temporarily reveal a remote point without changing the source projection', () => {
  const layer = { sourceConceptId:'a', concepts:[nodes[0]] }
  const scene = project({nodes, edges:[]}, layer, {})
  assert.equal(reveal(scene,layer,'a'),scene)
  const remote = reveal(scene,layer,'h')
  assert.equal(remote.focus,'h')
  assert.equal(remote.transient,true)
  assert.equal(remote.nodes[0],nodes[3])
  assert.deepEqual(remote.edges,[])
  assert.deepEqual(scene.nodes,[nodes[0]])
  assert.equal(reveal(scene,layer,null),scene)
})

test('topic results retain the real domain, including omitted tags', () => {
  const words = [
    {concept_id:'a',canonical_name:'词甲',aliases:['共同'],domain_tag:'几何'},
    {concept_id:'b',canonical_name:'词乙',aliases:['共同'],domain_tag:' '},
    {concept_id:'c',canonical_name:'词丙',aliases:['共同'],domain_tag:'几何'},
  ]
  assert.deepEqual(byTopic(findHits(searchIndex(words),'共同')),[
    ['几何',[words[0],words[2]]],['未标领域',[words[1]]],
  ])
})
