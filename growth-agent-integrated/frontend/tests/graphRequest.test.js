import test from 'node:test'
import assert from 'node:assert/strict'
import { getGraph, getGlobalGraph, getProjectRouteGraph } from '../src/api/client.js'

test('pass the active read signal through all map scopes and keep a user ID in one parameter', async t => {
  const original = global.fetch
  t.after(() => { global.fetch = original })
  const ctrl = new AbortController()
  const calls = []
  global.fetch = async (url, request) => {
    calls.push({ url, request })
    return { ok:true, json:async () => ({}) }
  }
  await getGraph('s',undefined,ctrl.signal)
  await getGlobalGraph('a & b',ctrl.signal)
  await getProjectRouteGraph('p',4,ctrl.signal)
  assert.deepEqual(calls.map(c => c.url),[
    '/concept/graph','/concept/global?user_id=a%20%26%20b','/learning/projects/p/route/graph?level=4',
  ])
  ctrl.abort()
  for (const { request } of calls) {
    assert.equal(request.signal,ctrl.signal)
    assert.ok(request.signal.aborted)
  }
})
