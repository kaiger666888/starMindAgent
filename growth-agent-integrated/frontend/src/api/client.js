// 后端 API 客户端：QAStep 状态机三个出口 + concept 服务。
// 严格对应后端路由 app/api/routes_*.py

const BASE = ''  // 通过 vite proxy 转发到 :8000

export async function startQA(question, sessionId, domainTag, userId) {
  const res = await fetch(`${BASE}/qa/start`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question, session_id: sessionId, domain_tag: domainTag, user_id: userId }),
  })
  if (!res.ok) throw new Error(`start failed: ${res.status}`)
  return res.json()
}

// SSE 流式订阅 answer_delta / status / concepts / done
export function subscribeStream(qaId, handlers) {
  const es = new EventSource(`${BASE}/qa/${qaId}/stream`)
  es.onmessage = (e) => {
    const ev = JSON.parse(e.data)
    const h = handlers[ev.type]
    if (h) h(ev, es)
    if (ev.type === 'done' || ev.type === 'error') es.close()
  }
  es.onerror = () => {
    // 网络断开：harness 凭 last-event-id 重连，前端丢弃本地未确认内容
    if (handlers._onerror) handlers._onerror(es)
  }
  return es
}

// 出口1：点击概念下钻（mode="ask" = 针对性提问，问题原样作子层，不走概念包装）
// selection：就选段提问时用户选中的原文（推理语境注入，不落库）
export async function drillDown(parentQaId, conceptId, question, mode, selection, fromConceptId) {
  const res = await fetch(`${BASE}/qa/${parentQaId}/drilldown`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    // Only the creation acknowledgement has a deadline. The stream has its
    // own lifetime and must never be restarted automatically after a timeout.
    signal: mode === 'ask' ? AbortSignal.timeout?.(45000) : undefined,
    body: JSON.stringify({ concept_id: conceptId, question, mode, selection,
      from_concept_id: fromConceptId && fromConceptId !== conceptId ? fromConceptId : undefined }),
  })
  if (!res.ok) throw new Error(`drilldown failed: ${res.status}`)
  return res.json()
}

// 出口2：回上层（栈式回退，状态保留）
export async function rollback(targetQaId) {
  const res = await fetch(`${BASE}/qa/${targetQaId}/rollback`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ target_qa_id: targetQaId }),
  })
  if (!res.ok) throw new Error(`rollback failed: ${res.status}`)
  return res.json()
}

// 重问：修改问题并 in-place 重新生成本层回答（生成出错/不满意时用）
export async function reask(qaId, question) {
  const res = await fetch(`${BASE}/qa/${qaId}/reask`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question }),
  })
  if (!res.ok) throw new Error(`reask failed: ${res.status}`)
  return res.json()
}

// concept 服务
export const GRAPH_READ_MS = 20000

export async function getGraph(sessionId, originFilter, signal = AbortSignal.timeout?.(GRAPH_READ_MS)) {
  const res = await fetch(`${BASE}/concept/graph`, {
    method: 'POST', signal,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ session_id: sessionId, origin_filter: originFilter }),
  })
  if (!res.ok) throw new Error('graph failed: ' + res.status)
  return res.json()
}

export async function incrementExplore(conceptId) {
  const res = await fetch(`${BASE}/concept/explore`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ concept_id: conceptId }),
  })
  return res.json()
}

// 手动勾选/取消概念已理解（左边栏概念汇总 check 框）
export async function setUnderstood(conceptId, understood) {
  const res = await fetch(`${BASE}/concept/${conceptId}/understood?understood=${!!understood}`, { method: 'PATCH' })
  if (!res.ok) throw new Error(`set understood failed: ${res.status}`)
  return res.json()
}

// PUT is the session display contract. Never fall back to a global POST when
// an older backend does not support it.
export async function changeGraphGroup(sid, pair, undo = false) {
  if (!sid) throw new Error('缺少会话')
  const action = undo ? 'undo' : 'merge'
  const res = await fetch(BASE + '/concept/' + action + '?session_id=' + encodeURIComponent(sid), {
    method: 'PUT',
    signal: AbortSignal.timeout?.(20000),
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(undo ? { merge_id: pair.merge_id } : { id_a: pair.survivor_id, id_b: pair.absorbed_id }),
  })
  if (!res.ok) throw new Error('无法整理本会话的概念图')
  const data = await res.json()
  if (undo ? !data.ok || (data.merge_id && data.merge_id !== pair.merge_id)
    : !data.merge_id || data.survivor_id !== pair.survivor_id || data.absorbed_id !== pair.absorbed_id) {
    throw new Error('未能确认整理结果')
  }
  return data
}

