import React from 'react'
import { Icon } from './Icon'

export function ViewTools({ actions }) {
  return <div className="graph-zoom" role="group" aria-label="整图视野">
    <button onClick={() => actions.current?.zoom(1/1.3)} title="缩小整图" aria-label="缩小整图"><Icon name="minus" /></button>
    <button onClick={() => actions.current?.zoom(1.3)} title="放大整图" aria-label="放大整图"><Icon name="plus" /></button>
    <button onClick={() => actions.current?.fit()} title="适配整图，保留手动位置" aria-label="适配整图"><Icon name="fit" /></button>
    <button onClick={() => actions.current?.reset()} title="重排整图，恢复默认位置" aria-label="重排整图"><Icon name="grid" /></button>
  </div>
}
