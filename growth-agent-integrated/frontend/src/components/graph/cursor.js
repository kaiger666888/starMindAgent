const directions = { ArrowRight:[1,0], ArrowLeft:[-1,0], ArrowDown:[0,1], ArrowUp:[0,-1] }

// Prefer a near, aligned neighbour in the requested half-plane. Page keys
// guarantee linear access to every vertex, even in an irregular manual layout.
export function moveCursor(points, from, key) {
  if (!points.length) return null
  const i = Math.max(0,points.findIndex(p => p.id === from))
  if (key === 'Home') return points[0].id
  if (key === 'End') return points.at(-1).id
  if (key === 'PageDown') return points[(i+1)%points.length].id
  if (key === 'PageUp') return points[(i+points.length-1)%points.length].id
  if (!directions[key]) return null
  const [dx,dy] = directions[key]
  const here = points[i]
  let best = here, cost = Infinity
  for (const target of points) {
    const x = target.x - here.x
    const y = target.y - here.y
    const forward = dx*x + dy*y
    if (forward <= 0) continue
    const score = Math.hypot(x,y) + 1.25*Math.abs(dy*x - dx*y)
    if (score < cost) {
      cost = score
      best = target
    }
  }
  return best.id
}
