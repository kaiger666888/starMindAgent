// 极简 markdown 渲染器 —— 「伴你成长」阅读区专用
// 不引外部库,纯函数 (answer, concepts, renderConcept) -> ReactNode[]
//
// 支持语法:
//   块级: #/##/### 标题、围栏 ```代码块```、> 引用、-/* 无序列表、1. 有序列表、空行分段
//   内联: **bold**、*italic*、`code`、[text](url)
//   概念: 每个文本片段再跑概念切分,概念位置渲染为可下钻 chip(renderConcept 回调)
//
// 与 ReadingPane.buildInlineSegments 协同:概念匹配逻辑复用,保证下钻不丢。

import React from 'react'
import katex from 'katex'
import 'katex/dist/katex.min.css'
import MermaidBlock from './MermaidBlock'
import { mdStyles } from './mdStyles'

// -- LaTeX 公式渲染（KaTeX）--
// LLM 讲 ML 概念常吐 $Softmax(QK^T/\sqrt{d})V$ 这类公式,无公式支持时
// 原始 LaTeX 字面裸奔(\sqrt ^ {} 直显)且公式内 ** 会被误吃成粗体。
// 块级 $$...$$ 展示模式,内联 $...$ 行内模式。
// 误判防护:内联 $...$ 内必须含 LaTeX 特征字符(^ \ { } _ =)才按公式
// 渲染,否则是金额($100)按普通文本;未闭合 $ 也按文本(流式半截公式)。

// 判定"这像 LaTeX"的特征字符:\\ 命令符本身也算(\ll \min 等无 {}_= 的公式)
const LATEX_HINT = /[\\^{}_=]/

function renderKatex(tex, displayMode) {
  try {
    const html = katex.renderToString(tex, {
      displayMode, throwOnError: false,
      strict: 'ignore', trust: false,
    })
    return <span style={displayMode ? mdStyles.formulaBlock : mdStyles.formulaInline}
      dangerouslySetInnerHTML={{ __html: html }} />
  } catch {
    // 解析失败(流式半截公式等):显示原文,等后续 token 到达再重渲染
    return <span style={mdStyles.formulaRaw}>{tex}</span>
  }
}

// 提取行内 $...$ 段:返回 [{type:'tex', tex} | {type:'text', text}]
// 扫描 pos 与已输出 emitted 分离:非公式 $ 保持字面量,不丢弃两侧文本
function splitInlineMath(text) {
  const out = []
  let pos = 0      // 扫描位置
  let emitted = 0  // 已输出到的位置
  while (pos < text.length) {
    const d = text.indexOf('$', pos)
    if (d < 0) break
    const close = text.indexOf('$', d + 1)
    if (close < 0) break  // 未闭合(流式中):剩余全部按文本
    const inner = text.slice(d + 1, close)
    // 误判防护:金额 $100 不按公式;含 LaTeX 特征字符或单变量($r$ $W$ $x_0$)按公式
    const isMath = inner && (LATEX_HINT.test(inner) || /^[a-zA-Z](?:[_^][a-zA-Z0-9])?$/.test(inner))
    if (isMath) {
      if (d > emitted) out.push({ type: 'text', text: text.slice(emitted, d) })
      out.push({ type: 'tex', tex: inner })
      pos = emitted = close + 1
      continue
    }
    pos = d + 1  // 不是公式,$ 按普通文本跳过继续找下一对
  }
  if (emitted < text.length) out.push({ type: 'text', text: text.slice(emitted) })
  return out
}

// —— 把一段文本按概念首次出现位置切分(与 ReadingPane 同逻辑) ——
function splitByConcepts(text, concepts) {
  if (!concepts || concepts.length === 0 || !text) {
    return [{ type: 'text', text }]
  }
  const matches = []
  for (const c of concepts) {
    const names = [c.canonical_name, ...(c.aliases || [])].filter(Boolean)
    let earliest = -1, matchedName = null
    for (const n of names) {
      const idx = text.indexOf(n)
      if (idx >= 0 && (earliest < 0 || idx < earliest)) {
        earliest = idx
        matchedName = n
      }
    }
    if (earliest >= 0) matches.push({ concept: c, start: earliest, end: earliest + matchedName.length })
  }
  matches.sort((a, b) => a.start - b.start)
  const valid = []
  let lastEnd = 0
  for (const m of matches) {
    if (m.start >= lastEnd) { valid.push(m); lastEnd = m.end }
  }
  const segs = []
  let pos = 0
  for (const m of valid) {
    if (m.start > pos) segs.push({ type: 'text', text: text.slice(pos, m.start) })
    segs.push({ type: 'concept', concept: m.concept })
    pos = m.end
  }
  if (pos < text.length) segs.push({ type: 'text', text: text.slice(pos) })
  return segs
}

