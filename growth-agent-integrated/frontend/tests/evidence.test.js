import test from 'node:test'
import assert from 'node:assert/strict'
import { excerpt, mentionsFor, relationship, connections, directPeers } from '../src/components/graph/evidence.js'

const node = { concept_id:'ab', canonical_name:'C++', aliases:['CPP'] }
const root = { qa_id:'1', answer:'C. C++ 版本是 14.2。没有别的。', concepts:[node] }

test('match literal punctuation and preserve the exact, bounded sentence', () => {
  assert.equal(excerpt(root,node), 'C++ 版本是 14.2。')
  assert.equal(excerpt(root,{...node,suggestion:true}), '')
  assert.equal(excerpt({answer:'CPP。'},node), '')
  assert.equal(excerpt({...root,answer:'cpp，再试一次！'},node), 'cpp，再试一次！')
  assert.equal(excerpt({...root,answer:'XCPP1。'},node), '')
  assert.ok(excerpt({...root,answer:'x'.repeat(200)+' C++ '+'a'.repeat(200)},node).length < 150)
})

test('navigate to the closest existing concept ID in a separate QA', () => {
  const tree = {...root, children:[{...root,qa_id:'2',children:[{...root,qa_id:'3'}]}]}
  assert.equal(mentionsFor(node,tree,['1','2','3'],['1','3'])[0].layer.qa_id,'2')
  assert.equal(mentionsFor(node,root,['1'],['1']).length,0)
  assert.equal(mentionsFor({...node,concept_id:'other'},tree,['1'],[]).length,0)
})

test('retain direction for project relations and distinguish explicitly proposed ideas', () => {
  const seed = {concept_id:'cd',canonical_name:'类'}
  const edge = {source_id:'ab',target_id:'cd',origin:'domain_graph',relation_type:'uses'}
  const graph = {all:{nodes:[node,seed]},neighbors:new Map([['ab',[edge]]])}
  assert.equal(relationship(graph,node),'项目 · C++ uses 类')
  assert.equal(relationship(graph,{...node,suggestion:true,seed:'cd'}),'来自 类')
})

test('a historical click without a verified starting point is labelled as such', () => {
  const other = {concept_id:'cd',canonical_name:'编译器'}
  const edge = {source_id:'ab',target_id:'cd',origin:'user_click',relation_type:'related'}
  const graph = {all:{nodes:[node,other]},neighbors:new Map([['ab',[edge]]])}
  assert.match(relationship(graph,node),/起点未核实/)
  edge.relation_type='follow_up'
  assert.equal(relationship(graph,node),'从C++追问编译器')
})

test('ancestors precede other visited branches and unvisited material, each QA just once', () => {
  const tree = {...root, children:['a','b','c','d'].map(qa_id => ({...root, qa_id}))}
  tree.children[1].concepts = [{concept_id:'other'}]
  const matches = mentionsFor(node,tree,['1','d'],['c','1','c','b','d'])
  assert.deepEqual(matches.map(m => m.layer.qa_id), ['1','c','a'])
  assert.deepEqual(matches.map(m => m.depth), [1,2,2])
  assert.deepEqual(mentionsFor({...node,suggestion:true},tree,['1','d'],[]), [])
})

test('show parallel sources even when the reading map uses a single stroke', () => {
  const peer = {concept_id:'cd',canonical_name:'类'}
  const edge = {source_id:'ab',target_id:'cd',origin:'co_occurrence'}
  const links = [edge,edge,{...edge,origin:'user_click'}]
  const graph = {all:{nodes:[node,peer]},neighbors:new Map([['cd',links]]),edges:[edge]}
  assert.deepEqual(connections(graph,peer),['与C++共现','下钻记录 · 旧起点未核实'])
})

test('direct peers honor direction and parallel sources without counting loops or missing endpoints', () => {
  const peer = {concept_id:'cd',canonical_name:'类'}
  const edge = {source_id:'ab',target_id:'cd',origin:'co_occurrence'}
  const graph = {nodes:[node,peer],edges:[
    edge,edge,{...edge,target_id:'ab'},{...edge,target_id:'missing'},
    {...edge,origin:'domain_graph',relation_type:'uses'},
    {...edge,origin:'user_click',relation_type:'follow_up'},
  ]}
  assert.deepEqual(directPeers(graph,node),[{...peer,links:['共现','项目 → uses','从当前词追问']}])
  assert.deepEqual(directPeers(graph,peer),[{...node,links:['共现','项目 ← uses','由这个词追问到当前词']}])
  assert.deepEqual(directPeers(graph,null),[])
})