// —— 概念图增强 ——
export async function getGlobalGraph(userId, signal) {
  const url = userId ? `${BASE}/concept/global?user_id=${encodeURIComponent(userId)}` : `${BASE}/concept/global`
  const res = await fetch(url, { signal })
  if (!res.ok) throw new Error(`global graph failed: ${res.status}`)
  return res.json()
}

export async function extendDomainGraph(sessionId, hops = 1, seedId) {
  const query = new URLSearchParams({ session_id:sessionId, hops })
  if (seedId) query.set('seed_id', seedId)
  const res = await fetch(`${BASE}/concept/extend?${query}`, { method: 'POST', signal: AbortSignal.timeout?.(45000) })
  if (!res.ok) throw new Error(`extend graph failed: ${res.status}`)
  return res.json()
}

export async function getConceptHistory(conceptId) {
  const res = await fetch(`${BASE}/concept/${conceptId}/history`)
  if (!res.ok) throw new Error(`history failed: ${res.status}`)
  return res.json()
}

export async function correctAnnotation(qaId, conceptId, action) {
  const res = await fetch(`${BASE}/concept/correct`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ qa_id: qaId, concept_id: conceptId, action }),
  })
  if (!res.ok) throw new Error(`correct failed: ${res.status}`)
  return res.json()
}

// 手动勾选/取消勾选某层学习完成度（左边栏 check 框）
export async function setChecked(qaId, checked) {
  const res = await fetch(`${BASE}/qa/${qaId}/checked?checked=${!!checked}`, { method: 'PATCH' })
  if (!res.ok) throw new Error(`set checked failed: ${res.status}`)
  return res.json()
}

// 删除一个探索层（后端级联删全部子层）
export async function deleteLayer(qaId) {
  const res = await fetch(`${BASE}/qa/${qaId}`, { method: 'DELETE' })
  if (!res.ok) throw new Error(`delete layer failed: ${res.status}`)
  return res.json()
}

// —— 学习记忆 ——
// startQA 已支持 user_id（后端 QAStartRequest.user_id），这里补传
export async function startQAWithUser(question, userId, domainTag) {
  const res = await fetch(`${BASE}/qa/start`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question, user_id: userId, domain_tag: domainTag }),
  })
  if (!res.ok) throw new Error(`start failed: ${res.status}`)
  return res.json()
}

export async function listSessions(userId, limit = 50) {
  const res = await fetch(`${BASE}/memory/users/${userId}/sessions?limit=${limit}`)
  if (!res.ok) throw new Error(`list sessions failed: ${res.status}`)
  return res.json()
}

export async function getSessionDetail(sessionId) {
  const res = await fetch(`${BASE}/memory/sessions/${sessionId}`)
  if (!res.ok) throw new Error(`session detail failed: ${res.status}`)
  return res.json()
}

// 删除一次学习足迹（探索树步骤 + 概念图边级联；材料/概念节点保留）
export async function deleteSession(sessionId) {
  const res = await fetch(`${BASE}/memory/sessions/${sessionId}`, { method: 'DELETE' })
  if (!res.ok) throw new Error(`delete session failed: ${res.status}`)
  return res.json()
}

// 恢复会话:并发取 session 详情(steps) + 概念图(概念详情),
// 合并成 { session_id, steps, conceptsById } 供 store 重建探索树。
// steps 只含 extracted_concept_ids,概念名/别名/explore_count 需从 graph 补全。
export async function resumeSession(sessionId) {
  const [detail, response] = await Promise.all([
    getSessionDetail(sessionId),
    getGraph(sessionId).catch(() => null),
  ])
  if (detail.session_id !== sessionId) throw new Error('会话信息不匹配')
  const belongs = !response?.session_id || response.session_id === sessionId
  // Older responses may only include names. Wait for a complete graph to draw.
  const valid = belongs && Array.isArray(response?.nodes)
  const graph = valid && Array.isArray(response.edges) ? response : null
  const conceptsById = Object.create(null)
  const nodes = valid ? response.nodes : []
  for (const n of nodes) {
    conceptsById[n.concept_id] = {
      concept_id: n.concept_id,
      name: n.canonical_name,
      canonical_name: n.canonical_name,
      aliases: n.aliases || [],
      explore_count: n.explore_count || 0,
      understood: !!n.understood,
    }
  }
  return {
    session_id: detail.session_id,
    steps: detail.steps || [],
    conceptsById,
    graph,
  }
}

// -- 结构化导出：一次学习 -> md 手账 / json 备份（附件下载） --
export async function exportSession(sessionId, format = 'md') {
  const res = await fetch(`${BASE}/memory/sessions/${sessionId}/export?format=${format}`)
  if (!res.ok) throw new Error(`export failed: ${res.status}`)
  return res.blob()
}

