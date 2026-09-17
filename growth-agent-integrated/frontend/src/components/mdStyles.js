// markdown 渲染共用样式对象 —— markdownRenderer / MermaidBlock 共用
// 从 markdownRenderer.jsx 抽出:MermaidBlock 渲染失败回退要复用代码块样式,
// 放渲染器里会形成循环依赖(markdownRenderer -> MermaidBlock -> mdStyles)。

export const mdStyles = {
  // 标题:衬线 + 底部发丝线(结构感),h1 字距加宽
  h1: {
    fontFamily: 'var(--serif)', fontSize: 'calc(var(--fs-body) + 6px)', fontWeight: 600,
    color: 'var(--ink)', margin: '28px 0 14px', lineHeight: 1.35, letterSpacing: '0.02em',
    paddingBottom: '6px', borderBottom: '1px solid var(--rule-soft)',
  },
  h2: {
    fontFamily: 'var(--serif)', fontSize: 'calc(var(--fs-body) + 3px)', fontWeight: 600,
    color: 'var(--ink)', margin: '22px 0 10px', lineHeight: 1.35,
  },
  h3: {
    fontFamily: 'var(--serif)', fontSize: 'var(--fs-body)', fontWeight: 600,
    color: 'var(--ink)', margin: '18px 0 8px', lineHeight: 1.4,
  },
  // 段落:舒展间距,衬线正文
  p: {
    margin: '0 0 16px', color: 'var(--ink-read)', lineHeight: 'var(--lh-body)',
    letterSpacing: 'var(--tracking-body)',
  },
  // 列表:marker 用墨蓝/陶土棕,li 间距呼吸
  ul: {
    margin: '0 0 16px', paddingLeft: '0', listStyle: 'none',
    color: 'var(--ink-read)', lineHeight: 'var(--lh-body)',
  },
  ol: {
    margin: '0 0 16px', paddingLeft: '0', listStyle: 'none',
    color: 'var(--ink-read)', lineHeight: 'var(--lh-body)', counterReset: 'md-ol',
  },
  li: {
    margin: '0 0 7px', paddingLeft: '26px', position: 'relative',
  },
  // ul marker:墨蓝小圆点
  ulMarker: {
    position: 'absolute', left: '8px', top: '0.55em', width: '5px', height: '5px',
    borderRadius: '50%', background: 'var(--active)', opacity: 0.7,
  },
  // ol marker:mono 数字 + 陶土棕
  olMarker: {
    position: 'absolute', left: 0, top: 0, fontFamily: 'var(--mono)', fontSize: '0.85em',
    color: 'var(--settled)', fontWeight: 500, minWidth: '20px',
  },
  bold: { fontWeight: 600, color: 'var(--ink)' },
  italic: { fontStyle: 'italic' },
  // inline code:mono + 浅底 + 圆角,不抢正文
  inlineCode: {
    fontFamily: 'var(--mono)', fontSize: '0.86em', background: 'var(--code-bg)',
    color: 'var(--code-ink)', padding: '1.5px 6px', borderRadius: 'var(--r-sm)',
    borderWidth: '1px', borderStyle: 'solid', borderColor: 'var(--rule-soft)',
  },
  // 代码块:左侧色带 + 右上语言标签胶囊 + mono 正文
  codeBlock: {
    margin: '0 0 18px', padding: '14px 16px 14px 18px', background: 'var(--code-bg)',
    borderRadius: 'var(--r-md)', overflowX: 'auto', position: 'relative',
    borderLeft: '3px solid var(--settled)',
  },
  codeLang: {
    position: 'absolute', top: 8, right: 10, fontFamily: 'var(--mono)', fontSize: 9.5,
    color: 'var(--ink-faint)', letterSpacing: '0.08em', textTransform: 'uppercase',
    background: 'var(--paper)', padding: '1px 6px', borderRadius: 'var(--r-sm)',
    border: '1px solid var(--rule-soft)',
  },
  codeText: {
    fontFamily: 'var(--mono)', fontSize: '0.88em', lineHeight: 1.65,
    color: 'var(--code-ink)', whiteSpace: 'pre',
  },
  // 引用:前引号 + 陶土棕色调,衬线斜体
  quote: {
    margin: '0 0 18px', padding: '8px 18px 8px 20px', background: 'var(--quote-bg)',
    borderLeft: '3px solid var(--settled)', borderRadius: 'var(--r-sm)',
    color: 'var(--ink-soft)', fontStyle: 'italic', fontFamily: 'var(--serif)',
    lineHeight: 'var(--lh-body)', position: 'relative',
  },
  quoteMark: {
    position: 'absolute', left: '6px', top: '-2px', fontFamily: 'var(--serif)',
    fontSize: '28px', color: 'var(--settled)', opacity: 0.35, lineHeight: 1,
  },
  link: {
    color: 'var(--active)', textDecoration: 'underline', textDecorationStyle: 'dotted',
    textUnderlineOffset: '3px',
  },
  // 表格:发丝线分隔,表头加底
  table: {
    margin: '0 0 18px', borderCollapse: 'collapse', width: '100%',
    fontSize: '0.95em', fontFamily: 'var(--serif)',
  },
  th: {
    padding: '8px 12px', borderBottom: '2px solid var(--rule)', color: 'var(--ink)',
    fontWeight: 600, textAlign: 'left', background: 'var(--paper-soft)',
  },
  td: {
    padding: '7px 12px', borderBottom: '1px solid var(--rule-soft)', color: 'var(--ink-read)',
  },
  // 公式:块级居中留白,内联随文,raw 是解析失败的原文回退
  formulaWrap: {
    margin: '6px 0 18px', textAlign: 'center', overflowX: 'auto',
    padding: '4px 0',
  },
  formulaInline: { display: 'inline-block', verticalAlign: 'baseline' },
  formulaRaw: {
    fontFamily: 'var(--mono)', fontSize: '0.9em', color: 'var(--ink-soft)',
    background: 'var(--code-bg)', padding: '1px 5px', borderRadius: 'var(--r-sm)',
  },
  // 分隔线 ---
  hr: {
    border: 'none', borderTop: '1px solid var(--rule)', margin: '20px 0',
  },
  // mermaid 图容器:纸面柔和底 + 发丝边,横向滚动兜底大图;点击进入全屏
  mermaidWrap: {
    margin: '0 0 18px', padding: '16px 10px', background: 'var(--paper-soft)',
    border: '1px solid var(--rule-soft)', borderRadius: 'var(--r-md)',
    overflowX: 'auto', textAlign: 'center', cursor: 'zoom-in',
  },
  // 全屏查看层(portal 到 body):纸色近实底遮罩,主题自适应
  mermaidZoomOverlay: {
    position: 'fixed', inset: 0, zIndex: 999,
    background: 'color-mix(in srgb, var(--paper) 97%, transparent)',
    display: 'flex', flexDirection: 'column', alignItems: 'center',
    animation: 'mmdZoomFade 0.18s ease-out',
  },
  // 提示条:mono 浅字,陶土色点缀
  mermaidZoomHint: {
    fontFamily: 'var(--mono)', fontSize: 11, color: 'var(--ink-soft)',
    letterSpacing: '0.08em', padding: '10px 0 4px',
    borderBottom: '1px solid var(--rule-soft)', width: '100%', textAlign: 'center',
    flexShrink: 0,
  },
  // 图内容区:限视口 92%,内部滚动看大图原始尺寸
  mermaidZoomBody: {
    flex: 1, minHeight: 0, width: '100%',
    overflow: 'auto', display: 'flex', justifyContent: 'center',
    padding: '18px 12px',
  },
  // 加载中提示:mono 浅字,不跳动
  mermaidLoading: {
    fontFamily: 'var(--mono)', fontSize: 11, color: 'var(--ink-faint)',
    letterSpacing: '0.08em', padding: '18px 0',
  },
}

// 全屏层淡入 keyframes(inline style 不支持动画名,挂全局样式一次,幂等)
if (typeof document !== 'undefined' && !document.getElementById('mmd-zoom-style')) {
  const el = document.createElement('style')
  el.id = 'mmd-zoom-style'
  el.textContent = '@keyframes mmdZoomFade{from{opacity:0}to{opacity:1}}'
  document.head.appendChild(el)
}
