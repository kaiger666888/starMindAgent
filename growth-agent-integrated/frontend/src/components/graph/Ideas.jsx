import React, { useState } from 'react'
import { Icon } from './Icon'

export function Ideas({ source, suggestions, seed, onPreview, onVisibility, close }) {
  const { response, error, hidden, pending, generate, graph } = suggestions
  const [chosen,setChosen] = useState((pending ? suggestions.pendingSeed : seed) || '')
  const nodes = source.graph.nodes
  const names = new Map(nodes.map(n => [n.concept_id,n.canonical_name]))
  const groups = new Map()
  for (const n of graph.nodes) {
    if (!groups.has(n.seed)) groups.set(n.seed,[])
    groups.get(n.seed).push(n)
  }
  const ready = !source.loading && !source.error && nodes.length && (!chosen || names.has(chosen))
  return <div className="graph-flyout graph-ideas">
    <div className="graph-heading">
      <h3 tabIndex={-1}>联想建议</h3>
      <button aria-label="关闭联想" onClick={close}><Icon name="close" /></button>
    </div>
    <label>联想起点
      <select value={chosen} disabled={pending} onChange={e => setChosen(e.target.value)}>
        <option value="">本会话多个词 · 最多 12 个</option>
        {nodes.map(n => <option key={n.concept_id} value={n.concept_id}>
          {n.canonical_name}
        </option>)}
      </select>
    </label>
    <p>{source.error ? '请先重试读取概念图。'
      : !ready ? (source.loading ? '等待概念加载…' : '请先选择本会话中的概念。')
      : pending ? '正在生成，请稍候…' : '生成会调用模型。查看已有建议无需再生成。'}</p>
    <div className="graph-foot">
      <button disabled={!ready || pending} className="graph-primary" onClick={() => {
        generate(chosen || undefined)
        close()
      }}>{response ? '重新生成联想' : '生成联想'}</button>
      {!!groups.size && <button onClick={() => onVisibility(!hidden)}>
        {hidden ? '显示建议' : '隐藏建议'}
      </button>}
    </div>
    {error && <p role="alert">{error}</p>}
    {response && !pending && !graph.nodes.length && <p>{suggestions.note}</p>}
    {[...groups].map(([id, entries]) => <section key={id}>
      <h4>从「{names.get(id)}」出发</h4>
      {entries.map(n => <button key={n.concept_id} onClick={() => onPreview(n)}>
        <span>{n.canonical_name}</span><Icon name="right" />
      </button>)}
    </section>)}
    {!!graph.unlinked?.length && <p>来源待确认 · {graph.unlinked.join('、')}</p>}
  </div>
}

export function IdeaNotice({ suggestions, outside, open }) {
  const { pending, error, note, dismiss, muted } = suggestions
  if (pending) return <div className="graph-notice" role="status">正在生成联想…</div>
  if (muted) return null
  if (outside && !error && !note) {
    return <div className="graph-notice graph-heading" role="status">
      <span>建议来自其他起点。</span>
      <button onClick={open}>查看建议</button>
      <button aria-label="关闭联想提示" onClick={dismiss}><Icon name="close" /></button>
    </div>
  }
  if (!(error || note)) return null
  return <div className="graph-notice graph-heading" role={error ? 'alert' : 'status'}>
    <span>{error || note}</span>
    <button aria-label="关闭联想提示" onClick={dismiss}><Icon name="close" /></button>
  </div>
}
