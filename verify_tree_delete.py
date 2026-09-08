"""回归验证:概念层级树(左栏 TreeView)的删除按钮。

流程:用真实后端 /qa/start 建两条 QAStep(拿真 UUID,DELETE 端点
按 UUID 查询,假 id 会 500)注入两层假树 -> 树上两段式确认删除
子层 -> 层从树上消失。测完 DELETE 根层清理痕迹。

注:qa/start 会触发后台 LLM 生成,但本测只借 qa_id,不等生成完,
删步骤即中断,代价可接受。
"""
import asyncio
from playwright.async_api import async_playwright

URL = 'http://localhost:5166'

INJECT = r"""
async () => {
  const url = performance.getEntriesByType('resource')
    .filter(e => e.name.includes('qaStore')).map(e => e.name)[0]
  if (!url) return 'no_qastore_resource'
  const mod = await import(url)
  // 真后端建两条步骤(DELETE 端点按 UUID 查,假 id 500)
  const mk = async (q) => {
    const res = await fetch('/qa/start', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question: q, user_id: 'tree_delete_probe' }),
    })
    if (!res.ok) throw new Error('qa/start failed: ' + res.status)
    return (await res.json()).qa_id
  }
  const rootId = await mk('树删除验证根层(测试痕迹)')
  const childId = await mk('树删除验证子层(测试痕迹)')
  const mkNode = (id, q) => ({
    qa_id: id, question: q, answer: '内容。'.repeat(50), status: 'done',
    concepts: [], layer_summary: '', loading: false, checked: false,
  })
  mod.resetStack()
  mod.setRoot(mkNode(rootId, '树删除验证根层(测试痕迹)'))
  mod.addChildLayer('qa_root__placeholder', mkNode(childId, '深入解释「梯度下降」'))
  return { ok: true, rootId, childId }
}
"""

async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page(viewport={'width': 1440, 'height': 900})
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        await page.goto(URL, wait_until='networkidle', timeout=30000)
        await asyncio.sleep(1)

        # 占位父 id 不行——addChildLayer 要真实树节点,先 setRoot 再 addChild
        # 上面 INJECT 里用了占位符会失败,这里分两步注入
        ids = await page.evaluate("""async () => {
            const url = performance.getEntriesByType('resource')
                .filter(e => e.name.includes('qaStore')).map(e => e.name)[0]
            const mod = await import(url)
            const mk = async (q) => {
                const res = await fetch('/qa/start', {
                    method: 'POST', headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ question: q, user_id: 'tree_delete_probe' }),
                })
                if (!res.ok) throw new Error('qa/start failed: ' + res.status)
                return (await res.json()).qa_id
            }
            const rootId = await mk('树删除验证根层(测试痕迹)')
            const childId = await mk('树删除验证子层(测试痕迹)')
            const mkNode = (id, q) => ({
                qa_id: id, question: q, answer: '内容。'.repeat(50), status: 'done',
                concepts: [], layer_summary: '', loading: false, checked: false,
            })
            mod.resetStack()
            mod.setRoot(mkNode(rootId, '树删除验证根层(测试痕迹)'))
            mod.addChildLayer(rootId, mkNode(childId, '深入解释「梯度下降」'))
            return { rootId, childId }
        }""")
        assert ids['childId'], f'注入失败: {ids}'
        await asyncio.sleep(0.5)
        print(f"PASS 0: 真实步骤已建 root={ids['rootId'][:8]}... child={ids['childId'][:8]}...")

        # 树上应有两个层节点
        tree_html = await page.inner_text('nav[aria-label="探索树"]')
        assert '树删除验证根层' in tree_html and '梯度下降' in tree_html, f'树节点未渲染: {tree_html[:80]}'
        print('PASS 1: 树上两层节点已渲染')

        del_btns = await page.query_selector_all('nav[aria-label="探索树"] button.treeDeleteBtn')
        assert len(del_btns) == 2, f'应有 2 个删除按钮, 实际 {len(del_btns)}'
        print('PASS 2: 每个层节点都有删除按钮(2 个)')

        # 生成中的层:loading 层按钮应 disabled
        await page.evaluate("""async () => {
            const url = performance.getEntriesByType('resource')
                .filter(e => e.name.includes('qaStore')).map(e => e.name)[0]
            const mod = await import(url)
            mod.addChildLayer(mod.getState().tree.qa_id, {qa_id:'qa_loading', question:'生成中层?', answer:'', status:'generating', concepts:[], layer_summary:'', loading:true})
        }""")
        await asyncio.sleep(0.4)
        loading_btn = await page.evaluate("""() => {
            const btns = [...document.querySelectorAll('nav button.treeDeleteBtn')]
            const b = btns[btns.length - 1]
            return {disabled: b.disabled, label: b.getAttribute('aria-label')}
        }""")
        assert loading_btn['disabled'], '生成中层删除按钮应 disabled'
        print('PASS 3: 生成中的层删除按钮禁用')

        # 点子层(梯度下降)的删除按钮:第一次点 -> 确认态(常规 click 会超时,DOM click 兜底)
        await page.evaluate("() => { [...document.querySelectorAll('nav button.treeDeleteBtn')][1].click() }")
        await asyncio.sleep(0.2)
        state1 = await page.evaluate("""() => {
            const btn = [...document.querySelectorAll('nav button.treeDeleteBtn')][1]
            return {label: btn.getAttribute('aria-label'), text: btn.textContent.trim()}
        }""")
        assert state1['label'] and '确认' in state1['label'], f'第一次点击应变确认态: {state1}'
        print(f"PASS 4: 两段式确认第一段 -> \"{state1['text']}\"(确认态)")

        # 第二次点 -> 真删:后端 200 + 本地剪枝,子层从树上消失
        await page.evaluate("() => { [...document.querySelectorAll('nav button.treeDeleteBtn')][1].click() }")
        await asyncio.sleep(1.0)
        tree_html = await page.inner_text('nav[aria-label="探索树"]')
        assert '梯度下降' not in tree_html, '删除后子层应从树上消失'
        assert '树删除验证根层' in tree_html, '根层应保留'
        print('PASS 5: 确认后子层从树上删除,根层保留')

        # 清理:删掉根层(级联+边清理),不留测试痕迹
        del_res = await page.evaluate(f"""async () => {{
            const res = await fetch('/qa/{ids['rootId']}', {{ method: 'DELETE' }})
            return res.status
        }}""")
        assert del_res == 200, f'清理根层失败: {del_res}'
        print('PASS 6: 测试痕迹已清理(根层 DELETE 200)')

        if errors:
            print('页面错误:', errors[:5])
            raise SystemExit(1)
        print('\n全部通过: 树上层级删除按钮两段式确认 + 级联删除链路')

asyncio.run(main())
