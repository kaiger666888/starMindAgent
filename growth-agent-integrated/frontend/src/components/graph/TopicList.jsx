import React, { useMemo, useState } from 'react'
import { Icon } from './Icon'
import { searchIndex, findHits, byTopic } from './search'

export function TopicList({ nodes, open, close }) {
  const [query,setQuery] = useState('')
  const index = useMemo(() => searchIndex(nodes),[nodes])
  const matches = query.trim() ? findHits(index,query) : nodes
  const groups = byTopic(matches)
  const collapse = !query.trim() && groups.length > 1 && matches.length > 18
  return <div className="graph-flyout graph-list">
    <div className="graph-heading">
      <h3>其他概念</h3><small>{matches.length} / {nodes.length}</small>
      <button aria-label="关闭其他概念" onClick={close}><Icon name="close" /></button>
    </div>
    <input autoFocus type="search" aria-label="在其他概念中查找" value={query}
      placeholder="名称或别名" onChange={e => setQuery(e.target.value)}
      onKeyDown={e => {
        if (e.key==='Enter' && !e.nativeEvent.isComposing && matches.length===1) open(matches[0])
      }} />
    {!matches.length && <p role="status">其他概念里没有匹配项。</p>}
    {groups.map(([topic,items]) => <details key={topic} open={!collapse}>
      <summary>{topic}<small>{items.length}</small></summary>
      {items.map(n => <button key={n.concept_id} title={n.canonical_name} onClick={() => open(n)}>
        <span>{n.canonical_name}</span><Icon name="right" />
      </button>)}
    </details>)}
  </div>
}

export function Connections({ detail, peers, open, close }) {
  const [query,setQuery] = useState('')
  const index = useMemo(() => searchIndex(peers),[peers])
  const matches = query.trim() ? findHits(index,query) : peers
  const shared = peers[0]?.links.join(' · ')
  const sameSource = !!shared && peers.every(n => n.links.join(' · ') === shared)
  return <section className="graph-flyout graph-evidence graph-list" aria-label="相邻概念">
    <header><h3 tabIndex={-1}>{detail.canonical_name}</h3>
      <button onClick={close} aria-label="关闭相邻概念"><Icon name="close" /></button>
    </header>
    <div role="status">相邻概念 · {query.trim() && matches.length + ' / '}{peers.length} 个，选择名称定位</div>
    {sameSource && <div className="graph-common-link">{shared}</div>}
    {peers.length > 8 && <input type="search" aria-label="查找相邻概念"
      value={query} onChange={e => setQuery(e.target.value)} placeholder="名称或别名"
      onKeyDown={e => {
        if (e.key === 'Enter' && !e.nativeEvent.isComposing && matches.length === 1) open(matches[0])
      }} />}
    {!matches.length && <p role="status">没有找到相邻概念。</p>}
    {matches.map(n => <button className="graph-mention" key={n.concept_id} onClick={() => open(n)}>
      <b>{n.canonical_name}</b>
      <small>{sameSource ? n.domain_tag || n.aliases?.[0] : n.links.join(' · ')}<Icon name="right" /></small>
    </button>)}
  </section>
}
