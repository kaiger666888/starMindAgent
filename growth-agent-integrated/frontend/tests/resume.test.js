import test from 'node:test'
import assert from 'node:assert/strict'
import { resumeSession } from '../src/api/client.js'
import { getCurrentLayer, popToLayer, restoreSession, takeRestoredGraph } from '../src/store/qaStore.js'

test('session restore preserves explicit comprehension independently of exploration frequency', async t => {
  const real = global.fetch
  t.after(() => { global.fetch = real })
  global.fetch = async url => ({
    ok:true, json:async () => url.includes('/concept/graph') ? {nodes:[
      {concept_id:'a',canonical_name:'A',understood:false,explore_count:27},
      {concept_id:'b',canonical_name:'B',understood:true,explore_count:0},
    ]} : {session_id:'s',steps:[]},
  })
  const {conceptsById} = await resumeSession('s')
  assert.equal(conceptsById.a.understood,false)
  assert.equal(conceptsById.b.understood,true)
})

test('keep a material root at depth zero and consume its snapshot only for the initial restored path', () => {
  const step = {qa_id:'q', depth:0, material_id:'m', extracted_concept_ids:['a','a',null,'toString']}
  const graph = {session_id:'s', nodes:[{concept_id:'a'}], edges:[]}
  const names = {a:graph.nodes[0]}
  assert.ok(restoreSession('s',[step],names,graph))
  assert.equal(getCurrentLayer().depth,0)
  assert.equal(getCurrentLayer().material_id,'m')
  assert.deepEqual(getCurrentLayer().concepts,graph.nodes)
  assert.equal(takeRestoredGraph('s'),graph)
  assert.equal(takeRestoredGraph('s'),undefined)
  const child = {qa_id:'c',parent_qa_id:'q',extracted_concept_ids:1}
  assert.ok(restoreSession('s',[step,child],names,graph))
  assert.deepEqual(getCurrentLayer().concepts,[])
  popToLayer('q')
  assert.equal(takeRestoredGraph('s'),undefined)
  assert.ok(restoreSession('other',[step],names,graph))
  assert.equal(takeRestoredGraph('other'),undefined)
})

test('do not assign aliases from a response for a different session, or suppress a retry on failure', async t => {
  const real = global.fetch
  t.after(() => {global.fetch=real})
  const wrong = {session_id:'different',nodes:[{concept_id:'wrong'}],edges:[]}
  for (const response of [wrong,null]) {
    global.fetch = async url => ({ok:!!response || url.includes('/memory/'),
      json:async () => url.includes('/memory/') ? {session_id:'s',steps:[]} : response})
    const result = await resumeSession('s')
    assert.equal(result.graph,null)
    assert.deepEqual(Object.keys(result.conceptsById),[])
  }
  await assert.rejects(resumeSession('other'),/不匹配/)
})
