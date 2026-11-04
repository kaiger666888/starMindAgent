import React, { useState, useEffect, useRef, useCallback } from 'react'
import * as api from '../api/client'

// 状态徽标（ORCH-3 枚举）：pending 灰「未开始」/ active 蓝「进行中」/ passed 绿「已通过」
const STATUS_META = {
  pending: { label: '未开始', color: 'var(--ink-faint)', border: 'var(--rule)' },
  active: { label: '进行中', color: 'var(--active)', border: 'var(--active)' },
  passed: { label: '已通过', color: 'var(--done)', border: 'var(--done)' },
}

// L4 主线是学习者自拟问题（R2）：q_type=='learner' 渲染输入框替代点击
function isLearnerPrimary(q) {
  return q.role === 'primary' && q.q_type === 'learner'
}

export default function ProjectRoutePanel({ projectId, name }) {
  const [route, setRoute] = useState(null)        // null=尚未拉取；false=后端 404（未生成）
  const [missing, setMissing] = useState(false)   // 路线未生成是合法进行中状态
  const [busyKey, setBusyKey] = useState(null)    // inflight 防双击：`${levelIndex}:${index}`
  const [learnerText, setLearnerText] = useState('')  // L4 自拟问题输入
  const [openTeasers, setOpenTeasers] = useState({})  // P6 fading 降档：折叠的 teaser 手动展开
  const alive = useRef(true)
  useEffect(() => () => { alive.current = false }, [])

  // 挂载即查一次（404 → 「路线规划中…」，不弹错、不轮询 —— 计划 Risk 6）
  useEffect(() => {
    let localAlive = true
    api.getProjectRoute(projectId).then((r) => {
      if (!localAlive) return
      if (r == null) setMissing(true)
      else setRoute(r)
    }).catch((err) => {
      console.error('[ProjectRoutePanel] 路线查询失败:', err)
      if (localAlive) setMissing(true)
    })
    return () => { localAlive = false }
  }, [projectId])

  // onStart：busy 守卫 → startRouteLevel → 派发事件（TreeView 树内生长）→ 刷新徽标
  const onStart = useCallback(async (levelIndex, questionIndex, questionText) => {
    const key = `${levelIndex}:${questionIndex}`
    if (busyKey) return  // inflight 防双击
    setBusyKey(key)
    try {
      const res = await api.startRouteLevel(projectId, levelIndex, questionIndex, questionText)
      window.dispatchEvent(new CustomEvent('starmind:routeLevelStart', { detail: res }))
      if (questionText) setLearnerText('')  // L4 自拟问题提交成功后清空输入
      // 重新拉取：该层翻「进行中」、问题行翻 ✓
      const r = await api.getProjectRoute(projectId)
      if (alive.current && r) setRoute(r)
    } catch (err) {
      // 409（前置未满足/报告根缺失）/ 422（超深度）detail 透传
      alert(`无法启动这一题：${err.message}`)
    } finally {
      if (alive.current) setBusyKey(null)
    }
  }, [projectId, busyKey])

  // ==== P6 学习闭环追加（RTE-04/05 + CLO-02）：补救 / 生成卡片 / 图视图 ====

  // 补救下钻（建议而非闸门）：幂等，二次 already_created
  const onRemediate = useCallback(async (levelIndex) => {
    try {
      const res = await api.remediateRouteLevel(projectId, levelIndex)
      alert(res.already_created ? '补救子层已存在（不重复创建）' : '补救子层已创建，沿树继续下钻即可')
      const r = await api.getProjectRoute(projectId)
      if (alive.current && r) setRoute(r)
    } catch (err) {
      alert(`补救失败：${err.message}`)
    }
  }, [projectId])

  // 按需生成路线记忆卡片（只对 passed 层开放；幂等，二次 created=0）
  const onGenCards = useCallback(async (levelIndex) => {
    try {
      const res = await api.generateRouteCards(projectId, levelIndex)
      const lv = (res.per_level || []).find((p) => p.level_index === levelIndex)
      const extra = lv && lv.shortfall ? `（配额缺 ${lv.shortfall}，素材不足部分跳过）` : ''
      alert(`已生成 ${res.created} 张路线卡片${extra}`)
    } catch (err) {
      alert(`卡片生成失败：${err.message}`)
    }
  }, [projectId])

  // 概念图路线视图：派发事件由 ConceptGraph overlay 接收（既有三视图零改动）
  const onShowGraph = useCallback((levelIndex) => {
    window.dispatchEvent(new CustomEvent('starmind:routeGraphView', {
      detail: { project_id: projectId, level_index: levelIndex },
    }))
  }, [projectId])

  if (missing || !route) {
    return (
      <div style={styles.panel}>
        <div style={styles.head}>
          <span style={styles.title}>探索路线 · {name}</span>
        </div>
        <div style={styles.hint}>路线规划中…</div>
      </div>
    )
  }

  const prog = route.progress || {}
  const pct = prog.questions_total > 0 ? prog.questions_checked / prog.questions_total : 0

  return (
    <div style={styles.panel}>
      <div style={styles.head}>
        <span style={styles.title}>探索路线 · {name}</span>
        <span style={styles.plannerTag}>{route.planner === 'template' ? '模板' : 'LLM'}</span>
      </div>
      <div style={styles.layerProgRow}>
        <span style={styles.layerProgLabel}>
          {prog.levels_passed ?? 0}/4 层 · {prog.questions_checked ?? 0}/{prog.questions_total ?? 0} 题已核对
        </span>
        <span style={styles.layerProgBar}>
          <span style={{ ...styles.layerProgFill, width: `${pct * 100}%` }} />
        </span>
      </div>

      {route.levels.map((lv) => {
        const meta = STATUS_META[lv.status] || STATUS_META.pending
        return (
          <div key={lv.level_index} style={styles.levelCard}>
            <div style={styles.levelHead}>
              <span style={styles.levelTag}>L{lv.level_index}</span>
              <span style={styles.levelTitle}>{lv.title}</span>
              <span style={{ ...styles.badge, color: meta.color, borderColor: meta.border }}>
                {meta.label}
              </span>
            </div>

            {lv.target_concept_names?.length > 0 && (
              <div style={styles.chipRow}>
                {lv.target_concept_names.slice(0, 4).map((cn) => (
                  <span key={cn} style={styles.chip}>{cn}</span>
                ))}
              </div>
            )}

            {/* P6 RTE-04：建议修复（建议而非闸门，从不锁死路线） */}
            {lv.remediation && (
              <div style={styles.remediateRow}>
                <span style={styles.remediateBadge}>
                  已建补救：{lv.remediation.concept_name || '目标概念'}
                </span>
              </div>
            )}
            {!lv.remediation && lv.suggest_remediation && (
              <div style={styles.remediateRow}>
                <span style={styles.remediateBadge} title="checkpoint 3题未达 2 对">
                  建议先修复：{lv.failed_concepts?.[0] || '目标概念'}
                </span>
                <button style={styles.actionBtn} disabled={!!busyKey}
                        onClick={() => onRemediate(lv.level_index)}>补救</button>
              </div>
            )}

            {/* R5.4 级首自测 + R5.3 级尾预告：仅展示不可点（不在 3–5 引导问题预算内）
                P6 fading 降档（SC2）：fading 激活层 teaser 默认折叠（点开可看）、pretest 隐藏 */}
            {lv.teaser_question?.text && (!lv.fading?.active || openTeasers[lv.level_index]) && (
              <div style={styles.teaser} title="级尾预告">↳ {lv.teaser_question.text}</div>
            )}
            {lv.teaser_question?.text && lv.fading?.active && !openTeasers[lv.level_index] && (
              <button style={styles.teaserFolded}
                      onClick={() => setOpenTeasers((prev) => ({ ...prev, [lv.level_index]: true }))}>
                ▸ 级尾预告（引导降档中，点击展开）
              </button>
            )}
            {lv.pretest_question?.text && !lv.fading?.active && (
              <div style={styles.pretest} title="级首自测（猜错就是任务的一部分）">
                ? {lv.pretest_question.text}
              </div>
            )}

            {/* P6 层卡动作行：图（passed/active）、生成卡片（passed） */}
            {(lv.status === 'passed' || lv.status === 'active') && (
              <div style={styles.routeActions}>
                <button style={styles.actionBtn}
                        onClick={() => onShowGraph(lv.level_index)}>图</button>
                {lv.status === 'passed' && (
                  <button style={styles.actionBtn}
                          onClick={() => onGenCards(lv.level_index)}>生成卡片</button>
                )}
              </div>
            )}

            <div style={styles.qList}>
              {lv.questions.map((q) => {
                const key = `${lv.level_index}:${q.index}`
                const busy = busyKey === key
                if (isLearnerPrimary(q)) {
                  return (
                    <form key={key} style={styles.learnerRow}
                          onSubmit={(e) => {
                            e.preventDefault()
                            if (learnerText.trim()) onStart(lv.level_index, q.index, learnerText.trim())
                          }}>
                      <span style={styles.primaryTag}>主线</span>
                      <input style={styles.learnerInput} value={learnerText}
                             placeholder="输入你自己的问题"
                             onChange={(e) => setLearnerText(e.target.value)} />
                      <button type="submit" style={styles.goBtn} disabled={!learnerText.trim() || busy}>
                        {busy ? '…' : '开问'}
                      </button>
                    </form>
                  )
                }
                return (
                  <button key={key} style={styles.qRow} disabled={!!busyKey}
                          onClick={() => onStart(lv.level_index, q.index)}>
                    {q.role === 'primary' && <span style={styles.primaryTag}>主线</span>}
                    <span style={styles.qText}>{q.text}</span>
                    {q.qa_id && <span style={styles.check}>{q.checked ? '✓' : '○'}</span>}
                  </button>
                )
              })}
            </div>
          </div>
        )
      })}
    </div>
  )
}

