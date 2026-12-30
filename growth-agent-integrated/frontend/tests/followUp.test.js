import test from 'node:test'
import assert from 'node:assert/strict'
import { askChild, subscribeChild } from '../src/store/followUp.js'
import { getState, setRoot, setActiveSession, clearInflight, getCurrentLayer } from '../src/store/qaStore.js'

function start(parent='p',sid='s') {
  setActiveSession(sid)
  setRoot({ qa_id:parent })
  clearInflight()
}
function fixtures(t) {
  const calls = []
  class Stream {
    constructor(url) { this.url=url; calls.push(this) }
    event(data) { this.onmessage({data:JSON.stringify(data)}) }
    close() { this.closed=true }
  }
  const prev = { fetch:global.fetch, EventSource:global.EventSource }
  t.after(() => Object.assign(global,prev))
  global.EventSource = Stream
  global.fetch = async (url,req) => {
    calls.push({url,body:JSON.parse(req.body)})
    return {ok:true,json:async()=>({qa_id:'child',session_id:'s',parent_qa_id:'p'})}
  }
  start()
  return calls
}

test('one confirmation, one request, one stream, including the selected context', async t => {
  const calls = fixtures(t)
  const first = askChild('p','  为什么  ',{sourceConceptId:'n',selection:'原文'})
  await assert.rejects(askChild('p','为什么'))
  assert.equal(await first,'child')
  assert.equal(calls.length,2)
  assert.deepEqual(calls[0].body,{concept_id:'n',question:'为什么',mode:'ask',selection:'原文'})
  assert.equal(calls[1].url,'/qa/child/stream')
  assert.equal(getCurrentLayer().sourceConceptId,'n')
  calls[1].event({type:'answer_delta',text:'举例'})
  calls[1].event({type:'done'})
  assert.ok(calls[1].closed)
  assert.equal(getCurrentLayer().answer,'举例')
  assert.equal(getState().inflight,null)
})

test('late confirmation cannot spawn a stream under another parent', async t => {
  const calls = fixtures(t)
  const stale = askChild('p','为什么')
  start('other','two')
  assert.equal(await stale,undefined)
  assert.equal(calls.length,1)
  assert.equal(getCurrentLayer().qa_id,'other')
  await assert.rejects(askChild('p','为什么'))
  await assert.rejects(askChild('other','    '))
  assert.equal(calls.length,1)
})

test('network interruption does not automatically regenerate or unlock somebody else', t => {
  const calls = fixtures(t)
  const stream = subscribeChild('p')
  setRoot({qa_id:'new'})
  stream.onerror()
  assert.ok(stream.closed)
  assert.equal(calls.length,1)
  assert.equal(getState().inflight,'new')
})
