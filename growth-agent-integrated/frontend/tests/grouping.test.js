import test from 'node:test'
import assert from 'node:assert/strict'
import { groupedGraph, changeGroups, pairTitles } from '../src/components/graph/grouping.js'
import { project } from '../src/components/graph/project.js'
import { findHits, searchIndex } from '../src/components/graph/search.js'
import { excerpt, mentionsFor } from '../src/components/graph/evidence.js'
import { changeGraphGroup } from '../src/api/client.js'

const nodes = [
  {concept_id:'a',canonical_name:'A',understood:true,aliases:['one']},
  {concept_id:'b',canonical_name:'B',aliases:['two']},
  {concept_id:'c',canonical_name:'C'},
]
const link = (a,b,i) => ({source_id:a,target_id:b,origin:'co_occurrence',edge_id:String(i)})
const graph = { nodes,edges:[link('a','b',1),link('a','c',2),link('c','b',3)],display_merges:[] }
const pair = { merge_id:'pair',survivor_id:'a',absorbed_id:'b' }

test('collapse only the view. Redirect mentions, aliases and common undirected links. Keep the source intact', () => {
  const copy = structuredClone(graph)
  const saved = changeGroups(graph,pair,false)
  const view = groupedGraph(saved)
  assert.deepEqual(view.nodes.map(n => n.concept_id),['a','c'])
  assert.equal(view.nodes[0].understood,true)
  assert.deepEqual(view.edges,[graph.edges[1]])
  const index = searchIndex(view.nodes)
  assert.deepEqual(findHits(index,'two'),[view.nodes[0]])
  const old = {qa_id:'1',sourceConceptId:'b',concepts:[nodes[1]],answer:'B 是别名。'}
  assert.equal(project(view,old,{}).focus,'a')
  assert.equal(mentionsFor(view.nodes[0],old,['1','2'],[])[0].layer,old)
  assert.equal(excerpt(old,view.nodes[0]),old.answer)
  assert.deepEqual(changeGroups(saved,pair,true),copy)
  assert.deepEqual(graph,copy)
})

test('never send a destructive fallback. Reject a missing or reversed acknowledgement', async t => {
  const real = global.fetch
  t.after(() => { global.fetch=real })
  const calls = []
  global.fetch = async (url,req) => {
    calls.push({url,method:req.method})
    return {ok:true,json:async()=>({...pair,survivor_id:'b',absorbed_id:'a'})}
  }
  await assert.rejects(changeGraphGroup('sid',pair))
  await assert.rejects(changeGraphGroup('',pair))
  assert.deepEqual(calls,[{method:'PUT', url:'/concept/merge?session_id=sid'}])
})

test('a confirmed merge or undo can be applied to either a fresh or stale read once', () => {
  const merged = changeGroups(graph,pair,false)
  assert.deepEqual(changeGroups(merged,pair,false),merged)
  assert.deepEqual(changeGroups(merged,pair,true),graph)
  assert.deepEqual(changeGroups(graph,pair,true),graph)
})

test('a delayed undo acknowledgement for a different pair is not success', async t => {
  const real=global.fetch
  t.after(()=>{ global.fetch=real })
  global.fetch=async () => ({ok:true,json:async()=>({ok:true,merge_id:'other'})})
  await assert.rejects(changeGraphGroup('sid',pair,true))
})

test('retain domain or distinguishing alias in both confirmation directions and undo', () => {
  const a = {concept_id:'a12345',canonical_name:'缓存',domain_tag:'推理',aliases:['A']}
  const b = {concept_id:'b12345',canonical_name:'缓存',domain_tag:'硬件',aliases:['B']}
  assert.deepEqual(pairTitles(a,b),['缓存 · 推理','缓存 · 硬件'])
  assert.deepEqual(pairTitles(b,a),['缓存 · 硬件','缓存 · 推理'])
  const g = groupedGraph({nodes:[a,b],edges:[],
    display_merges:[{merge_id:'id',survivor_id:a.concept_id,absorbed_id:b.concept_id}]})
  const {first,second}=g.display_merges[0]
  assert.deepEqual([first,second],pairTitles(a,b))
  assert.deepEqual(pairTitles(a,{...b,domain_tag:a.domain_tag}),['缓存 · A','缓存 · B'])
  const [one,two]=pairTitles(a,{...a,concept_id:b.concept_id})
  assert.notEqual(one,two)
})
