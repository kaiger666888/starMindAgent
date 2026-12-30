import React from 'react'
import { Icon } from './Icon'

export function SearchBar({ value, setValue, count, index, step, close }) {
  return <div className="graph-actions graph-search" role="search">
    <input autoFocus type="search" placeholder="搜索名称或别名" aria-label="搜索概念"
      aria-describedby="graph-results" value={value} onChange={e => setValue(e.target.value)}
      onKeyDown={e => {
        if (e.nativeEvent.isComposing || e.key !== 'Enter') return
        e.preventDefault()
        step(e.shiftKey ? -1 : 1)
      }} />
    <span id="graph-results" role="status">{count ? (index + 1) + ' / ' + count : value.trim() ? '未找到' : ''}</span>
    {count > 1 && <>
      <button aria-label="上一个结果" title="上一个结果 (Shift + Enter)" onClick={() => step(-1)}>
        <Icon name="left" />
      </button>
      <button aria-label="下一个结果" title="下一个结果 (Enter)" onClick={() => step(1)}>
        <Icon name="right" />
      </button>
    </>}
    <button onClick={close}>取消</button>
  </div>
}