// —— 内联解析:把一行文本切成 bold/italic/code/link 殇记,再各自做概念切分 ——
// 用一个扫描器,按 ** * ` [ 依次匹配。简单可靠,覆盖 LLM 常见输出。
function parseInline(text, concepts, renderConcept, keyBase) {
  const nodes = []
  let i = 0
  let k = 0
  const pushText = (t) => {
    if (!t) return
    // 先按 $...$ 切公式(公式内不做概念切分,概念名不在公式里):
    // $Softmax(QK^T/\sqrt{d})V$ 类内容必须整体交给 KaTeX
    for (const mseg of splitInlineMath(t)) {
      if (mseg.type === 'tex') {
        nodes.push(<React.Fragment key={`${keyBase}-x${k++}`}>{renderKatex(mseg.tex, false)}</React.Fragment>)
        continue
      }
      // 非公式文本再按概念切分
      const segs = splitByConcepts(mseg.text, concepts)
      for (const seg of segs) {
        if (seg.type === 'text') {
          nodes.push(<React.Fragment key={`${keyBase}-t${k++}`}>{seg.text}</React.Fragment>)
        } else {
          nodes.push(<React.Fragment key={`${keyBase}-c${k++}`}>{renderConcept(seg.concept)}</React.Fragment>)
        }
      }
    }
  }

  while (i < text.length) {
    // bold **...**
    if (text[i] === '*' && text[i + 1] === '*') {
      const end = text.indexOf('**', i + 2)
      if (end > 0) {
        pushText(text.slice(0, i))
        nodes.push(<strong key={`${keyBase}-b${k++}`} style={mdStyles.bold}>{parseInline(text.slice(i + 2, end), concepts, renderConcept, `${keyBase}-bi${k}`)}</strong>)
        text = text.slice(end + 2); i = 0; continue
      }
    }
    // italic *...*  (避开 **)
    if (text[i] === '*' && text[i + 1] !== '*') {
      const end = text.indexOf('*', i + 1)
      if (end > i + 1) {
        pushText(text.slice(0, i))
        nodes.push(<em key={`${keyBase}-i${k++}`} style={mdStyles.italic}>{parseInline(text.slice(i + 1, end), concepts, renderConcept, `${keyBase}-ii${k}`)}</em>)
        text = text.slice(end + 1); i = 0; continue
      }
    }
    // inline code `...`
    if (text[i] === '`') {
      const end = text.indexOf('`', i + 1)
      if (end > i + 1) {
        pushText(text.slice(0, i))
        nodes.push(<code key={`${keyBase}-ic${k++}`} style={mdStyles.inlineCode}>{text.slice(i + 1, end)}</code>)
        text = text.slice(end + 1); i = 0; continue
      }
    }
    // link [text](url)
    if (text[i] === '[') {
      const close = text.indexOf(']', i + 1)
      if (close > i && text[close + 1] === '(') {
        const end = text.indexOf(')', close + 2)
        if (end > close) {
          pushText(text.slice(0, i))
          const label = text.slice(i + 1, close)
          const url = text.slice(close + 2, end)
          nodes.push(<a key={`${keyBase}-l${k++}`} href={url} target="_blank" rel="noopener noreferrer" style={mdStyles.link}>{label}</a>)
          text = text.slice(end + 1); i = 0; continue
        }
      }
    }
    i++
  }
  pushText(text.slice(0))
  return nodes
}

