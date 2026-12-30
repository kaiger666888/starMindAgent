import React, { useEffect, useRef, useState } from 'react'
import { changeGraphGroup } from '../../api/client'
import { Icon } from './Icon'
import { pairTitles } from './grouping'

const idle = { active:false, ids:[], pending:false }

export function useOrganizer(source, enabled) {
  const { sid, qaId, graph, changed } = source
  const [state,set] = useState(idle)
  // A PUT belongs to a session, not to the lifetime of the overview. A
  // reader can close the map, open another layer and return before it settles.
  const requests = useRef(new Map())
  useEffect(() => {
    const task = requests.current.get(sid)
    set(task ? { ...idle,task,pending:true } : idle)
  }, [enabled,sid,qaId])

  function cancel() {
    set(old => old.pending ? old : idle)
  }
  function start() {
    if (enabled && !requests.current.has(sid)) set({ ...idle, active:true })
  }
  function pick(id) {
    if (!enabled || requests.current.has(sid)) return
    const node = graph.nodes.find(n => n.concept_id === id)
    if (!node || node.suggestion) return
    set(old => {
      if (node.group) return { ...old, active:true, error:'此项已合并，请先撤销原分组。' }
      const ids = old.ids.includes(id) ? old.ids.filter(x=>x!==id) : [...old.ids,id]
      if (ids.length > 2) return { ...old, error:'已选两项，点选原项可以取消选择。' }
      return { ...idle, active:true, ids }
    })
  }
  async function submit(undoPair) {
    if (!enabled || requests.current.has(sid) || source.loading) return
    const [a,b] = state.ids
    if (!undoPair && (!a || !b || a === b)) return
    const task = {}
    requests.current.set(sid,task)
    set({ ...state,task,pending:true,error:null })
    try {
      const result = await changeGraphGroup(sid,undoPair || { survivor_id:a, absorbed_id:b },!!undoPair)
      changed(undoPair || result,!!undoPair)
      set(old => old.task === task
        ? { ...idle, message:undoPair ? '已撤销合并' : '已合并显示' } : old)
    } catch {
      set(old => old.task === task
        ? { ...old, task:null, pending:false, error:'未确认结果，请刷新图后重试。' } : old)
    } finally {
      requests.current.delete(sid)
    }
  }
  return {
    ...state, enabled, cancel, start, pick, submit,
    swap:() => set(old => ({ ...old, ids:[...old.ids].reverse() })),
  }
}

export function OverviewNote({ organizer, graph, detail, retry, peerCount, openPeers, expanded }) {
  const { ids, active, pending, error, message, enabled } = organizer
  const [keep,absorb] = pairTitles(...ids.map(id => graph.nodes.find(n => n.concept_id === id)))
  const pair = detail ? detail.group : graph.display_merges?.at(-1)
  const description = pair ? pair.second + ' → ' + pair.first : ''
  const status = error || (pending ? '正在保存…' : message)
  const refresh = error && <button onClick={() => { organizer.cancel(); retry() }}>刷新图</button>
  return <div className={'graph-overview' + (active ? ' graph-organizing' : '')}>
    {active ? <>
      <div className="graph-pair" aria-live="polite">
        <span title={keep}>保留 · {keep || '先选一项'}</span>
        <button aria-label="交换保留方向" disabled={ids.length !== 2 || pending} onClick={organizer.swap}>
          <Icon name="swap" />
        </button>
        <span title={absorb}>并入 · {absorb || '再选一项'}</span>
      </div>
      <p role="status">{status || '仅合并本图显示，保留原文、理解记录和卡片。'}</p>
      <div className="graph-foot">
        <button disabled={pending} onClick={organizer.cancel}>取消</button>
        {refresh}
        <button className="graph-primary" disabled={ids.length !== 2 || pending}
          onClick={() => organizer.submit()}>确认合并</button>
      </div>
    </> : <>
      <div className="graph-heading">
        <h3 title={detail?.canonical_name}>{detail?.canonical_name || (enabled ? '本会话' : '全局概念')}</h3>
        <small>{graph.nodes.length} 个概念 · {graph.edges.length} 条关系</small>
      </div>
      <p role="status">{status || (detail ? [
        detail.understood && '已理解', '探索 ' + (detail.explore_count || 0) + ' 次',
        detail.aliases?.length && '别名 ' + detail.aliases.join('、'),
      ].filter(Boolean).join(' · ') : '滚轮缩放，拖动可调整位置。搜索可直接定位。')}</p>
      <div className="graph-foot">
        {refresh}
        <span title={description}>{description || (enabled ? '图上合并可撤销' : '全局视图只读')}</span>
        {!!peerCount && <button aria-expanded={expanded} onClick={openPeers}>
          相邻概念 {peerCount}<Icon name="right" />
        </button>}
        {enabled && pair && <button onClick={() => organizer.submit(pair)} disabled={pending}>撤销合并</button>}
      </div>
    </>}
  </div>
}
