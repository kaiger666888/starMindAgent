import { useEffect, useMemo, useRef, useState } from 'react'
import { getCurrentLayer, takeRestoredGraph, useStore } from '../../store/qaStore'
import * as api from '../../api/client'
import { groupedGraph, changeGroups } from './grouping'
import { EMPTY, includeLayer, suggestionsFor } from './model'

// Briefly wait for the edges before painting the local terms twice.
// Slow or unavailable graphs must never block reading the layer itself.
const LAYER_FALLBACK_MS = 140

export function useGraph(scope) {
  const sid = useStore(s => s.activeSessionId)
  const qaId = useStore(s => s.currentPath.at(-1))
  // updateLayer patches the existing tree. Subscribe to the concepts array
  // and the end of a concept-less stream, never to individual text deltas.
  const concepts = useStore(() => getCurrentLayer()?.concepts)
  const loadingEmpty = useStore(() => {
    const layer = getCurrentLayer()
    return !!layer?.loading && !layer.concepts?.length
  })
  const [route, setRoute] = useState(null)
  const [revision, setRevision] = useState(0)
  const [result, setResult] = useState({})
  const pendingRead = useRef(null)
  const uid = localStorage.getItem('starMindAgent.uid') || 'default'
  const currentRoute = route?.sid === sid ? route : null
  const global = !currentRoute && scope === 'global'
  const key = currentRoute ? 'route:' + currentRoute.project_id + ':' + currentRoute.level_index
    : global ? 'global:' + uid : sid
  const layerId = global || currentRoute ? null : qaId
  const layerConcepts = layerId ? concepts : null
  const awaiting = layerId && loadingEmpty

  useEffect(() => {
    setRoute(null)
    const onRoute = ({ detail }) => {
      if (detail?.project_id) setRoute({ ...detail, sid })
    }
    window.addEventListener('starmind:routeGraphView', onRoute)
    return () => window.removeEventListener('starmind:routeGraphView', onRoute)
  }, [sid])

  useEffect(() => {
    if (!key) {
      setResult({})
      return
    }
    let live = true
    const controller = new AbortController()
    const { signal } = controller
    const deadline = setTimeout(() => controller.abort(), api.GRAPH_READ_MS)
    const read = { key, commits:[] }
    pendingRead.current = read
    // The session dictionary is still searchable during a same-session
    // switch. Its neighbours may predate the new answer or its final SSE.
    setResult(old => old.key === key && old.graph
      ? { ...old, loading:true, partial:false } : { key, loading:true })
    const fallback = layerConcepts?.length ? setTimeout(() => {
      if (live) setResult(old => old.key === key && old.loading &&
        (!old.graph || old.layerId !== layerId || old.layerConcepts !== layerConcepts)
        ? { ...old, partial: true } : old)
    }, LAYER_FALLBACK_MS) : null
    // Only a surviving effect should consume the one-shot snapshot (including
    // during a StrictMode mount) or dispatch a read for an abandoned scope.
    const load = Promise.resolve().then(() => {
      if (!live) return
      if (currentRoute) return api.getProjectRouteGraph(currentRoute.project_id,currentRoute.level_index,signal)
      if (global) return api.getGlobalGraph(uid,signal)
      return takeRestoredGraph(sid) || api.getGraph(sid,undefined,signal)
    })
    load.then(graph => {
      if (!live) return
      clearTimeout(fallback)
      if (!Array.isArray(graph?.nodes) || !Array.isArray(graph.edges) ||
          (!global && !currentRoute && graph.session_id && graph.session_id !== sid)) {
        setResult({ key, error: currentRoute ? '路线尚未生成' : '无法读取概念图' })
        return
      }
      // This fetch may have started before a PUT finished. Reapplying
      // confirmed edits by merge ID also works if the response includes them.
      for (const {pair,undo} of read.commits) graph = changeGroups(graph,pair,undo)
      setResult({ key, graph, layerId, layerConcepts })
    }).catch(() => {
      clearTimeout(fallback)
      if (live) setResult({ key, error: signal.aborted ? '读图超时' : '读取概念图失败' })
    }).finally(() => {
      clearTimeout(deadline)
      if (pendingRead.current === read) pendingRead.current = null
    })
    return () => {
      live = false
      clearTimeout(deadline)
      controller.abort()
      if (pendingRead.current === read) pendingRead.current = null
      clearTimeout(fallback)
    }
  }, [key, sid, uid, global, currentRoute, layerId, layerConcepts, awaiting, revision])

  const data = key && result.key === key ? result : {}
  const refreshingLayer = !!(data.graph && layerConcepts?.length &&
    (data.layerId !== layerId || data.layerConcepts !== layerConcepts))
  const ready = data.graph || data.partial || data.error
  const graph = useMemo(() => ready ? groupedGraph(includeLayer(data.graph || EMPTY, layerConcepts)) : EMPTY,
    [ready, data.graph, layerConcepts])
  function changed(pair, undo) {
    if (pendingRead.current?.key === sid) pendingRead.current.commits.push({pair,undo})
    setResult(old => old.key === sid && old.graph ? { ...old, graph:changeGroups(old.graph,pair,undo) } : old)
  }
  return {
    refreshingLayer, defer:refreshingLayer && !data.partial,
    changed, key, sid, qaId, graph, route: currentRoute, loading: !!key && !data.error && (!data.graph || !!data.loading),
    changeLevel: index => setRoute(old => old && old.level_index !== index ? { ...old,level_index:index } : old),
    error: data.error, retry: () => setRevision(r => r + 1), exitRoute: () => setRoute(null),
  }
}

// A model request belongs to the session until it settles, even when its
// panel or the entire exploration view has been unmounted. Only store work
// in flight, never a persistent cache of past questions or suggestions.
const generating = new Map()

export function useSuggestions(sid, graph) {
  const [result, setResult] = useState({})
  const [task, setTask] = useState(() => generating.get(sid))
  useEffect(() => {
    setResult({})
    setTask(generating.get(sid))
  }, [sid])

  useEffect(() => {
    if (!task || task.sid !== sid) return
    let live = true
    task.promise.then(outcome => {
      if (!live) return
      setResult(old => outcome.error ? { ...old, ...outcome } : outcome)
      setTask(null)
    })
    return () => { live = false }
  }, [sid,task])

  function generate(seedId) {
    if (!sid || generating.has(sid)) return
    const promise = api.extendDomainGraph(sid,1,seedId).then(response => {
      if (response?.session_id !== sid || response.error || !Array.isArray(response.extensions)) {
        throw new Error('联想不可用')
      }
      return { sid, response, seedId }
    }).catch(error => ({
      sid, error: error.name === 'TimeoutError'
        ? '联想响应超时，模型可能已运行。' : '生成联想失败，请稍后再试',
    })).finally(() => generating.delete(sid))
    const job = { sid, seedId, promise }
    generating.set(sid,job)
    setTask(job)
    setResult(old => ({ ...(old.sid === sid ? old : {}), sid, error:null, muted:false }))
  }

  const pending = !!task && task.sid === sid
  const current = result.sid === sid ? result : {}
  const graphPart = useMemo(() => suggestionsFor(graph, current.response, sid, current.seedId),
    [graph, current.response, sid, current.seedId])
  const note = current.response && !graphPart.nodes.length
    ? current.response.note || '暂未找到能确认来源的新建议。' : ''
  return {
    ...current, pending, pendingSeed:pending ? task.seedId : undefined, graph: graphPart, generate, note,
    hide: hidden => setResult(old => ({ ...old, hidden })),
    dismiss: () => setResult(old => ({ ...old, muted:true })),
  }
}
