import React, { useEffect, useRef, useState } from 'react'
import { centerNode } from './scene'
import { moveCursor } from './cursor'

// Keep a single tab stop for the canvas, including a 200-node map. Align the
// focus ring to renderedPosition so pointer, text and keyboard share one scene.
export function GraphCursor({ cyRef, scene, selected, onPick, sizeVersion }) {
  const [active,setActive] = useState(null)
  const [focused,setFocused] = useState(false)
  const button = useRef(null)
  const { nodes } = scene
  const index = Math.max(0,nodes.findIndex(n => n.concept_id === active))
  const node = nodes[index]
  const id = node?.concept_id
  useEffect(() => { if (selected) setActive(selected) }, [selected])
  useEffect(() => {
    const cy = cyRef.current
    if (!id || !focused || !cy) return
    const point = cy.getElementById(id)
    if (!point.length) return
    const align = () => {
      if (!button.current || point.removed()) return
      const { x,y } = point.renderedPosition()
      button.current.style.transform = 'translate(' + x + 'px,' + y + 'px) translate(-50%,-50%)'
    }
    if (scene.full) {
      const { x,y } = point.renderedPosition()
      if (cy.zoom() < .8 || x < 42 || x > cy.width()-42 || y < 25 || y > cy.height()-60) {
        centerNode(cy, point, Math.max(1,cy.zoom()))
      }
    }
    align()
    cy.on('pan zoom resize position',align)
    return () => cy.off('pan zoom resize position',align)
  }, [id, focused, cyRef, scene, sizeVersion])

  function move(e) {
    if (e.ctrlKey || e.altKey || e.metaKey || !/^(Arrow(Left|Right|Up|Down)|Home|End|PageUp|PageDown)$/.test(e.key)) return
    e.preventDefault()
    const cy = cyRef.current
    const points = nodes.map(n => ({ id:n.concept_id, ...cy.getElementById(n.concept_id).renderedPosition() }))
    setActive(moveCursor(points,id,e.key))
  }
  if (!node) return null
  const label = node.canonical_name + (node.suggestion ? '，联想建议' : node.understood ? '，已理解' : '')
  return <>
    <button type="button" className={'graph-cursor' + (id === scene.focus && !scene.full ? ' is-focus' : '')} ref={button}
      aria-label={label + '，第 ' + (index+1) + ' 个，共 ' + nodes.length + ' 个'}
      aria-describedby="graph-keys" aria-pressed={id === selected}
      onKeyDown={move} onFocus={() => setFocused(true)} onBlur={() => setFocused(false)}
      onClick={event => onPick(id,event.shiftKey)} />
    <div id="graph-keys" className="graph-key-hint">
      <span aria-live="polite">{focused ? label : ''}</span>
      方向键移动 · 回车选择 · Esc 收起
    </div>
  </>
}
