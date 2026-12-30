// Coordinates are in model space. Slots are independent of response ordering.
export function grid(ids, width, height, previous = null) {
  const count = ids.length
  // A few terms belong in the centre. Keep a fixed bank of five rows for
  // 10–15 terms so a new answer can fill gaps without displacing old points.
  const capacity = count > 9 && count <= 15 ? 15 : Math.max(1,count)
  let columns = capacity === 4 ? 2 : Math.min(3,capacity)
  const scale = c => Math.min(width/(c*106), height/(Math.ceil(capacity/c)*86))
  if (capacity > 15) {
    // Nearest whole number either side of the ideal aspect ratio.
    const lower = Math.max(1,Math.floor(Math.sqrt(capacity*width*86/(height*106))))
    columns = scale(lower+1)>scale(lower) ? lower+1 : lower
  }
  const rows = Math.ceil(capacity/columns)
  const zoom = Math.min(1,scale(columns))
  const lift = zoom < .57 ? 0 : height/rows/zoom >= 108 ? 14 : 21
  const positions = new Map()
  const cells = new Map()
  const used = new Set()
  if (previous?.columns === columns && previous.rows === rows) {
    for (const id of ids) {
      const slot = previous.cells.get(id)
      if (slot === undefined) continue
      cells.set(id, slot)
      used.add(slot)
    }
  }
  let next = 0
  for (const [index,id] of ids.entries()) {
    if (!cells.has(id)) {
      while (used.has(next)) next++
      const spread = count > 1 ? Math.round(index*(rows*columns-1)/(count-1)) : 0
      const slot = used.has(spread) ? next : spread
      cells.set(id,slot)
      used.add(slot)
    }
    const i = cells.get(id)
    const row = Math.floor(i / columns)
    const column = row % 2 ? columns - 1 - i % columns : i % columns
    positions.set(id, {
      x: (column + 0.5) * width / columns / zoom,
      y: (row + 0.5) * height / rows / zoom - lift,
    })
  }
  return { cells, columns, rows, positions, zoom }
}

// Diff by ID, preserving the actual elements, event handlers and user positions.
export function reconcile(cy, nodes, edges, layout, resetView = false, insert = items => cy.add(items)) {
  const ids = new Set(nodes.map(n => n.data.id))
  const links = new Map(edges.filter(({ data }) => ids.has(data.source) && ids.has(data.target))
    .map(e => [e.data.id, e]))
  cy.batch(() => {
    cy.edges().filter(e => {
      const link = links.get(e.id())?.data
      return !link || link.source !== e.data('source') || link.target !== e.data('target')
    }).remove()
    cy.nodes().filter(n => !ids.has(n.id())).remove()
    const additions = []
    for (const spec of [...nodes, ...links.values()]) {
      const { data, classes } = spec
      const old = cy.getElementById(data.id)
      const pos = layout.positions.get(data.id)
      if (!old.length) {
        additions.push(pos ? { ...spec, position: pos } : spec)
        continue
      }
      const patch = {}
      for (const key of Object.keys(data)) {
        if (key !== 'id' && key !== 'source' && key !== 'target' && old.data(key) !== data[key]) {
          patch[key] = data[key]
        }
      }
      if (Object.keys(patch).length) old.data(patch)
      if (classes !== undefined) old.classes(classes)
      if (pos && resetView && (old.position('x') !== pos.x || old.position('y') !== pos.y)) old.position(pos)
    }
    if (additions.length) insert(additions)
  })
  if (resetView) cy.viewport({ zoom: layout.zoom, pan: layout.pan || { x: 0, y: 0 } })
}

// Per-canvas, per-session snapshots. A search can be open when leaving the
// grid. In that case remember its original camera, not the transient hit.
export function leaveGrid(cy, views, camera) {
  const grid = cy.scratch('_grid')
  if (!grid || !grid.layout.cells.size) return
  const original = camera?.key === grid.key ? camera : null
  views.set(grid.key,{
    width:grid.width, height:grid.height,
    cells:grid.layout.cells, columns:grid.layout.columns, rows:grid.layout.rows,
    positions:new Map(cy.nodes().map(n => [n.id(),{ ...n.position() }])),
    zoom:original?.zoom ?? cy.zoom(),
    pan:{ ...(original?.pan ?? cy.pan()) },
  })
}

export function savedGrid(saved, ids, width, height) {
  return saved && width === saved.width && height === saved.height &&
    ids.length === saved.cells.size && ids.every(id=>saved.positions.has(id)) ? saved : null
}

export function drawGrid(cy, key, nodes, edges, insert, snapshot) {
  const memory = cy.scratch('_grid')
  const prev = memory?.key === key ? memory.layout : null
  const width = cy.width(), height = cy.height()
  const ids = nodes.map(n => n.data.id)
  const saved = !prev && savedGrid(snapshot, ids, width, height)
  const layout = grid(ids, width, height, prev || saved)
  const view = saved || layout
  const reset = !prev || prev.rows !== layout.rows || prev.columns !== layout.columns
  const dense = nodes.length > 40
  const level = detailLevel(reset ? view.zoom : cy.zoom())
  const display = level ? nodes.map(n => ({ ...n, classes: (n.classes || '') + ' ' + level })) : nodes
  const links = dense ? edges.map(e => ({ ...e, classes: (e.classes || '') + ' dense' })) : edges
  cy.scratch('_detail', level)
  reconcile(cy, display, links, view, reset, insert)
  if (nodes.length) cy.scratch('_grid', { key, layout, width, height })
  else cy.removeScratch('_grid')
}

// cy.center() includes the label bounding box. Centre the node itself even
// when zooming adds a label or resizing changes a single line into two.
export function centerNode(cy, node, zoom) {
  if (!node.length) return
  const { x, y } = node.position()
  cy.viewport({ zoom, pan: { x:cy.width()/2 - x*zoom, y:cy.height()/2 - y*zoom } })
}

// Correct model-space type before it becomes too small on the screen.
// Below the last legible scale keep the dots and expose names on zoom.
export function detailLevel(zoom) {
  if (zoom < .57) return 'compact'
  if (zoom < .71) return 'type20'
  if (zoom < .86) return 'type16'
  return ''
}

export function updateDetail(cy) {
  const level = detailLevel(cy.zoom())
  const old = cy.scratch('_detail')
  if (level === old) return
  cy.scratch('_detail',level)
  cy.batch(() => {
    if (old) cy.nodes().removeClass(old)
    if (level) cy.nodes().addClass(level)
  })
}

// Reconcile supplies all new nodes before the edges that depend on them.
// Divide large additions across paints. A changed view cancels the remainder
// and reconciles against the elements that actually made it to Cytoscape.
export function addInFrames(cy, items, done) {
  // Chrome traces on mixed graphs put the cost of a node near twice that of
  // a line. Keep the first batch smaller to leave room for resizing, fitting
  // and building the initial set of textures.
  const cost = item => item.data.source === undefined ? 2 : 1
  const total = items.reduce((sum,item) => sum+cost(item),0)
  const frames = Math.ceil(total/320)
  if (frames <= 1) {
    cy.add(items)
    return null
  }
  const first = Math.ceil(.66*total/frames)
  const rest = Math.ceil((total-first)/(frames-1))
  let offset = 0
  let frame
  function add() {
    let budget = offset ? rest : first
    let end = offset
    while (budget>0 && end<items.length) budget -= cost(items[end++])
    cy.add(items.slice(offset,end))
    offset = end
    if (offset < items.length) frame = requestAnimationFrame(add)
    else done()
  }
  add()
  return () => cancelAnimationFrame(frame)
}