// Blob 触发浏览器下载（文件名取自 Content-Disposition 的 RFC 5987 编码）
export function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 2000)
}

// —— 学习数据推送：手动触发一次快照备份 + webhook 日报（每日定时由后端 worker 负责）——
export async function pushNow() {
  const res = await fetch(`${BASE}/sync/push`, { method: 'POST' })
  if (!res.ok) throw new Error(`push failed: ${res.status}`)
  return res.json()
}

export async function getProfile(userId) {
  const res = await fetch(`${BASE}/memory/users/${userId}/profile`)
  if (!res.ok && res.status !== 404) throw new Error(`get profile failed: ${res.status}`)
  return res.status === 404 ? null : res.json()
}

export async function refreshProfile(userId, force = false) {
  const res = await fetch(
    `${BASE}/memory/users/${userId}/profile/refresh?force=${force}`,
    { method: 'POST' },
  )
  if (!res.ok) throw new Error(`refresh profile failed: ${res.status}`)
  return res.json()
}

// —— 学习材料导入 ——
export async function importMarkdown(userId, title, content) {
  const res = await fetch(`${BASE}/learning/import`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ user_id: userId, title, content }),
  })
  if (!res.ok) throw new Error(`import failed: ${res.status}`)
  return res.json()
}

export async function uploadMarkdown(userId, file) {
  const fd = new FormData()
  fd.append('file', file)
  const res = await fetch(`${BASE}/learning/upload?user_id=${encodeURIComponent(userId)}`, {
    method: 'POST', body: fd,
  })
  if (!res.ok) throw new Error(`upload failed: ${res.status}`)
  return res.json()
}

export async function listMaterials(userId) {
  const res = await fetch(`${BASE}/learning/materials?user_id=${encodeURIComponent(userId)}`)
  if (!res.ok) throw new Error(`list materials failed: ${res.status}`)
  return res.json()
}

export async function getMaterial(materialId) {
  const res = await fetch(`${BASE}/learning/materials/${materialId}`)
  if (!res.ok) throw new Error(`get material failed: ${res.status}`)
  return res.json()
}

// —— 记忆卡片复习（盲 check）——
// 复习范围过滤：sessionId 给定 → 只取该问答档案的卡；null = 全部卡片
function scopeQuery(sessionId, baseQuery = '') {
  if (!sessionId) return baseQuery
  const sep = baseQuery ? '&' : '?'
  return `${baseQuery}${sep}session_id=${encodeURIComponent(sessionId)}`
}

// 今日到期复习队列（active 且 due_at<=now，按 due_at 升序）
export async function dueCards(userId, limit = 50, sessionId = null) {
  const res = await fetch(`${BASE}/memory/cards/users/${userId}/due${scopeQuery(sessionId, `?limit=${limit}`)}`)
  if (!res.ok) throw new Error(`due cards failed: ${res.status}`)
  return res.json()
}

// 复习进度统计（进度区数据源）
export async function reviewProgress(userId, sessionId = null) {
  const res = await fetch(`${BASE}/memory/cards/users/${userId}/progress${scopeQuery(sessionId)}`)
  if (!res.ok) throw new Error(`review progress failed: ${res.status}`)
  return res.json()
}

// 全部卡片（含归档，卡片库区数据源）
export async function allCards(userId, limit = 200, sessionId = null) {
  const res = await fetch(`${BASE}/memory/cards/users/${userId}/all${scopeQuery(sessionId, `?limit=${limit}`)}`)
  if (!res.ok) throw new Error(`all cards failed: ${res.status}`)
  return res.json()
}

// 阅读区选中文字 → 主动建卡（同步返回卡片）
export async function cardFromSelection(userId, selectedText, qaId, conceptId, question) {
  const res = await fetch(`${BASE}/memory/cards/users/${userId}/from-selection`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      selected_text: selectedText,
      qa_id: qaId || null,
      concept_id: conceptId || null,
      question: question || null,
    }),
  })
  if (!res.ok) throw new Error(`card from selection failed: ${res.status}`)
  return res.json()
}

// 盲 check 评分：understood（streak+1，连续3天归档）/ forgot / retry（重置，次日再到期）
export async function gradeCard(cardId, grade) {
  const res = await fetch(`${BASE}/memory/cards/${cardId}/grade`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ grade }),
  })
  if (!res.ok) throw new Error(`grade card failed: ${res.status}`)
  return res.json()
}

// 删除卡片
export async function deleteCard(cardId) {
  const res = await fetch(`${BASE}/memory/cards/${cardId}`, { method: 'DELETE' })
  if (!res.ok) throw new Error(`delete card failed: ${res.status}`)
  return res.json()
}