// 视觉语言对齐 TreeView 的工程导入面板（mono 小字 + 细条 + 方章）
const styles = {
  panel: {
    marginTop: 8, padding: '8px 10px', border: '1px solid var(--rule)',
    borderRadius: 'var(--r-sm)', background: 'var(--paper)',
    fontFamily: 'var(--sans)', fontSize: 11, color: 'var(--ink-soft)',
  },
  head: { display: 'flex', alignItems: 'center', gap: 6, marginBottom: 4 },
  title: {
    fontFamily: 'var(--mono)', fontSize: 9.5, color: 'var(--ink)',
    overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', flex: 1,
  },
  plannerTag: {
    fontFamily: 'var(--mono)', fontSize: 8.5, color: 'var(--ink-faint)',
    border: '1px solid var(--rule)', borderRadius: 'var(--r-sm)', padding: '1px 5px',
  },
  hint: { lineHeight: 1.5, marginTop: 4, fontStyle: 'italic' },
  layerProgRow: { display: 'flex', alignItems: 'center', gap: 6, marginTop: 2, marginBottom: 6 },
  layerProgLabel: {
    fontFamily: 'var(--mono)', fontSize: 8.5, color: 'var(--ink-faint)',
    letterSpacing: '0.02em', flexShrink: 0,
  },
  layerProgBar: {
    flex: 1, height: 2, background: 'var(--rule-soft)', borderRadius: 1, overflow: 'hidden',
  },
  layerProgFill: { height: '100%', background: 'var(--settled)', borderRadius: 1, transition: 'width 0.4s ease' },
  levelCard: { borderTop: '1px solid var(--rule-soft)', padding: '6px 0' },
  levelHead: { display: 'flex', alignItems: 'center', gap: 6 },
  levelTag: {
    fontFamily: 'var(--mono)', fontSize: 9, color: 'var(--active)', background: 'var(--paper-soft)',
    borderRadius: 'var(--r-sm)', padding: '1px 5px', flexShrink: 0,
  },
  levelTitle: {
    fontFamily: 'var(--serif)', fontSize: 12, fontWeight: 600, color: 'var(--ink)', flex: 1,
    overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
  },
  badge: {
    fontFamily: 'var(--mono)', fontSize: 8.5, border: '1px solid',
    borderRadius: 'var(--r-sm)', padding: '1px 5px', flexShrink: 0,
  },
  chipRow: { display: 'flex', flexWrap: 'wrap', gap: 4, marginTop: 4 },
  chip: {
    fontFamily: 'var(--mono)', fontSize: 8.5, color: 'var(--ink-soft)',
    border: '1px solid var(--rule-soft)', borderRadius: 'var(--r-sm)', padding: '1px 5px',
  },
  teaser: { marginTop: 4, fontStyle: 'italic', color: 'var(--ink-faint)', lineHeight: 1.45 },
  pretest: { marginTop: 2, color: 'var(--ink-soft)', lineHeight: 1.45 },
  qList: { display: 'flex', flexDirection: 'column', gap: 2, marginTop: 4 },
  qRow: {
    display: 'flex', alignItems: 'baseline', gap: 6, textAlign: 'left', width: '100%',
    background: 'transparent', border: 'none', padding: '3px 4px', cursor: 'pointer',
    fontFamily: 'var(--sans)', fontSize: 11, color: 'var(--ink)', borderRadius: 'var(--r-sm)',
  },
  primaryTag: {
    fontFamily: 'var(--mono)', fontSize: 8.5, fontWeight: 700, color: 'var(--active)',
    border: '1px solid var(--active)', borderRadius: 'var(--r-sm)', padding: '0 4px', flexShrink: 0,
  },
  qText: { flex: 1, lineHeight: 1.4, textAlign: 'left' },
  check: { fontFamily: 'var(--mono)', fontSize: 10, color: 'var(--settled)', flexShrink: 0 },
  learnerRow: { display: 'flex', alignItems: 'center', gap: 6, padding: '3px 4px' },
  learnerInput: {
    flex: 1, padding: '3px 6px', border: '1px solid var(--rule)', borderRadius: 'var(--r-sm)',
    background: 'var(--paper-soft)', fontFamily: 'var(--serif)', fontSize: 11, color: 'var(--ink)',
    outline: 'none', minWidth: 0,
  },
  goBtn: {
    padding: '2px 8px', background: 'transparent', color: 'var(--settled)',
    border: '1px solid var(--rule)', borderRadius: 'var(--r-sm)', cursor: 'pointer',
    fontFamily: 'var(--sans)', fontSize: 10, flexShrink: 0,
  },
  // P6 学习闭环追加样式
  remediateRow: { display: 'flex', alignItems: 'center', gap: 6, marginTop: 4 },
  remediateBadge: {
    fontFamily: 'var(--mono)', fontSize: 8.5, color: '#B4544A',
    border: '1px dashed #B4544A', borderRadius: 'var(--r-sm)', padding: '1px 5px',
  },
  routeActions: { display: 'flex', gap: 4, marginTop: 4 },
  actionBtn: {
    padding: '1px 7px', background: 'transparent', color: 'var(--ink-soft)',
    border: '1px solid var(--rule)', borderRadius: 'var(--r-sm)', cursor: 'pointer',
    fontFamily: 'var(--sans)', fontSize: 10, flexShrink: 0,
  },
  teaserFolded: {
    marginTop: 4, padding: 0, background: 'transparent', border: 'none',
    fontStyle: 'italic', color: 'var(--ink-faint)', cursor: 'pointer',
    fontFamily: 'var(--sans)', fontSize: 11, textAlign: 'left',
  },
}
