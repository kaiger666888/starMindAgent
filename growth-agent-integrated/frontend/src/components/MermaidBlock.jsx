// mermaid 图渲染块 —— ```mermaid 围栏专用,与 mdStyles/codeBlock 视觉同源
//
// mermaid.render 是异步的,而 markdownRenderer 是同步纯函数:
// 本组件以"先占位、SVG 到达后替换"桥接两者。
// 清晰度三决策(字号看不清的根因治理):
//   1. 各图类 useMaxWidth:false —— 默认 true 会把 SVG 缩到容器宽,
//      1200px 的图缩到 500px 时 13px 字实际渲染成 ~6px,根本没法读;
//      false 时保持自然尺寸,超宽由容器横向滚动;
//   2. fontSize 15px + 系统无衬线中文字体栈 —— 默认 trebuchet ms 渲染
//      中文 label 发虚,PingFang/雅黑明显更清晰;
//   3. 点击全屏放大(portal 到 body) —— 大图细节查看的标准交互。
// 其余工程决策:
//   - 动态 import 按需加载(mermaid ~1MB,无图材料不付成本);
//   - 串行渲染队列(mermaid.render 并发争抢临时 DOM);
//   - 300ms trailing debounce(流式期间 code 每 delta 都变,全量重渲会饱和主线程);
//   - 解析失败(流式半截图/语法错)回退为源码代码块。

import React, { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { mdStyles } from './mdStyles'

// 惰性单例:多图共享一个 mermaid 实例,initialize 只跑一次
let mermaidPromise = null
function loadMermaid() {
  if (!mermaidPromise) {
    mermaidPromise = import('mermaid').then((m) => {
      const mermaid = m.default
      // 主题色取设计 tokens 实值(mermaid 不认 CSS 变量),渲染时读一次;
      // 主题切换后已渲染的图不追溯重绘(与 KaTeX 静态渲染一致的折衷)
      const css = getComputedStyle(document.documentElement)
      const v = (name, fallback) => css.getPropertyValue(name).trim() || fallback
      // 常见图类统一关 useMaxWidth:保持自然宽度,由容器横向滚动
      const noMaxWidth = { useMaxWidth: false }
      mermaid.initialize({
        startOnLoad: false,
        fontFamily: "-apple-system, 'Segoe UI', 'PingFang SC', 'Microsoft YaHei', 'Helvetica Neue', Arial, sans-serif",
        theme: 'base',
        themeVariables: {
          background: 'transparent',
          primaryColor: v('--paper-warm', '#f0ece3'),
          primaryTextColor: v('--ink', '#2b2b33'),
          primaryBorderColor: v('--settled', '#8a7a6a'),
          secondaryColor: v('--active-soft', '#e8eef4'),
          secondaryTextColor: v('--ink', '#2b2b33'),
          secondaryBorderColor: v('--active', '#3f5a75'),
          tertiaryColor: v('--paper-soft', '#f5f2ec'),
          tertiaryTextColor: v('--ink-read', '#3a3a42'),
          tertiaryBorderColor: v('--rule', '#d8d2c8'),
          lineColor: v('--ink-soft', '#5a5a66'),
          textColor: v('--ink-read', '#3a3a42'),
          mainBkg: v('--paper-warm', '#f0ece3'),
          nodeBorder: v('--settled', '#8a7a6a'),
          clusterBkg: v('--paper-soft', '#f5f2ec'),
          clusterBorder: v('--rule', '#d8d2c8'),
          fontSize: '15px',
        },
        flowchart: { ...noMaxWidth, nodeSpacing: 60, rankSpacing: 70, padding: 18 },
        sequence: { ...noMaxWidth, actorMargin: 60, boxMargin: 14, messageMargin: 42 },
        class: noMaxWidth,
        state: noMaxWidth,
        er: noMaxWidth,
        gantt: noMaxWidth,
        pie: noMaxWidth,
        journey: noMaxWidth,
      })
      return mermaid
    })
  }
  return mermaidPromise
}

// 串行渲染链:每次 render 排队执行,防临时 DOM 冲突
let renderChain = Promise.resolve()
let uid = 0

export default function MermaidBlock({ code }) {
  const [svg, setSvg] = useState(null)
  const [failed, setFailed] = useState(false)
  const [zoom, setZoom] = useState(false)
  // 代际号:流式期间 code 多次变化,慢的旧渲染 resolve 时不得覆盖新内容
  const genRef = useRef(0)

  useEffect(() => {
    setFailed(false)
    const gen = ++genRef.current
    // trailing debounce:等内容稳定再渲
    const timer = setTimeout(() => {
      const id = `mmd-${++uid}`
      renderChain = renderChain
        .then(async () => {
          const mermaid = await loadMermaid()
          const { svg } = await mermaid.render(id, code)
          // 兜底:个别路径仍带 max-width 内联样式时放开到 100%
          return svg.replace(/max-width:\s*[\d.]+px;/, 'max-width:100%;')
        })
        .then((s) => {
          if (genRef.current === gen) { setSvg(s); setFailed(false) }
        })
        .catch(() => {
          if (genRef.current === gen) { setFailed(true); setSvg(null) }
        })
    }, 300)
    return () => clearTimeout(timer)
  }, [code])

  // 全屏模式 Esc 退出
  useEffect(() => {
    if (!zoom) return
    const onKey = (e) => { if (e.key === 'Escape') setZoom(false) }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [zoom])

  // 失败/流式半截:回退源码展示,右上角标签说明原因
  if (failed || !svg) {
    return (
      <pre style={mdStyles.codeBlock}>
        <span style={mdStyles.codeLang}>
          {failed ? 'mermaid · 解析失败' : 'mermaid…'}
        </span>
        <code style={mdStyles.codeText}>{code}</code>
      </pre>
    )
  }

  const diagram = (
    <div style={{ display: 'inline-block', minWidth: '100%' }} dangerouslySetInnerHTML={{ __html: svg }} />
  )

  return (
    <>
      <div
        style={mdStyles.mermaidWrap}
        aria-label="mermaid 图"
        title="点击全屏查看"
        onClick={() => setZoom(true)}
      >
        {diagram}
      </div>
      {zoom && createPortal(
        <div
          style={mdStyles.mermaidZoomOverlay}
          onClick={() => setZoom(false)}
          role="dialog"
          aria-label="mermaid 图全屏查看"
        >
          <div style={mdStyles.mermaidZoomHint}>全屏查看 · 点击空白处或按 Esc 退出</div>
          {/* stopPropagation:点图本体不关闭,便于滚动细看 */}
          <div style={mdStyles.mermaidZoomBody} onClick={(e) => e.stopPropagation()}>
            <div style={{ display: 'inline-block' }} dangerouslySetInnerHTML={{ __html: svg }} />
          </div>
        </div>,
        document.body
      )}
    </>
  )
}