// —— 工程导入（Phase 2：zip/本地目录 → 零 LLM 摄取；进度可查/可取消/失败可重试）——
export async function importProjectZip(userId, file) {
  const fd = new FormData()
  fd.append('file', file)
  const res = await fetch(`${BASE}/learning/import-project?user_id=${encodeURIComponent(userId)}`, {
    method: 'POST', body: fd,
  })
  if (!res.ok) throw new Error(`import project failed: ${res.status}`)
  return res.json()
}

export async function importProjectLocal(userId, path, name) {
  const res = await fetch(`${BASE}/learning/import-project-local`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ user_id: userId, path, name }),
  })
  if (!res.ok) throw new Error(`import local project failed: ${res.status}`)
  return res.json()
}

export async function getProjectStatus(projectId) {
  const res = await fetch(`${BASE}/learning/projects/${projectId}/status`)
  if (!res.ok) throw new Error(`project status failed: ${res.status}`)  // 404 等；202/200 均带状态体
  return res.json()
}

export async function cancelProject(projectId) {
  const res = await fetch(`${BASE}/learning/projects/${projectId}/cancel`, { method: 'POST' })
  if (!res.ok) throw new Error(`cancel project failed: ${res.status}`)
  return res.json()
}

export async function retryProject(projectId) {
  const res = await fetch(`${BASE}/learning/projects/${projectId}/retry`, { method: 'POST' })
  if (!res.ok) throw new Error(`retry project failed: ${res.status}`)
  return res.json()
}

export async function listProjects(userId) {
  const res = await fetch(`${BASE}/learning/projects?user_id=${encodeURIComponent(userId)}`)
  if (!res.ok) throw new Error(`list projects failed: ${res.status}`)
  return res.json()
}

// —— 探索路线（Phase 5：导入完成后自动生成的 R1–R5 四层引导路线）——
// 404 → return null：路线未生成是合法进行中状态（面板显示「路线规划中…」），
// 与既有「抛错」风格有意不同 —— 面板挂载时查一次 + start 后刷新，不做轮询（防 404 噪声）。
export async function getProjectRoute(projectId) {
  const res = await fetch(`${BASE}/learning/projects/${projectId}/route`)
  if (res.status === 404) return null
  if (!res.ok) throw new Error(`get route failed: ${res.status}`)
  return res.json()
}

// start=drilldown：点层级卡问题 → 对父锚（L0 报告根 / 上一层根）fork 子层。
// 409/422 的 detail 透传给调用方 alert（前置未满足 / 超探索深度）。
export async function startRouteLevel(projectId, levelIndex, questionIndex = 0, questionText) {
  const res = await fetch(`${BASE}/learning/projects/${projectId}/route/levels/${levelIndex}/start`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question_index: questionIndex, question_text: questionText || null }),
  })
  if (!res.ok) {
    let detail = `start route level failed: ${res.status}`
    try {
      const body = await res.json()
      if (body && body.detail) detail = body.detail
    } catch { /* 非 JSON 错误体，保留状态码文案 */ }
    throw new Error(detail)
  }
  return res.json()
}

// ==== 学习闭环（Phase 6）追加段 ====

// 补救下钻（建议而非闸门）：对未过层根 fork 1 个补救子层（幂等，二次 already_created）。
// 409（层未启动）/ 422（超深度）detail 透传，同 startRouteLevel 风格。
export async function remediateRouteLevel(projectId, levelIndex) {
  const res = await fetch(`${BASE}/learning/projects/${projectId}/route/levels/${levelIndex}/remediate`, {
    method: 'POST',
  })
  if (!res.ok) {
    let detail = `remediate failed: ${res.status}`
    try {
      const body = await res.json()
      if (body && body.detail) detail = body.detail
    } catch { /* 非 JSON 错误体，保留状态码文案 */ }
    throw new Error(detail)
  }
  return res.json()
}

// 按需生成路线记忆卡片（默认只处理 passed 层；幂等，二次 created=0）。
export async function generateRouteCards(projectId, levelIndex = null) {
  const res = await fetch(`${BASE}/learning/projects/${projectId}/route/cards`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ level_index: levelIndex }),
  })
  if (!res.ok) throw new Error(`generate route cards failed: ${res.status}`)
  return res.json()
}

// 概念图路线视图（404 → null，照 getProjectRoute 风格：路线未生成是合法态）。
export async function getProjectRouteGraph(projectId, level = null, signal) {
  const qs = level != null ? `?level=${level}` : ''
  const res = await fetch(`${BASE}/learning/projects/${projectId}/route/graph${qs}`, { signal })
  if (res.status === 404) return null
  if (!res.ok) throw new Error(`get route graph failed: ${res.status}`)
  return res.json()
}
