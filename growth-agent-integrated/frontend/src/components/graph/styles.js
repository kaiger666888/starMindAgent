// Canvas styles don't inherit CSS variables. Resolve the graph zone, not :root.
const read = (css, key) => css.getPropertyValue('--' + key).trim()
function palette(container) {
  const css = getComputedStyle(container)
  const color = key => {
    const value = read(css, key)
    if (value.startsWith('#')) return value
    // An overridden paper can be a color-mix(). Ask the browser for sRGB.
    const sample = document.createElement('canvas').getContext('2d')
    sample.fillStyle = value
    sample.fillRect(0, 0, 1, 1)
    const [r,g,b] = sample.getImageData(0, 0, 1, 1).data
    return 'rgb(' + [r,g,b].join(',') + ')'
  }
  const keys = ['paper', 'ink', 'ink-soft', 'ink-faint', 'settled', 'settled-soft',
    'active', 'active-ink', 'danger']
  return Object.fromEntries(keys.map(key => [key, color(key)]))
}

const icon = (path, color) => 'data:image/svg+xml;base64,' + btoa(
  '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 16 16">' +
  '<path stroke="' + color + '" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" fill="none" d="' +
  path + '"/></svg>')

// Keep long identifiers intact in data and in the accessible list. Fit the
// canvas preview at grapheme boundaries, including combining marks and emoji.
const segmenter = typeof Intl.Segmenter === 'function' ? new Intl.Segmenter('zh') : null
export function wrapLabel(label, widthOf, limit = 88) {
  const text = label.replace(/\s+/g, ' ').trim()
  if (widthOf(text) <= limit) return text
  const parts = segmenter ? Array.from(segmenter.segment(text), s => s.segment) : Array.from(text)
  const lines = ['']
  for (const part of parts) {
    const i = lines.length - 1
    if (widthOf(lines[i] + part) <= limit) lines[i] += part
    else if (!i) lines.push(part.trimStart())
    else {
      const last = segmenter ? Array.from(segmenter.segment(lines[i]), s => s.segment) : Array.from(lines[i])
      while (last.length && widthOf(last.join('') + '…') > limit) last.pop()
      lines[i] = last.join('').trimEnd() + '…'
      break
    }
  }
  return lines.join('\n')
}

export function graphStyles(container) {
  const c = palette(container)
  const css = getComputedStyle(container)
  const family = read(css, 'serif')
  const size = Math.round(parseFloat(read(css, 't-fs-body')) - 1) || 14
  const ctx = document.createElement('canvas').getContext('2d')
  const label = node => {
    const font = node.hasClass('type20') ? 20 : node.hasClass('type16') ? 16 : size
    ctx.font = (node.hasClass('focus') ? '700 ' + (size+2) : '500 ' + font) + 'px ' + family
    return wrapLabel(node.data('label'), text => ctx.measureText(text).width,
      node.hasClass('narrow') ? 78 : 88)
  }
  const rule = (selector, style) => ({ selector, style })
  return [
    rule('node', {
      width: 26, height: 26, label, color: c.ink, 'underlay-shape': 'ellipse',
      'background-color': c.paper, 'border-color': c['ink-soft'], 'border-width': 1.6,
      'text-valign': 'bottom', 'text-halign': 'center', 'text-margin-y': 7,
      'font-size': size, 'font-family': family, 'font-weight': 500,
      'text-wrap': 'wrap', 'text-max-width': 94, 'text-events': 'yes',
      'text-background-color': c.paper, 'text-background-opacity': 1, 'text-background-padding': 2,
      'min-zoomed-font-size': 11, 'overlay-opacity': 0,
    }),
    rule('node.known', {
      'background-color': c['settled-soft'], 'border-color': c.settled,
      'background-image': icon('M3 8l3 3 7-7',c.settled),
    }),
    rule('node.suggestion', {
      'border-color': c.settled, 'border-style': 'dashed', 'border-width': 2, color: c.settled,
      'background-image': icon('M8 3v10M3 8h10',c.settled),
    }),
    rule('node.focus', {
      width: 36, height: 36, 'font-weight': 700, 'font-size': size + 2, color: c['active-ink'],
      'background-color': c.active, 'border-color': c.active, 'border-width': 2,
      'background-image': icon('M6 8a2 2 0 1 0 4 0a2 2 0 1 0-4 0',c.paper),
      'underlay-color': c.active, 'underlay-opacity': .12, 'underlay-padding': 7, 'text-margin-y': 9,
    }),
    rule('node.north', { 'text-valign': 'top', 'text-margin-y': -9 }),
    rule('node.mastered', { 'border-width': 3, 'border-color': c.settled, 'background-color': c['settled-soft'] }),
    rule('node.route_touched', { 'border-width': 2.5, 'border-color': c.settled, 'border-style': 'dashed' }),
    rule('edge', {
      'line-color': c['ink-faint'], width: 1.4, 'curve-style': 'straight',
      'target-arrow-shape': 'none', 'source-arrow-shape': 'none',
      'line-style': 'dashed', 'line-dash-pattern': [5, 5],
    }),
    rule('edge[origin="user_click"]', { 'line-color': c.active, 'line-style': 'solid', width: 2 }),
    rule('edge[origin="domain_graph"]', { 'line-color': c['ink-soft'], 'line-dash-pattern': [10, 4] }),
    rule('edge.suggestion', { 'line-style': 'dotted', 'line-color': c.settled, width: 2 }),
    rule('edge.arc', { 'curve-style': 'unbundled-bezier', 'control-point-distances': 'data(bend)',
      'control-point-weights': .5 }),
    rule('edge.spoke', { 'curve-style': 'unbundled-bezier', 'edge-distances': 'node-position',
      'control-point-distances': 'data(bend)', 'control-point-weights': 'data(weight)' }),
    rule('edge.dense', { 'curve-style': 'haystack', 'haystack-radius': 0, opacity: 0.32 }),
    rule('edge.emphasis', { width: 2.2, 'line-color': c.active, opacity: 1, 'z-index': 3 }),
    rule('node.type16', { 'font-size': 16 }),
    rule('node.type20', { 'font-size': 20 }),
    rule('node.compact', { label: '', 'background-image': 'none', 'background-color': c['ink-soft'], 'border-width': 0 }),
    rule('node:selected, node.preview', {
      'border-width': 3, 'border-color': c.active, color: c['active-ink'],
      'underlay-color': c.active, 'underlay-padding': 7, 'underlay-opacity': 0.12,
    }),
    rule('.dimmed', { opacity: 0.16 }),
    rule('edge.dense.dimmed', { opacity: 0.055 }),
    rule('node.merge-candidate', { 'border-width': 3, 'border-color': c.settled, 'border-style': 'dashed', color:c.settled }),
    rule('node.merge-candidate.survivor', { 'border-color': c.active, 'border-style': 'solid', color:c['active-ink'] }),
  ]
}

export function watchTheme(cy, reflow) {
  const zone = cy.container().closest('[data-zone=graph]')
  const observer = new MutationObserver(() => {
    if (cy.destroyed()) return
    cy.style(graphStyles(cy.container()))
    if (cy.nodes().length <= 7 && cy.edges('.spoke').length) reflow(cy)
  })
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme','data-size'] })
  if (zone) observer.observe(zone, { attributes: true, attributeFilter: ['style'] })
  return () => observer.disconnect()
}
