import assert from 'node:assert/strict'
import test from 'node:test'
import { planArcs } from '../src/components/graph/arcs.js'
import { localLayout } from '../src/components/graph/localLayout.js'

test('fan paths are deterministic with valid perimeter endpoints, even at extreme aspect ratios', () => {
  const ids = ['a','b','c','d','e','f','g']
  for (const [width,height] of [[289,266],[319,290],[379,433],[389,527],[380,713],[490,890]]) {
    const { positions } = localLayout(ids,width,height)
    for (const focus of ['a','b']) {
      const nodes = ids.map(id => {
        const {x,y} = positions.get(id)
        const radius = id===focus ? 19 : 14
        return { id,x,y,radius, label:{x1:x-45,y1:y+radius+3,x2:x+45,y2:y+radius+43} }
      })
      const links = ids.filter(id=>id!==focus).map((id,i) => i%2
        ? {source:id,target:focus} : {source:focus,target:id})
      const plan = planArcs(nodes,links,width,height)
      assert.deepEqual(planArcs(nodes,links,width,height),plan)
      assert.equal(plan.length,links.length)
      for (const [i,{source,target}] of links.entries()) {
        const {bend,weight} = plan[i]
        const a = nodes.find(n=>n.id===source), b = nodes.find(n=>n.id===target)
        const length = Math.hypot(b.x-a.x,b.y-a.y)
        assert.ok(weight>=0 && weight<=1 && Number.isFinite(bend))
        assert.ok(Math.hypot(length*weight,bend)>a.radius+3)
        assert.ok(Math.hypot(length*(1-weight),bend)>b.radius+3)
      }
    }
  }
})
