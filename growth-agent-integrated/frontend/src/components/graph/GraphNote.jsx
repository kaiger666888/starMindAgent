import React, { useState, useRef } from 'react'
import { getState, popToLayer, useStore } from '../../store/qaStore'
import { askChild } from '../../store/followUp'
import { excerpt, connections, relationship } from './evidence'
import { Icon } from './Icon'

function Draft({ layer, node, quote, finish, from, drafts, dismiss }) {
  const [text,setText] = useState(() => drafts.get(node.concept_id) ??
    '能结合这层的内容，举例解释一下「' + node.canonical_name + '」吗？')
  const [error,setError] = useState('')
  const [busy,setBusy] = useState(false)
  const inflight = useStore(s => s.inflight)
  async function submit() {
    if (busy || inflight || !text.trim()) return
    setBusy(true)
    setError('')
    try {
      const childId = await askChild(layer.qa_id, text, {
        selection: quote || undefined,
        sourceConceptId: node.suggestion ? undefined : node.concept_id,
        fromConceptId: node.suggestion ? undefined : from,
      })
      if (childId) {
        drafts.delete(node.concept_id)
        dismiss?.()
      }
    } catch (e) {
      if (e.name === 'TimeoutError') setError('提交超时，请先查档案，避免重复提问。')
      else setError(e.message?.includes('422') ? '已到探索深度上限，可回到上层提问' : '未能提交，请检查当前层后再试')
    } finally {
      setBusy(false)
    }
  }
  return <div className="graph-note graph-draft" onKeyDown={e => {
    if (e.key !== 'Escape' || e.nativeEvent.isComposing) return
    e.stopPropagation()
    if (!busy) finish(false)
  }}>
    {error ? <span role="alert">{error}</span> : <label htmlFor="graph-draft">追问草稿 · 确认后调用模型</label>}
    <textarea autoFocus id="graph-draft" aria-label="追问内容" rows={2}
      value={text} disabled={busy} onChange={e => {
        drafts.set(node.concept_id,e.target.value)
        setText(e.target.value)
      }} />
    <div className="graph-foot">
      <button disabled={busy} onClick={() => finish(true)}>取消</button>
      <button disabled={busy} title="在当前阅读层保留草稿" onClick={() => finish(false)}>收起草稿</button>
      <button className="graph-primary" disabled={busy || !!inflight || !text.trim()} onClick={submit}>
        {busy ? '正在提交…' : '确认生成'}
      </button>
    </div>
  </div>
}

const isMaterial = layer => !!layer?.material_id && layer.depth === 0
const mentionTitle = m => isMaterial(m.layer) ? '材料' : '第 ' + m.depth + ' 层'
const originTitle = layer => isMaterial(layer) ? '材料原文' : '本层原文'

function visit(previous, dismiss) {
  if (getState().inflight) return
  popToLayer(previous.layer.qa_id)
  dismiss?.()
}

export function Evidence({ scene, node, layer, mentions, close, dismiss }) {
  const inflight = useStore(s => s.inflight)
  const links = connections(scene,node)
  const quote = node.suggestion ? node.reason : excerpt(layer,node)
  return <section className="graph-flyout graph-evidence" role="region" aria-label="关联依据">
    <header><h3 tabIndex={-1}>{node.canonical_name}</h3>
      <button onClick={close} aria-label="关闭依据"><Icon name="close" /></button>
    </header>
    {!!node.aliases?.length && <div>别名 · {node.aliases.join('、')}</div>}
    {links.map(link => <div key={link}>{link}</div>)}
    {quote && <p>{node.suggestion ? '建议理由' : originTitle(layer)} · {quote}</p>}
    {!node.suggestion && !quote && !layer?.loading && <p>本层未找到包含这个名称的原句。</p>}
    {!!mentions.length && <h4>其他问题 · 选择一处回看</h4>}
    {mentions.map(m => <button className="graph-mention" key={m.layer.qa_id}
      onClick={() => visit(m,dismiss)} disabled={!!inflight}>
      <small>{mentionTitle(m)} <Icon name="right" /></small>
      <b>{m.layer.question || '无标题'}</b>
      <span>{excerpt(m.layer,node) || '有概念标记，未找到原句。'}</span>
    </button>)}
  </section>
}

export function GraphNote({ scene, layer, current, detail, close, explore, remaining, openList,
  mentions, showEvidence, expanded, drafts, dismiss, onDraft }) {
  const trigger = useRef(null)
  const [draft,setDraft] = useState(false)
  const inflight = useStore(s => s.inflight)
  // Wait for the final text instead of redrawing on every SSE token.
  const answer = useStore(() => !layer?.loading && layer?.answer)
  const node = detail || current
  const previous = mentions[0]
  const quote = answer ? excerpt(layer,node) : ''
  const earlier = !quote && previous && excerpt(previous.layer,node)
  const info = relationship(scene,node)
  const source = node?.suggestion ? '模型建议' : quote ? originTitle(layer) : earlier ? mentionTitle(previous) + '原文' : ''
  const message = node?.suggestion ? node.reason || '模型未提供理由。' :
    quote || earlier || (layer?.loading ? '等回答完成后，这里会显示相关原文。' :
      !node ? '点选概念，查看原文和关联。' :
      previous ? previous.layer.question : '本层没有包含这个名称的原句。')
  function finish(discard) {
    if (discard) drafts.delete(node.concept_id)
    setDraft(false)
    requestAnimationFrame(() => trigger.current?.focus({ preventScroll:true }))
  }
  if (draft && detail) return <Draft layer={layer} node={node} quote={quote}
    from={scene.neighbors?.has(node.concept_id) ? scene.focus : undefined}
    drafts={drafts} dismiss={dismiss} finish={finish} />
  return <div className="graph-note">
    <div className="graph-heading">
      <h3 title={node?.canonical_name}>{node?.canonical_name || '本层提到'}</h3>
      {source && <small>{source}</small>}
      {detail && <button onClick={showEvidence} aria-expanded={expanded}
        aria-label="查看依据" title="查看依据和相关原文"><Icon name="book" /></button>}
      {detail && <button aria-label="关闭预览" onClick={close}><Icon name="close" /></button>}
    </div>
    <p>{message}</p>
    <div className="graph-foot">
      {mentions.length > 1 ? <button onClick={showEvidence} aria-expanded={expanded}>
        <Icon name="back" />回看 {mentions.length} 处
      </button> : previous ? <button title={previous.layer.question} disabled={!!inflight}
        onClick={() => visit(previous,dismiss)}>
        <Icon name="back" />回看{mentionTitle(previous)}
      </button> : <span title={info}>{info}</span>}
      {detail && !detail.suggestion && detail.concept_id !== scene.focus &&
        <button onClick={() => explore(detail)}>看关联</button>}
      {detail && layer ? <button className="graph-primary" disabled={!!inflight || layer.loading}
        ref={trigger} onClick={() => { onDraft(); setDraft(true) }}>
          {drafts.has(node.concept_id) ? '续写追问' : '拟个追问'}<Icon name="right" /></button>
        : remaining > 0 && <button onClick={openList}>另有 {remaining} 个概念<Icon name="right" /></button>}
    </div>
  </div>
}
