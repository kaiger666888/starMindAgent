// Slots are fractions of the usable sheet. The last two are spare lower
// corners, so expanding a five-neighbour view needn't move the first five.
const SLOTS = [
  [.50,.45], [.235,.13], [.765,.13], [.835,.54], [.165,.54],
  [.50,.825], [.18,.83], [.82,.83],
]

export function localLayout(ids, width, height, previous) {
  const cells = new Map()
  const occupied = new Set()
  for (const id of ids) {
    const index = previous?.cells.get(id)
    if (index === undefined) continue
    cells.set(id,index)
    occupied.add(index)
  }
  const order = ids.length === 7 ? [0,1,2,3,4,6,7,5] : [0,1,2,3,4,5,6,7]
  for (const id of ids) {
    if (cells.has(id)) continue
    const next = order.find(i => !occupied.has(i))
    cells.set(id,next)
    occupied.add(next)
  }
  const positions = new Map()
  for (const [id,i] of cells) {
    const [x,y]=SLOTS[i]
    // Reserve room for two lines of the largest caption, including a focus
    // halo. Compress the gap between rows before touching the reader's font.
    const last = height - 71
    // Stagger the middle side nodes a little on shorter sheets to leave
    // a channel between their captions and a wide focal caption.
    const side = y > .2 && y < .8 && x !== .5
    const top = y < .2 ? 27 : side ? 100 : 24
    const rowBottom = y > .8 ? last : y > .2 ? last - (side ? 100 : 83) : last - 166
    const px = Math.min(width-54,Math.max(54, width*x))
    positions.set(id,{ x:Math.round(px), y:Math.round(Math.max(top,Math.min(Math.max(53,height*y),rowBottom))) })
  }
  return { positions, cells, zoom: 1 }
}

// Try a handful of quadratic curves. Prefer a short arc that clears both
// endpoint captions and the bodies of the other visible concepts.
export function bendFor(edge, positions, width = Infinity, height = Infinity) {
  const a=positions.get(edge.source_id)
  const b=positions.get(edge.target_id)
  const dx=b.x-a.x, dy=b.y-a.y
  const len=Math.hypot(dx,dy) || 1
  const sign=dx>0 ? 1 : -1
  let best=0, cost=Infinity
  for (const d of [-18,18,-56,56,-96,96,-132,132]) {
    let score=Math.abs(d)/12
    for (let i=1;i<20;i++) {
      const t=i/20, bend=2*t*(1-t)*d*sign/len
      const x=a.x+t*dx-bend*dy, y=a.y+t*dy+bend*dx
      if (x < 12 || x > width-12 || y < 12 || y > height-12) score+=30
      for (const p of positions.values()) {
        if (Math.abs(x-p.x)<42 && y>p.y+18 && y<p.y+45) score+=9
        if (p!==a && p!==b && Math.hypot(x-p.x,y-p.y)<24) score+=20
      }
    }
    if (score<cost) {
      best=d*sign
      cost=score
    }
    if (cost<=1.5) break
  }
  return best
}

// Small routes follow their level order, with enough height for an outside
// caption. The actual route edges are never inferred from this ordering.
export function routeLayout(nodes,width,height) {
  const firstTag = node => Math.min(...(node.level_tags || []),Infinity)
  const ordered = [...nodes].sort((a,b) => firstTag(a)-firstTag(b))
  const count = ordered.length
  const positions = new Map()
  const spacing = Math.min(136,(height-90)/Math.max(1,count-1))
  for (const [i,n] of ordered.entries()) {
    const x = count === 1 ? .5 : (i % 2 ? .694 : .306)
    positions.set(n.concept_id, { x:Math.round(width*x), y:Math.round(height*.5-11+(i-(count-1)*.5)*spacing) })
  }
  return { zoom:1, positions }
}

// Give small local circles a 46px pointer target even along a link. Cytoscape
// already resolves taps on the label or the actual node itself.
export function nearNode(cy, pointer) {
  let best, distance = 23
  for (const node of cy.nodes()) {
    const p = node.renderedPosition()
    const d = Math.hypot(p.x-pointer.x,p.y-pointer.y)
    if (d <= distance) {
      best = node.id()
      distance = d
    }
  }
  return best
}
