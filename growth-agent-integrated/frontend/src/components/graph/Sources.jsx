import React from 'react'
import { Icon } from './Icon'

const sources = [
  ['user_click','asked','问过的联系'],
  ['co_occurrence','together','共现'],
  ['domain_graph','project','项目关系'],
  ['suggestion','idea','联想建议'],
]

export function Sources({ present, origin, change, compact }) {
  return <div className={'graph-lines' + (origin ? ' filtering' : '')} role="group" aria-label="按来源筛选关系">
    {sources.map(([id,style,label]) => {
      if (id === 'domain_graph' && !present.has(id)) return null
      if (id === 'suggestion' && (compact || present.has('domain_graph')) && !present.has(id)) return null
      const active = id === origin
      return <button key={id} aria-label={id === 'suggestion' ? '筛选联想建议' : undefined}
        onClick={() => change(active ? '' : id)} aria-pressed={active}
        title={active ? '恢复全部关系' : '只看' + label} disabled={!active && !present.has(id)}>
        <i className={style} />{label}
      </button>
    })}
    {origin && <button aria-label="恢复全部关系" onClick={() => change('')}><Icon name="close" /></button>}
  </div>
}

export function RouteBar({ route, graph, exit }) {
  return <>
    <div className="graph-actions">
      <h2><Icon name="map" />路线 {route.level_index ? 'L' + route.level_index : '全览'}</h2>
      <button onClick={exit}><Icon name="back" />退出路线</button>
    </div>
    <div className="graph-context">
      <span>已通过 {graph.levels?.filter(l => l.status === 'passed').length || 0} / {graph.levels?.length || 0} 层</span>
      <span>{graph.filtered && '已截断 · '}显示 {graph.nodes.length} / {graph.total_before_cap ?? graph.nodes.length} 个概念</span>
    </div>
  </>
}

const states = { mastered:'已掌握', route_touched:'路线目标', untouched:'一跳关联' }
export function RouteNote({ route, graph, detail, change }) {
  const tags = (detail?.level_tags || []).map(l => 'L' + l)
  return <div className="graph-overview graph-route">
    <div className="graph-heading">
      <h3 title={detail?.canonical_name}>{detail?.canonical_name || '探索进度'}</h3>
      <small>{detail ? [states[detail.route_state],...tags].filter(Boolean).join(' · ') :
        graph.cross_links ? '已问与跨层共现' : '仅看下钻记录'}</small>
    </div>
    <p>{graph.filtered ? '按探索次数选取前 ' + graph.nodes.length + ' 个概念。切换层级可查看其他目标。'
      : '实心圈已掌握，虚线圈是路线目标，空心圈是一跳关联。'}</p>
    <div className="route-levels">
      <button aria-pressed={!route.level_index} onClick={() => change(null)}>全览</button>
      {graph.levels?.map(l => <button key={l.level_index} aria-pressed={l.level_index === route.level_index}
        title={l.status === 'passed' ? '已通过' : '本层完成进度'} onClick={() => change(l.level_index)}>
        <b>L{l.level_index}</b> {l.checkpoint_score ?? 0}/3
        <i style={{width: Math.min(100,(l.checkpoint_score || 0)*100/3) + '%'}} />
      </button>)}
    </div>
  </div>
}
