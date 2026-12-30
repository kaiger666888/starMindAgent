import { test } from 'node:test'
import assert from 'node:assert/strict'
import { moveCursor } from '../src/components/graph/cursor.js'

const points = [
  {id:'center',x:100,y:100},{id:'east',x:170,y:105},{id:'north',x:110,y:15},
  {id:'bottom',x:111,y:200},{id:'west',x:15,y:90},
]

test('nearest points in screen direction and no wrap at a spatial boundary', () => {
  for (const [key,next] of Object.entries({Right:'east',Up:'north',Down:'bottom',Left:'west'})) {
    assert.equal(moveCursor(points,'center','Arrow'+key),next)
  }
  assert.equal(moveCursor(points,'north','ArrowUp'),'north')
  assert.equal(moveCursor([],null,'Home'),null)
})

test('linear controls can visit an arbitrary layout including overlaps', () => {
  const same = points.map(p=>({...p,x:0,y:0}))
  let current = moveCursor(same,'missing','Home')
  assert.equal(current,'center')
  const visited = new Set()
  for (let i=0;i<same.length;i++) {
    visited.add(current)
    current = moveCursor(same,current,'PageDown')
  }
  assert.equal(visited.size,points.length)
  assert.equal(current,'center')
  assert.equal(moveCursor(same,current,'PageUp'),moveCursor(same,current,'End'))
})
