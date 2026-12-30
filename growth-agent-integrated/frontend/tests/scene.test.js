import test from 'node:test'
import assert from 'node:assert/strict'
import cytoscape from 'cytoscape'
import { grid, reconcile, centerNode, addInFrames, leaveGrid, savedGrid, detailLevel } from '../src/components/graph/scene.js'

const ids = n => Array.from({ length: n }, (_,i) => 'n' + i)
const specs = keys => keys.map(id => ({data:{ id, label:id }}))

test('growth and deletion reuse slots even when the response is shuffled', () => {
  const a = grid(ids(10),379,527)
  const b = grid([...ids(13).reverse().slice(0,-1), 'x'],379,527,a)
  for (const id of ids(10).slice(1)) assert.deepEqual(b.positions.get(id), a.positions.get(id))
  assert.equal(new Set(b.cells.values()).size,13)
})

test('all 200 model positions fit the viewport and are distinct', () => {
  const layout=grid(ids(200),379,527)
  const points = [...layout.positions.values()]
  assert.equal(new Set(points.map(p => p.x + ',' + p.y)).size,200)
  for (const p of points) {
    assert.ok(p.x * layout.zoom > 0 && p.x * layout.zoom < 379)
    assert.ok(p.y * layout.zoom > 0 && p.y * layout.zoom < 527)
  }
})

test('live Cytoscape keeps node identity and dragged positions when edges change', () => {
  const cy=cytoscape({ headless:true })
  const edge=target=>({data:{id:'link',source:'n0',target}})
  reconcile(cy,specs(ids(2)),[edge('n1')],grid(ids(2),379,527),true)
  const keeper=cy.$id('n0')[0]
  keeper.position({x:40,y:85})
  reconcile(cy,specs(ids(3)),[edge('n2')],grid(ids(3),379,527))
  assert.equal(cy.$id('n0')[0],keeper)
  assert.deepEqual(keeper.position(),{x:40,y:85})
  assert.equal(cy.$id('link').target().id(),'n2')
  reconcile(cy,specs(ids(2)),[edge('n2')],grid(ids(2),379,527))
  assert.equal(cy.edges().length,0)
  cy.destroy()
})


test('incremental inserts are cancellable, draw real vertices before links and preserve every ID', t => {
  const handlers = [global.requestAnimationFrame,global.cancelAnimationFrame]
  t.after(() => { [global.requestAnimationFrame,global.cancelAnimationFrame] = handlers })
  const frames = new Map()
  let token = 0
  global.requestAnimationFrame = fn => { frames.set(++token,fn); return token }
  global.cancelAnimationFrame = id => frames.delete(id)
  const cy=cytoscape({headless:true})
  const nodes=specs(ids(200))
  const links=Array.from({length:500},(_,i)=>({data:{
    id:'e'+i,source:'n'+(i%200),target:'n'+((i+1)%200),
  }}))
  let completed=0
  const finish=()=>completed++
  let abort
  const draw=() => reconcile(cy,nodes,links,grid(ids(200),379,457),true,
    items=>{ abort=addInFrames(cy,items,finish) })
  draw()
  assert.ok(cy.nodes().length>0 && cy.nodes().length<200)
  abort()
  assert.equal(frames.size,0)
  assert.equal(completed,0)
  draw()
  while (frames.size) {
    const [id,run]=frames.entries().next().value
    frames.delete(id)
    run()
    for (const edge of cy.edges()) assert.ok(edge.target().length && edge.source().length)
  }
  assert.equal(completed,1)
  assert.equal(cy.nodes().length,200)
  assert.equal(cy.edges().length,500)
  cy.destroy()
})

test('remember the prior camera and copies of user positions only for compatible overviews', () => {
  const cy=cytoscape({headless:true})
  const layout=grid(ids(4),380,440)
  reconcile(cy,specs(ids(4)),[],layout,true)
  cy.scratch('_grid',{key:'reading',layout,width:380,height:440})
  cy.$id('n2').position({x:10,y:21})
  const views=new Map()
  const prior={key:'reading',zoom:1.5,pan:{x:-4,y:-16}}
  leaveGrid(cy,views,prior)
  cy.$id('n2').position({x:30,y:85})
  const saved=views.get('reading')
  assert.equal(savedGrid(saved,ids(4).reverse(),380,440),saved)
  assert.deepEqual(saved.positions.get('n2'),{x:10,y:21})
  assert.deepEqual(saved.pan,prior.pan)
  assert.equal(saved.zoom,prior.zoom)
  assert.equal(savedGrid(saved,ids(4),379,440),null)
  assert.equal(savedGrid(saved,[...ids(3),'unknown'],380,440),null)
  assert.equal(savedGrid(saved,ids(2),380,440),null)
  assert.equal(savedGrid(views.get('global'),ids(4),380,440),null)
  cy.destroy()
})

test('overview centres a singleton and reserves room for two-line labels before zoom', () => {
  const single=grid(['n'],379,457)
  assert.equal(single.positions.get('n').x,189.5)
  assert.ok(Math.abs(single.positions.get('n').y-457/2)<16)
  for (const [w,h] of [[319,275],[379,457],[427,760]]) {
    for (let n=1;n<=200;n++) {
      const layout=grid(ids(n),w,h)
      const unique=new Set(layout.cells.values())
      assert.equal(unique.size,n)
      if (detailLevel(layout.zoom)==='compact') continue
      for (const pos of layout.positions.values()) {
        assert.ok(pos.y>=20 && pos.x>=50)
        assert.ok((pos.y+63)*layout.zoom<=h)
      }
    }
  }
})

test('a caption at the smallest reading scale has at least 11 rendered pixels', () => {
  const font={compact:0,type16:16,type20:20,'':13}
  for(let z=.04;z<2.4;z+=.01) {
    const px=font[detailLevel(z)]*z
    assert.ok(px===0 || px>=11)
  }
})

test('a node-heavy sheet splits work and still adds each ID once in order', () => {
  const queue=[]
  const batches=[]
  const nodes=specs(ids(240))
  const cy={add:items => batches.push(items)}
  const before=globalThis.requestAnimationFrame
  globalThis.requestAnimationFrame=cb => queue.push(cb)
  let completed=0
  try {
    const abort=addInFrames(cy,nodes,() => completed++)
    assert.equal(typeof abort,'function')
    assert.equal(completed,0)
    assert.ok(batches[0].length>0 && batches[0].length<nodes.length/2)
    while (queue.length) queue.shift()()
    assert.equal(completed,1)
    assert.deepEqual(batches.flat(),nodes)
  } finally {
    globalThis.requestAnimationFrame=before
  }
})

test('centering uses the node anchor at the requested zoom regardless of its label', () => {
  const cy = cytoscape({ headless:true, elements:specs(['one']) })
  const n = cy.getElementById('one')
  n.position({x:201,y:345})
  centerNode(cy,n,1.6)
  const {x,y} = n.renderedPosition()
  assert.ok(Math.abs(x-cy.width()/2)<.01 && Math.abs(y-cy.height()/2)<.01)
  centerNode(cy,cy.getElementById('gone'),2)
  assert.equal(cy.zoom(),1.6)
  cy.destroy()
})
