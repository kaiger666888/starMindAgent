import React, { useEffect, useMemo, useRef, useState } from 'react'
import { getCurrentLayer, getState, useStore } from '../store/qaStore'
import { useOrganizer, OverviewNote } from './graph/Organizer'
import { useGraph, useSuggestions } from './graph/useGraph'
import { EMPTY } from './graph/model'
import { project } from './graph/project'
import { searchIndex, findHits, advance, reveal } from './graph/search'
import { SearchBar } from './graph/SearchBar'
import { Sources, RouteBar, RouteNote } from './graph/Sources'
import { ViewTools } from './graph/ViewTools'
import { TopicList, Connections } from './graph/TopicList'
import { Ideas, IdeaNotice } from './graph/Ideas'
import { GraphNote, Evidence } from './graph/GraphNote'
import { mentionsFor, directPeers } from './graph/evidence'
import { GraphCanvas } from './graph/GraphCanvas'
import { Icon } from './graph/Icon'
import './graph/graph.css'

const nameOf = n => n?.canonical_name

export default function ConceptGraph({ dismiss }) {
  const section = useRef(null)
  const actions = useRef(null)
  const escapeAction = useRef(null)
  const searchButton = useRef(null)
  const evidenceButton = useRef(null)
  const [filter,setFilter] = useState('')
  const [scope, setScope] = useState('session')
  const [overview, setOverview] = useState(false)
  const [panel, setPanel] = useState('')
  const [query, setQuery] = useState('')
  const [offset, setOffset] = useState(0)
  function setSearch(value) {
    setQuery(value)
    setOffset(0)
  }
  const [picked, setPicked] = useState(null)
  const [ideaStart,setIdeaStart] = useState(null)
  const [manual, setManual] = useState(null)
  const source = useGraph(scope)
  const { graph, sid, qaId, route, refreshingLayer } = source
  // Drafts live for this one reading layer. Never persist private text to disk.
  const drafts = useMemo(() => new Map(), [sid,qaId])
  const organizer = useOrganizer(source, overview && !route && scope === 'session' && !!sid && !source.error)
  const suggestions = useSuggestions(sid, graph)
  const layer = getCurrentLayer()
  const full = overview || !!route
  const extra = full || suggestions.hidden ? EMPTY : suggestions.graph
  const origin = route ? '' : filter
  const present = useMemo(() => new Set([...graph.edges, ...extra.edges].map(e => e.origin)),[graph,extra])
  const basis = useMemo(() => project(graph,layer,{ full, manual, extra, origin, route, refreshingLayer }),
    [graph, layer, full, manual, extra, origin, route, refreshingLayer])
  const index = useMemo(() => searchIndex(basis.all.nodes), [basis.all.nodes])
  const hits = useMemo(() => findHits(index,query), [index,query])
  const cursor = advance(offset,hits.length,0)
  const hit = hits[cursor]
  const locate = hit?.concept_id
  const selected = locate || picked
  const revealId = locate || (picked && extra.nodes.some(n => n.concept_id === picked) ? picked : null)
  const scene = useMemo(() => reveal(basis,layer,revealId), [basis,layer,revealId])
  const current = scene.nodes.find(n => n.concept_id === scene.focus)
  const detail = scene.nodes.find(n => n.concept_id === selected)
  const peers = useMemo(() => full && !route ? directPeers(scene,detail) : [],
    [full,route,scene,detail])
  const history = useStore(s => s.history)
  const mentions = useMemo(() => {
    const { tree, currentPath } = getState()
    return full ? [] : mentionsFor(detail,tree,currentPath,history)
  }, [full,detail,qaId,history])
  const remaining = scene.remaining ? graph.nodes.filter(n => !scene.nodes.includes(n)) : []
  const activeIdeas = scene.nodes.some(n => n.suggestion)

  function showEvidence(event) {
    if (panel === 'evidence') return closeEvidence()
    evidenceButton.current = event.currentTarget
    setPanel('evidence')
  }

  function locatePeer(peer) {
    // Reuse the reversible search camera and distinguish identical names by ID.
    const name = peer.canonical_name
    const slot = findHits(index,name).findIndex(n => n.concept_id === peer.concept_id)
    if (slot < 0) return
    setPicked(null)
    setQuery(name)
    setOffset(slot)
    setPanel('search')
  }

  function closeEvidence() {
    setPanel(query ? 'search' : '')
    requestAnimationFrame(() => evidenceButton.current?.focus({ preventScroll: true }))
  }

  function close() {
    const root = section.current
    const focused = document.activeElement
    if (root?.contains(focused) && focused.closest('.graph-search, .graph-flyout, .graph-note')) {
      const source = root.querySelector('button[aria-expanded=true]')
      const searching = !!focused.closest('.graph-search')
      requestAnimationFrame(() => {
        const target = searching ? searchButton.current : source?.isConnected ? source : root.querySelector('.graph-cursor')
        target?.focus({ preventScroll:true })
      })
    }
    setPanel('')
    setPicked(null)
    setSearch('')
    organizer.cancel()
  }

  useEffect(() => {
    close()
    setManual(null)
    setFilter('')
  }, [source.key, qaId, full])

  useEffect(() => {
    escapeAction.current = panel === 'evidence' ? closeEvidence :
      panel || selected || organizer.active || !dismiss ? close : dismiss
  })
  useEffect(() => {
    const escape = event => {
      if (event.key !== 'Escape' || event.isComposing || event.defaultPrevented) return
      if (section.current?.parentElement?.contains(event.target) || event.target === document.body) escapeAction.current?.()
    }
    window.addEventListener('keydown', escape)
    return () => window.removeEventListener('keydown', escape)
  }, [])

  useEffect(() => {
    if (panel === 'ideas' || panel === 'evidence') section.current?.querySelector('.graph-flyout h3')?.focus()
  }, [panel])

  function pick(id, shift) {
    if ((shift || organizer.active) && organizer.enabled) {
      setPanel('')
      setSearch('')
      setPicked(null)
      organizer.pick(id)
      return
    }
    setPanel('')
    setSearch('')
    setPicked(id)
  }

  function switchPanel(next) {
    if (next === 'ideas') {
      const seed = detail || current
      setIdeaStart(seed?.suggestion ? seed.seed : seed?.concept_id)
    }
    organizer.cancel()
    setPanel(old => old === next ? '' : next)
    setSearch('')
    setPicked(null)
  }

  function explore(node) {
    close()
    setFilter('')
    setManual(node?.concept_id || null)
    if (node) setPicked(node.concept_id)
  }

  function changeSource(next) {
    close()
    setFilter(next)
  }
  const exploring = !full && manual && manual === scene.focus
  const controls = <Sources present={present} origin={origin} change={changeSource} compact={full} />
  const title = full ? (scope === 'global' ? '我的全部会话' : '本会话') : layer?.question
  return <section ref={section} className="concept-map" aria-label="概念图">
    <header className="graph-top">
      {route ? <RouteBar route={route} graph={graph} exit={source.exitRoute} /> : <>
        {panel === 'search' ? <SearchBar value={query} setValue={setSearch} index={cursor}
          count={hits.length} step={delta => setOffset(advance(cursor,hits.length,delta))}
          close={close} /> : <div className="graph-actions">
          <h2><Icon name="map" />{full ? '概念整图' : '本层关联'}</h2>
          <button ref={searchButton} aria-label="搜索概念" title="搜索概念" onClick={() => switchPanel('search')}><Icon name="search" /></button>
          {organizer.enabled && <button onClick={() => {
            setPanel('')
            setPicked(null)
            if (organizer.active) organizer.cancel()
            else organizer.start()
          }} aria-pressed={organizer.active} disabled={source.loading || organizer.pending || graph.nodes.length < 2}>
            <Icon name="swap" />整理
          </button>}
          {!full && sid && <button aria-label="联想建议" className={suggestions.graph.nodes.length ? 'has-ideas' : ''} aria-expanded={panel === 'ideas'}
            onClick={() => switchPanel('ideas')}><Icon name="branch" />联想</button>}
          <button aria-label={full ? '回到本层' : '看整图'} onClick={() => {
            setScope('session')
            setOverview(!overview)
          }}><Icon name={full ? 'back' : 'expand'} />{full ? '本层' : '整图'}</button>
          <button aria-label="图例说明" title="图例说明" aria-expanded={panel === 'help'}
            onClick={() => switchPanel('help')}><Icon name="legend" /></button>
        </div>}
        <div className="graph-context">
          {panel === 'search' ? <>
            <b>{scope === 'global' ? '全局' : '本会话'}</b>
            <span title={nameOf(hit)}>{nameOf(hit) || (query.trim() ? '试试名称的一部分或别名' : '输入名称或别名')}</span>
            {hits.length > 1 && <small>回车切换</small>}
          </> : full ? <div className="graph-scope">
            <button disabled={!sid} aria-pressed={scope==='session'} onClick={() => setScope('session')}>本会话</button>
            <button aria-pressed={scope==='global'} onClick={() => setScope('global')}>全局</button>
          </div> : exploring ? <>
            <b>查看关联</b><span title={nameOf(current)}>{nameOf(current)}</span>
            <button onClick={() => explore(null)}><Icon name="back" />回到正读</button>
          </> : <><b>正读</b><span title={title}>{title || '尚未开始'}</span></>}
          {panel !== 'search' && !exploring && !!remaining.length && <button aria-label={'展开全部 ' + graph.nodes.length + ' 个概念'}
            onClick={() => setOverview(true)}>全部 {graph.nodes.length}<Icon name="right" /></button>}
          {panel !== 'search' && !exploring && (full ? <ViewTools actions={actions} />
            : !remaining.length && <small>{graph.nodes.length} 个概念</small>)}
        </div>
      </>}
    </header>
    <div className={'graph-stage' + (full ? ' is-whole' : '')}>
      <GraphCanvas defer={!full && source.defer} scene={scene} scopeKey={source.key} sessionKey={sid} actions={actions} selected={selected} locate={locate} onPick={pick} onClear={close} mergeIds={organizer.ids} />
      {panel === 'evidence' && detail && (full
        ? <Connections detail={detail} peers={peers} open={locatePeer} close={closeEvidence} />
        : <Evidence scene={scene} node={detail} layer={layer} mentions={mentions}
            close={closeEvidence} dismiss={dismiss} />)}
      {panel === 'help' && <div className="graph-flyout" role="region" aria-label="图例">
        <h3>怎么读这张图</h3>
        <p>蓝心标记当前焦点，蓝圈标记你的选择。棕色勾表示已理解，次数只在详情中显示。</p>
        <p>实线表示下钻记录，旧记录的起点可能由抽取顺序决定。短划线表示共现。线条不代表因果。点选图例只看一种联系，再点恢复。</p>
        <p>项目里的长划线表示结构关系。点线和加号只表示模型建议。</p>
        {full && <p>放大后显示名称。{organizer.enabled && '进入整理或按住 Shift 点选两项，确认后才会合并。'}</p>}
        <p>Tab 进入画布，方向键移动，回车选择。Page Up 和 Page Down 按列表顺序切换。</p>
        <button autoFocus onClick={close}>知道了</button>
      </div>}
      {panel === 'ideas' && <Ideas source={source} suggestions={suggestions} seed={ideaStart}
        onPreview={node => {
          suggestions.hide(false)
          setFilter('')
          pick(node.concept_id)
        }}
        onVisibility={hidden => {
          suggestions.hide(hidden)
          if (origin === 'suggestion') setFilter('')
          close()
        }} close={close} />}
      {panel === 'more' && <TopicList nodes={remaining} open={explore} close={close} />}
      {source.error ? <div className="graph-notice" role="alert">{source.error} <button onClick={source.retry}>重试</button></div>
        : !scene.nodes.length && <div className="graph-empty" role="status">
          <Icon name="map" /><h3>{source.loading || layer?.loading ? '正在整理关联…' : '还没有概念'}</h3>
          <p>{layer ? '从正文选一个词，就能继续探索。' : '提问后，这里会显示概念间的联系。'}</p>
        </div>}
      {origin && !scene.edges.length && !source.error &&
        <div className="graph-notice" role="status">当前范围没有这类联系。<button onClick={() => changeSource('')}>查看全部</button></div>}
      {!full && !panel && !source.error && <IdeaNotice suggestions={suggestions}
        outside={!selected && !activeIdeas && !!extra.nodes.length && !source.loading}
        open={() => switchPanel('ideas')} />}
    </div>
    {route && graph.levels && <RouteNote route={route} graph={graph} detail={detail} change={source.changeLevel} />}
    {full && !route && !!scene.nodes.length && <>
      {controls}
      <OverviewNote graph={scene.all} detail={detail} organizer={organizer} retry={source.retry}
        peerCount={peers.length} openPeers={showEvidence} expanded={panel === 'evidence'} />
    </>}
    {!full && !!scene.nodes.length && <>
      {controls}
      <GraphNote key={[qaId,selected].join(':')} scene={scene} layer={layer} current={current} detail={detail}
        drafts={drafts} dismiss={dismiss} mentions={mentions}
        expanded={panel === 'evidence'} showEvidence={showEvidence}
        onDraft={() => { if (panel === 'evidence') setPanel(query ? 'search' : '') }}
        close={close} explore={explore} remaining={remaining.length} openList={() => switchPanel('more')} />
    </>}
  </section>
}