// —— 块级解析:按行扫描 ——
export function renderMarkdown(answer, concepts = [], renderConcept = () => null) {
  if (!answer) return []
  const lines = answer.replace(/\r\n/g, '\n').split('\n')
  const blocks = []
  let i = 0
  let key = 0

  while (i < lines.length) {
    const line = lines[i]

    // 块级公式 $$...$$（展示模式，居中排版）
    // 支持三种形态：单行 $$..$$、$$ 独占一行开 + 多行 + $$ 独占行闭
    if (line.trimStart().startsWith('$$')) {
      const single = line.trim().match(/^\$\$(.+)\$\$$/)
      if (single) {
        blocks.push(<div key={key++} style={mdStyles.formulaWrap}>{renderKatex(single[1], true)}</div>)
        i++
        continue
      }
      // 多行块公式：$$ 开行，收集到闭合 $$ 行
      const tex = []
      i++
      while (i < lines.length && !lines[i].trimStart().startsWith('$$')) {
        tex.push(lines[i]); i++
      }
      i++ // 跳过闭合 $$
      blocks.push(<div key={key++} style={mdStyles.formulaWrap}>{renderKatex(tex.join('\n'), true)}</div>)
      continue
    }

    // 围栏代码块 ```
    if (line.trimStart().startsWith('```')) {
      const lang = line.trim().slice(3).trim()
      const code = []
      i++
      while (i < lines.length && !lines[i].trimStart().startsWith('```')) {
        code.push(lines[i]); i++
      }
      i++ // 跳过闭合 ```
      // mermaid 图:交给 MermaidBlock 异步渲染成 SVG
      // (流式半截/语法错时组件内部回退为源码代码块)
      if (lang === 'mermaid') {
        blocks.push(<MermaidBlock key={key++} code={code.join('\n')} />)
        continue
      }
      blocks.push(
        <pre key={key++} style={mdStyles.codeBlock}>
          {lang && <span style={mdStyles.codeLang}>{lang}</span>}
          <code style={mdStyles.codeText}>{code.join('\n')}</code>
        </pre>
      )
      continue
    }

    // 标题 # ## ###
    const h = line.match(/^(#{1,3})\s+(.*)$/)
    if (h) {
      const level = h[1].length
      const Tag = ['h3', 'h2', 'h1'][level - 1] || 'h3'
      const style = [mdStyles.h3, mdStyles.h2, mdStyles.h1][level - 1] || mdStyles.h3
      blocks.push(React.createElement(Tag, { key: key++, style },
        parseInline(h[2], concepts, renderConcept, `h${key}`)
      ))
      i++
      continue
    }

    // 引用 >
    if (line.trimStart().startsWith('>')) {
      const quote = []
      while (i < lines.length && lines[i].trimStart().startsWith('>')) {
        quote.push(lines[i].replace(/^\s*>\s?/, ''))
        i++
      }
      blocks.push(
        <blockquote key={key++} style={mdStyles.quote}>
          <span aria-hidden="true" style={mdStyles.quoteMark}>"</span>
          {parseInline(quote.join('\n'), concepts, renderConcept, `q${key}`)}
        </blockquote>
      )
      continue
    }

    // 无序列表 - * +
    if (/^\s*[-*+]\s+/.test(line)) {
      const items = []
      while (i < lines.length && /^\s*[-*+]\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*[-*+]\s+/, ''))
        i++
      }
      blocks.push(
        <ul key={key++} style={mdStyles.ul}>
          {items.map((it, j) => (
            <li key={j} style={mdStyles.li}>
              <span aria-hidden="true" style={mdStyles.ulMarker} />
              {parseInline(it, concepts, renderConcept, `ul${key}-${j}`)}
            </li>
          ))}
        </ul>
      )
      continue
    }

    // 有序列表 1.
    if (/^\s*\d+\.\s+/.test(line)) {
      const items = []
      while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*\d+\.\s+/, ''))
        i++
      }
      blocks.push(
        <ol key={key++} style={mdStyles.ol}>
          {items.map((it, j) => (
            <li key={j} style={mdStyles.li}>
              <span aria-hidden="true" style={mdStyles.olMarker}>{j + 1}.</span>
              {parseInline(it, concepts, renderConcept, `ol${key}-${j}`)}
            </li>
          ))}
        </ol>
      )
      continue
    }

    // 分隔线 --- 或 ***
    if (/^\s*([-*])\1\1+\s*$/.test(line)) {
      blocks.push(<hr key={key++} style={mdStyles.hr} />)
      i++
      continue
    }

    // 表格 | a | b |
    if (/^\s*\|.*\|\s*$/.test(line) && i + 1 < lines.length && /^\s*\|?[-:| ]+\|?\s*$/.test(lines[i + 1])) {
      const header = splitTableRow(line)
      i += 2 // 跳过分隔行
      const rows = []
      while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) {
        rows.push(splitTableRow(lines[i]))
        i++
      }
      blocks.push(
        <table key={key++} style={mdStyles.table}>
          <thead><tr>{header.map((c, j) => <th key={j} style={mdStyles.th}>{parseInline(c, concepts, renderConcept, `th${key}-${j}`)}</th>)}</tr></thead>
          <tbody>
            {rows.map((r, ri) => (
              <tr key={ri}>{r.map((c, ci) => <td key={ci} style={mdStyles.td}>{parseInline(c, concepts, renderConcept, `td${key}-${ri}-${ci}`)}</td>)}</tr>
            ))}
          </tbody>
        </table>
      )
      continue
    }

    // 空行:段落分隔
    if (line.trim() === '') { i++; continue }

    // 普通段落:连续非空行合并
    const para = []
    while (i < lines.length && lines[i].trim() !== '' &&
      !/^(#{1,3})\s/.test(lines[i]) &&
      !lines[i].trimStart().startsWith('```') &&
      !lines[i].trimStart().startsWith('$$') &&
      !lines[i].trimStart().startsWith('>') &&
      !/^\s*[-*+]\s+/.test(lines[i]) &&
      !/^\s*\d+\.\s+/.test(lines[i]) &&
      !/^\s*\|.*\|\s*$/.test(lines[i]) &&
      !/^\s*([-*])\1\1+\s*$/.test(lines[i])) {
      para.push(lines[i]); i++
    }
    blocks.push(
      <p key={key++} style={mdStyles.p}>
        {parseInline(para.join('\n'), concepts, renderConcept, `p${key}`)}
      </p>
    )
  }
  return blocks
}

// 表格行切分: | a | b | → ['a', 'b']
function splitTableRow(line) {
  return line.trim().replace(/^\||\|$/g, '').split('|').map((c) => c.trim())
}

