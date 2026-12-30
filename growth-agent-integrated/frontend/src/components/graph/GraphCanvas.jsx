import React, { useImperativeHandle, useLayoutEffect, useReducer, useRef, useState } from 'react'
import cytoscape from 'cytoscape'
import { graphStyles, watchTheme } from './styles'
import { addInFrames, centerNode, drawGrid, leaveGrid, reconcile, updateDetail } from './scene'
import { localLayout, routeLayout, bendFor, nearNode } from './localLayout'
import { GraphCursor } from './GraphCursor'
import { drawArcs } from './arcs'
import { elements } from './model'

export function GraphCanvas({ defer, scene, sessionKey, scopeKey, actions, selected, locate, onPick, onClear, mergeIds }) {
  const container = useRef(null)
  const cyRef = useRef(null)
  const hint = useRef(null)
  const callbacks = useRef({})
  const pending = useRef(null)
  const [drawing,setDrawing] = useState(false)
  const decorated = useRef(false)
  const slots = useRef({})
  // Reconcile replaces element classes. Resize must replay the selection
  // and camera as well as coordinates, including the keyboard cursor.
  const [sizeVersion, resized] = useReducer(version => version + 1, 0)
  const measured = useRef({})
  const camera = useRef(null)
  const grids = useRef({ owner:sessionKey, views:new Map() })

  useImperativeHandle(actions, () => {
    if (drawing || !scene.full || scene.route) return null
    const cy = cyRef.current
    return {
      zoom(factor) {
        const node = selected && cy.getElementById(selected)
        const center = node?.length ? node.renderedPosition() : { x:cy.width()/2, y:cy.height()/2 }
        cy.zoom({ level:Math.max(cy.minZoom(),Math.min(cy.maxZoom(),cy.zoom()*factor)), renderedPosition:center })
      },
      fit() { cy.fit(cy.nodes(),12) },
      reset() {
        const layout = cy.scratch('_grid')?.layout
        if (!layout) return
        cy.batch(() => {
          cy.nodes().positions(n => layout.positions.get(n.id()))
          cy.viewport({ zoom:layout.zoom, pan:{ x:0,y:0 } })
        })
      },
    }
  }, [drawing, scene, selected])
  useLayoutEffect(() => { callbacks.current = { onPick, onClear } })

  useLayoutEffect(() => {
    const el = container.current
    const cy = cytoscape({
      container: el, style: graphStyles(el), layout: { name: 'preset', fit: false },
      boxSelectionEnabled: false, minZoom: .04, maxZoom: 2.4,
    })
    cyRef.current = cy
    function clearHint() {
      el.removeAttribute('title')
      el.style.cursor = ''
      if (hint.current) hint.current.hidden = true
    }
    cy.on('mouseover', 'node', ({ target }) => {
      el.style.cursor = 'pointer'
      if (!target.hasClass('compact')) {
        el.title = target.data('label')
        return
      }
      // Give marker-only views an immediate name without zoom, a tap, or
      // updating the React selection as the pointer travels across the map.
      const tip = hint.current
      if (!tip) return
      const { x,y } = target.renderedPosition()
      const below = y < cy.height()/2
      tip.textContent = target.data('label')
      tip.style.left = 'clamp(90px,' + x + 'px,calc(100% - 90px))'
      tip.style.top = (y + (below ? 14 : -14)) + 'px'
      tip.style.transform = below ? 'translateX(-50%)' : 'translate(-50%, -100%)'
      tip.hidden = false
    })
    cy.on('mouseout', 'node', clearHint)
    // Cytoscape also emits resize after cursor style changes. Actual size
    // changes already clear the hint in the reconciliation effect.
    cy.on('tap grab pan zoom', clearHint)
    cy.on('tap', evt => {
      const id = evt.target.isNode?.() ? evt.target.id()
        : !cy.userPanningEnabled() && evt.renderedPosition && nearNode(cy,evt.renderedPosition)
      if (id) callbacks.current.onPick(id,evt.originalEvent?.shiftKey)
      else if (evt.target === cy) callbacks.current.onClear()
    })
    cy.on('zoom', () => updateDetail(cy))
    const stop = watchTheme(cy, drawArcs)
    const resize = new ResizeObserver(() => {
      const { width,height } = measured.current
      if (el.clientWidth !== width || el.clientHeight !== height) resized()
    })
    resize.observe(el)
    return () => {
      pending.current?.()
      resize.disconnect()
      stop()
      cy.destroy()
      cyRef.current = null
    }
  }, [])

  useLayoutEffect(() => {
    const cy = cyRef.current
    if (hint.current) hint.current.hidden = true
    if (defer) return
    // A full → local switch can occur between two ResizeObserver deliveries.
    // Read the final flex box *before* placing nodes, even in that case.
    const { clientWidth:width, clientHeight:height } = container.current
    if (!width || !height) return
    const grid = cy.scratch('_grid')
    if (grids.current.owner !== sessionKey) {
      grids.current = { owner:sessionKey, views:new Map() }
    } else if (grid && !pending.current && (!scene.full || grid.key !== scopeKey)) {
      leaveGrid(cy, grids.current.views, camera.current)
    }
    const sizeChanged = width !== measured.current.width || height !== measured.current.height
    if (sizeChanged) {
      // A search should restore the layout for the new canvas dimensions.
      camera.current = null
      measured.current = { width,height }
      cy.resize()
    }
    pending.current?.()
    pending.current = null
    const { nodes, edges } = elements(scene)
    if (!scene.full || scene.route) setDrawing(false)
    cy.userPanningEnabled(scene.full)
    cy.userZoomingEnabled(scene.full)
    cy.autoungrabify(!scene.full)
    if (scene.route && nodes.length <= 7) {
      cy.removeScratch('_grid')
      const layout = routeLayout(scene.nodes,cy.width(),cy.height())
      for (const [index,edge] of edges.entries()) {
        edge.classes += ' arc'
        edge.data.bend = bendFor(scene.edges[index],layout.positions,cy.width(),cy.height())
      }
      reconcile(cy,nodes,edges,layout,true)
      return
    }
    if (scene.full) {
      if (sizeChanged) cy.removeScratch('_grid')
      drawGrid(cy, scopeKey, nodes, edges, items => {
        pending.current = addInFrames(cy,items,() => {
          pending.current = null
          setDrawing(false)
        })
      }, grids.current.views.get(scopeKey))
      setDrawing(!!pending.current)
      return
    }
    cy.removeScratch('_grid')
    // Search opens a temporary neighbourhood, so the hidden term can be
    // centred without displacing the reading positions when search ends.
    const previous = !scene.transient && slots.current.key === scopeKey ? slots.current.layout : null
    const layout = localLayout(scene.slotIds, cy.width(), cy.height(), previous)
    if (!scene.transient && !scene.origin && !scene.nodes.some(n => n.suggestion)) {
      slots.current = { key: scopeKey, layout }
    }
    for (const n of nodes) {
      if (cy.width() < 314) n.classes += ' narrow'
      if (n.data.id === scene.focus) n.classes += ' focus'
    }
    reconcile(cy, nodes, edges, layout, true)
    drawArcs(cy)
  }, [scopeKey, scene, sessionKey, sizeVersion, defer])

  useLayoutEffect(() => {
    const cy = cyRef.current
    if (pending.current || drawing || defer) return
    if (scene.full && locate) {
      if (camera.current?.key !== scopeKey) {
        camera.current = { key: scopeKey, zoom: cy.zoom(), pan: { ...cy.pan() } }
      }
      centerNode(cy, cy.getElementById(locate), Math.max(1, camera.current.zoom))
    } else if (camera.current) {
      if (scene.full && camera.current.key === scopeKey) cy.viewport(camera.current)
      camera.current = null
    }
    if (!decorated.current && !selected && !mergeIds.length) return
    decorated.current = !!selected || mergeIds.length > 0
    cy.batch(() => {
      cy.$(':selected').unselect()
      cy.$('.preview,.merge-candidate,.emphasis').removeClass('preview merge-candidate survivor emphasis')
      cy.$('.dimmed').removeClass('dimmed')
      if (selected) {
        const node = cy.getElementById(selected)
        node.select().addClass('preview')
        node.connectedEdges().addClass('emphasis')
        if (locate || scene.full) cy.edges().difference(node.connectedEdges()).addClass('dimmed')
      }
      mergeIds.forEach((id,i) => cy.getElementById(id).addClass(i ? 'merge-candidate' : 'merge-candidate survivor'))
    })
  }, [scopeKey, selected, locate, mergeIds, scene, drawing, sizeVersion, defer])

  return <>
    <div className="graph-canvas" ref={container} aria-label="概念关系图" aria-busy={drawing || defer} />
    <span hidden ref={hint} aria-hidden="true" className="graph-marker-name" />
    {drawing || defer ? <div className="graph-drawing" role="status">
      <span>{defer ? '正在更新关联…' : '正在绘制整图…'}</span>
    </div> :
    <GraphCursor key={scopeKey} sizeVersion={sizeVersion} cyRef={cyRef} scene={scene} selected={selected} onPick={onPick} />}
  </>
}
