import assert from 'node:assert/strict'
import test from 'node:test'
import { project, focusFor } from '../src/components/graph/project.js'
import { localLayout, bendFor, routeLayout } from '../src/components/graph/localLayout.js'

const nodes=Array.from({length:22},(_,i)=>({concept_id:'v'+i,canonical_name:'词汇'+i}))
const edges=nodes.map(n=>({origin:'co_occurrence',source_id:'v0',target_id:n.concept_id}))
const graph={ nodes, edges }
const layer={question:'词汇0 如何表示？',concepts:nodes.slice(0,4)}

test('focus is supported by the question or a user gesture', () => {
  assert.equal(focusFor(layer,graph),'v0')
  assert.equal(focusFor(layer,graph,'v2'),'v2')
  assert.equal(focusFor({...layer,question:'通用问题'},graph),undefined)
})

test('one edge per visible neighbour, click outranks co-occurrence, no self links', () => {
  const click={source_id:'v1',target_id:'v0',origin:'user_click'}
  const s=project({nodes,edges:[...edges,click]},layer,{})
  assert.equal(s.nodes.length,7)
  assert.equal(s.edges.length,6)
  assert.equal(s.neighbors.get('v1').length,2)
  assert.ok(s.edges.includes(click))
  assert.ok(s.edges.every(e=>e.source_id!==e.target_id))
  assert.equal(s.remaining,15)
})

test('inserting an idea and refocusing do not displace the shared slots', () => {
  const ids=nodes.slice(0,6).map(n=>n.concept_id)
  const first=localLayout(ids,379,433)
  const next=localLayout([...ids.reverse(),'new'],379,433,first)
  for (const id of ids) assert.deepEqual(first.positions.get(id),next.positions.get(id))
  assert.equal(new Set(next.cells.values()).size,7)
  assert.ok(Number.isFinite(bendFor(edges[1],next.positions)))
})


test('filtering affects only the local view, the complete dictionary can still be searched', () => {
  const edge = {source_id:'v0',target_id:'v2',origin:'domain_graph',relation_type:'uses'}
  const view = project({nodes,edges:[...edges,edge]},layer,{origin:'domain_graph'})
  assert.deepEqual(view.nodes,[nodes[0],nodes[2]])
  assert.deepEqual(view.edges,[edge])
  assert.equal(view.all.nodes.length,nodes.length)
  const full = project({nodes,edges:[...edges,edge]},layer,{full:true,origin:'domain_graph'})
  assert.equal(full.nodes.length,nodes.length)
  assert.deepEqual(full.edges,[edge])
})

test('a short route flows by level tags and retains the source order in data', () => {
  const levels = [3,1,2].map((i,k)=>({...nodes[k],level_tags:[i]}))
  const {positions} = routeLayout(levels,379,480)
  const ys = levels.map(n=>positions.get(n.concept_id).y)
  assert.ok(ys[1]<ys[2] && ys[2]<ys[0])
  assert.ok(Math.min(...ys)>45 && Math.max(...ys)<430)
  assert.equal(levels[0].level_tags[0],3)
})


test('short layouts reserve room for a two-line caption and keep seven distinct bodies', () => {
  const ids = nodes.slice(0,7).map(n=>n.concept_id)
  for (const height of [266,272,330,433,510]) {
    const { positions } = localLayout(ids,319,height)
    const points = [...positions.values()]
    for (const pt of points) {
      assert.ok(pt.y+70 < height && pt.y>=26)
      assert.ok(pt.x>=53 && pt.x<319-53)
      for (const other of points) {
        if (pt!==other) assert.ok(Math.hypot(pt.x-other.x,pt.y-other.y)>56)
      }
    }
  }
})

test('fast and slow hydration start with the same keyboard neighbourhood', () => {
  const click = {source_id:'v3',target_id:'v0',origin:'user_click'}
  const fast = project({nodes,edges:[...edges,click]}, layer, {})
  const slow = project({nodes,edges:[]}, layer, {})
  assert.equal(fast.nodes[1].concept_id,'v3')
  assert.deepEqual(fast.slotIds.slice(0,4),slow.slotIds.slice(0,4))
  assert.equal(new Set(fast.slotIds).size,fast.nodes.length)
})

test('focus accepts a distinct alias without matching part of an unrelated word', () => {
  const nodes=[{concept_id:'a',canonical_name:'点积',aliases:['dot','共同']},
    {concept_id:'b',canonical_name:'注意力',aliases:['共同']}]
  const focus = question => focusFor({question,concepts:nodes},{nodes})
  assert.equal(focus('Read DOT products'),'a')
  assert.equal(focus('dotted'),undefined)
  assert.equal(focus('a dotted dot'),'a')
  assert.equal(focus('共同'),undefined)
  assert.equal(focus('点积与注意力'),'b')
})

test('an untitled layer keeps actual connections and isolated words without inventing a focus', () => {
  const actual = [
    ...edges.slice(0,3),
    {source_id:'v2',target_id:'v1',origin:'user_click'},
    {source_id:'v1',target_id:'absent',origin:'user_click'},
  ]
  const view=project({nodes,edges:actual},{...layer,question:'课堂笔记'}, {})
  assert.equal(view.focus,undefined)
  assert.equal(view.nodes.length,4)
  assert.equal(view.edges.length,2)
  assert.equal(view.edges[0],actual[3])
  assert.ok(view.edges.every(e=>actual.includes(e)))
  assert.equal(view.neighbors.has('v3'),false)
  assert.equal(view.neighbors.get('v1').length,2)
})

test('a slow layer refresh cannot crowd out the answer with stale neighbours', () => {
  const cached = {nodes, edges:edges.filter(e => e.target_id !== 'v2')}
  const pending = project(cached, layer, {refreshingLayer:true})
  assert.deepEqual(pending.slotIds, layer.concepts.map(n => n.concept_id))
  assert.equal(pending.edges.length,2)
  assert.equal(pending.all.nodes.length,nodes.length)
  assert.equal(project(cached, layer, {refreshingLayer:true, full:true}).nodes.length,nodes.length)
  assert.equal(project(graph, layer, {}).nodes.length,7)
})
