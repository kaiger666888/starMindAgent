// Route the small reading fan only. Work in Cytoscape's model coordinates
// so the arcs and their label obstacles use the same text metrics.
const STEPS = 24

function endpoint(p, c) {
  const k = p.radius / Math.hypot(c.x-p.x, c.y-p.y)
  return { x:p.x+(c.x-p.x)*k, y:p.y+(c.y-p.y)*k }
}

function sample(a, b, c, nodes, width, height) {
  const start = endpoint(a,c)
  const end = endpoint(b,c)
  const path = []
  let penalty = 0
  for (let i=0; i<=STEPS; i++) {
    const t = i/STEPS, s = 1-t
    const x = s*s*start.x+2*s*t*c.x+t*t*end.x
    const y = s*s*start.y+2*s*t*c.y+t*t*end.y
    path.push({x,y})
    if (x<5 || x>width-5 || y<5 || y>height-5) penalty += 2000
    for (const n of nodes) {
      if (n!==a && n!==b && (x-n.x)**2+(y-n.y)**2 < (n.radius+6)**2) penalty += 1000
      const r = n.label
      if (x>r.x1-3 && x<r.x2+3 && y>r.y1-3 && y<r.y2+3) penalty += 300
    }
  }
  return { path, penalty }
}

function turn(a,b,c) {
  return (b.x-a.x)*(c.y-a.y)-(b.y-a.y)*(c.x-a.x)
}

function conflict(p, q) {
  for (let i=1; i<p.length; i++) {
    const a=p[i-1], b=p[i]
    for (let j=1; j<q.length; j++) {
      const c=q[j-1], d=q[j]
      if (turn(a,b,c)*turn(a,b,d)<0 && turn(c,d,a)*turn(c,d,b)<0) return 160
    }
  }
  // Keep different spokes discernible where they leave the same circle.
  for (const i of [0,STEPS]) {
    for (const j of [0,STEPS]) {
      const gap = (p[i].x-q[j].x)**2+(p[i].y-q[j].y)**2
      if (gap < 64) return (64-gap)/3
    }
  }
  return 0
}

// Candidate order is independent of node geometry. Try short, gently bent
// arcs first, and defer computing paths whose minimum cost already exceeds
// that of a valid result. Keep samples only for this small layout pass.
const candidates = []
for (const weight of [.5,.22,.78,.05,.95,0,1]) {
  for (const d of [16,38,54,70,94,130,176,230]) {
    const cost = d/10 + Math.abs(weight-.5)*9
    for (const bend of [d,-d]) candidates.push({weight,bend,cost})
  }
}
candidates.sort((a,b) => a.cost-b.cost)

function options(a,b,nodes,width,height) {
  const dx=b.x-a.x, dy=b.y-a.y
  const length=Math.hypot(dx,dy) || 1
  const cache = []
  return function choose(others, index) {
    let best = Infinity, chosen
    for (let i=0; i<candidates.length; i++) {
      const {weight,bend,cost} = candidates[i]
      if (cost>=best) break
      if (!cache[i]) {
        // Control points within a node would leave the arc without an
        // endpoint. Also reserve room for the reader's selection ring.
        if (Math.hypot(bend,length*weight) < a.radius+5 ||
            Math.hypot(bend,length*(1-weight)) < b.radius+5) continue
        const c = { x:a.x+dx*weight-dy*bend/length, y:a.y+dy*weight+dx*bend/length }
        cache[i] = sample(a,b,c,nodes,width,height)
      }
      const {path,penalty} = cache[i]
      let score = cost+penalty
      for (let j=0; j<others.length && score<best; j++) {
        if (j!==index && others[j]) score += conflict(path,others[j].path)
      }
      if (score<best) {
        best = score
        chosen = {bend,weight,path,cost:score}
      }
    }
    return chosen
  }
}

export function planArcs(nodes,links,width,height) {
  const points = new Map(nodes.map(n => [n.id,n]))
  const sets = links.map(({source,target},index) => {
    const choose = options(points.get(source),points.get(target),nodes,width,height)
    return {index,choose,initial:choose([],index)}
  })
  // Spokes that already need a detour get to pick first.
  sets.sort((a,b) => b.initial.cost-a.initial.cost)
  const paths = []
  for (let pass=0; pass<2; pass++) {
    for (const {index,choose,initial} of sets) {
      paths[index] = paths.length ? choose(paths,index) : initial
    }
  }
  return paths.map(({bend,weight}) => ({bend,weight}))
}

export function drawArcs(cy) {
  const edges = cy.edges()
  if (!edges.length) return
  // Fan out below a top-row hub. Move only its caption, and only when
  // there is space above the circle for every line of the label.
  const focus = cy.nodes('.focus')
  const box = { includeNodes:false, includeEdges:false, includeLabels:true,
    includeOverlays:false, includeUnderlays:false, useCache:false }
  if (focus.length && focus.position('y') < cy.height()*.25) {
    focus.removeClass('north')
    const y = focus.position('y')
    focus.toggleClass('north', y >= focus.boundingBox(box).y2-y+3)
  }
  const nodes = cy.nodes().map(n => ({
    id:n.id(), ...n.position(), radius:n.outerWidth()/2,
    label:n.boundingBox(box),
  }))
  const paths = planArcs(nodes,edges.map(e=>e.data()),cy.width(),cy.height())
  cy.batch(() => {
    edges.forEach((edge,i) => edge.data(paths[i]).addClass('spoke'))
  })
}
