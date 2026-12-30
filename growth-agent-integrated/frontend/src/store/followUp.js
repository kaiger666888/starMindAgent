import * as api from '../api/client.js'
import { addChildLayer, clearInflight, findNode, getCurrentLayer, getState, updateLayer } from './qaStore.js'

// A second EventSource may start another generation. Stop on network errors,
// and never let an obsolete reader release a different layer's lock.
export function subscribeChild(id) {
  const patch = next => updateLayer(id, next)
  function finish(error) {
    patch({ loading: false, ...(error ? { error } : {}) })
    if (getState().inflight === id) clearInflight()
  }
  try {
    return api.subscribeStream(id, {
      answer_delta: ev => patch({ answer: (findNode(id)?.answer || '') + ev.text }),
      status: ev => patch({ status: ev.status }),
      concepts: ev => patch({ concepts: ev.concepts }),
      concept_candidates: ev => patch({ candidates: [...(findNode(id)?.candidates || []), ...ev.concepts] }),
      search_sources: ev => patch({ searchSources: ev.sources }),
      layer_summary: ev => patch({ layer_summary: ev.layer_summary }),
      done: () => finish(),
      error: ev => finish(ev.message || '生成失败'),
      _onerror: stream => {
        stream.close()
        finish('连接中断，请检查已有回答后再重问')
      },
    })
  } catch (error) {
    finish('无法连接回答服务')
    throw error
  }
}

const pending = new Set()

// Reading pane and map share the same confirmed action. The active parent may
// change while the POST is in flight, in which case do not attach to a new tree.
export async function askChild(parentId, input, { selection, sourceConceptId, fromConceptId } = {}) {
  const question = input.trim()
  const sid = getState().activeSessionId
  const stillHere = () => getCurrentLayer()?.qa_id === parentId && getState().activeSessionId === sid
  if (!parentId || !question || !stillHere() || getState().inflight || pending.has(parentId)) {
    throw new Error('无法在当前层创建问题')
  }
  pending.add(parentId)
  try {
    const id = sourceConceptId || 'local_ask_' + Date.now()
    const child = await api.drillDown(parentId, id, question, 'ask', selection, fromConceptId)
    if (!child?.qa_id || (child.parent_qa_id && child.parent_qa_id !== parentId) ||
        (sid && child.session_id && child.session_id !== sid)) throw new Error('回答来源不匹配')
    if (!stillHere() || getState().inflight) return
    addChildLayer(parentId, {
      qa_id: child.qa_id, question: child.question || question, answer: '',
      status: 'generating', concepts: [], layer_summary: '', loading: true,
      context: child.context || null, origin: 'ask', sourceConceptId,
    })
    subscribeChild(child.qa_id)
    return child.qa_id
  } finally {
    pending.delete(parentId)
  }
}
