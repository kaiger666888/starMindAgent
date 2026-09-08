"""回归验证:历史前进/后退恢复滚动位置。

流程:导入既有材料开根层(真实后端,不需要 LLM 新生成——用 /qa/{id} 已有会话
restoreSession 太重;这里直接用 localStorage 种树最轻,但那样测不到组件。
折中:走 UI 开新树真实生成一次太慢,改为直接调 store API 种两层数据,
再模拟滚动 -> goBack/goForward 验证 scrollTop 恢复。)

更稳的做法:不依赖后端生成,直接在页面里通过 window 暴露的 store 函数
注入两层假层(setRoot + addChildLayer),完全走真实组件渲染路径。
"""
import asyncio
from playwright.async_api import async_playwright

URL = 'http://localhost:5166'

INJECT = r"""
async () => {
  // 注入两层假层,走真实 store + 组件渲染路径。
  // 关键:Vite 加载的 qaStore URL 带 ?t= 时间戳,不带参 import 是另一个实例。
  // 从 resource entries 取应用实际用的 URL 导入,才是同一模块单例。
  const url = performance.getEntriesByType('resource')
    .filter(e => e.name.includes('qaStore')).map(e => e.name)[0]
  if (!url) return 'no_qastore_resource'
  const mod = await import(url)
  const mk = (id, q, a) => ({
    qa_id: id, question: q, answer: a, status: 'done',
    concepts: [], layer_summary: '', loading: false, checked: false,
  })
  mod.resetStack()
  mod.setRoot(mk('qa_root', '根层问题?', Array(120).fill('根层正文内容一段话,足够撑起滚动条。').join('\n\n')))
  mod.addChildLayer('qa_root', mk('qa_child', '子层问题?', Array(120).fill('子层正文内容一段话,足够撑起滚动条。').join('\n\n')))
  return 'ok'
}
"""

async def get_scroll(page):
    return await page.evaluate("""() => {
      const el = document.querySelector('div[data-testid="scroll-area"], [style*="overflow-y: auto"]')
      // 兜底:找 ReadingPane 的滚动区(wrap 内唯一 overflowY auto)
      if (!el) return null
      return el.scrollTop
    }""")

async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page(viewport={'width': 1440, 'height': 900})
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))

        await page.goto(URL, wait_until='networkidle', timeout=30000)
        await asyncio.sleep(1)

        ok = await page.evaluate(INJECT)
        assert ok == 'ok', '注入失败'
        await asyncio.sleep(0.5)

        # 当前应是子层(addChildLayer 切到子层)
        depth_txt = await page.inner_text('[data-zone="reading"]')
        assert '第 2 层' in depth_txt, f'应已在第2层, 实际: {depth_txt[:80]}'
        print('PASS 1: 子层已渲染 (第 2 层)')

        # 找滚动区:ReadingPane 的 scrollArea 是 main 里唯一 overflowY:auto 的 div
        scroll_js = """() => {
            const main = document.querySelector('main[data-zone="reading"]')
            for (const el of main.querySelectorAll('div')) {
                const s = el.getAttribute('style') || ''
                if (s.includes('overflow-y: auto')) return el
            }
            return null
        }"""
        # 滚到中部并触发 scroll 事件(快照上报挂在 scroll 监听上)
        await page.evaluate("""(fn) => {
            const el = eval('(' + fn + ')')()
            if (!el) throw new Error('找不到滚动区')
            el.scrollTop = 800
            el.dispatchEvent(new Event('scroll', { bubbles: true }))
        }""", scroll_js)
        await asyncio.sleep(0.4)
        pos_child = await page.evaluate("""(fn) => {
            const el = eval('(' + fn + ')')()
            return el ? el.scrollTop : -1
        }""", scroll_js)
        print(f'子层滚动位置: {pos_child}')
        assert pos_child > 500, f'子层应滚到 800 附近, 实际 {pos_child}'

        # 后退到根层(Alt+Left 或按钮)
        back_btn = await page.query_selector('button[aria-label="后退"]')
        await back_btn.click()
        await asyncio.sleep(0.5)
        depth_txt = await page.inner_text('[data-zone="reading"]')
        assert '第 1 层' in depth_txt, f'后退后应到第1层'
        print('PASS 2: 后退切到根层')

        # 根层未滚动过,应接近 0
        pos_root = await get_scroll(page) or 0
        print(f'根层滚动位置: {pos_root}')

        # 前进回子层,滚动位置应恢复 ~800
        fwd_btn = await page.query_selector('button[aria-label="前进"]')
        await fwd_btn.click()
        await asyncio.sleep(0.8)
        depth_txt = await page.inner_text('[data-zone="reading"]')
        assert '第 2 层' in depth_txt, '前进后应回第2层'
        # rAF 重试恢复需要几帧
        await asyncio.sleep(0.5)
        pos_child2 = await page.evaluate("""(fn) => {
            const el = eval('(' + fn + ')')()
            return el ? el.scrollTop : -1
        }""", scroll_js)
        print(f'前进后子层滚动位置: {pos_child2}')
        assert abs(pos_child2 - pos_child) < 5, f'滚动位置应恢复到 {pos_child}, 实际 {pos_child2}'
        print(f'PASS 3: 前进回子层,滚动位置恢复 ({pos_child2} ≈ {pos_child})')

        # 再后退到根层->再前进,验证根层位置也保持了(未滚动过=0)
        await (await page.query_selector('button[aria-label="后退"]')).click()
        await asyncio.sleep(0.3)
        await (await page.query_selector('button[aria-label="前进"]')).click()
        await asyncio.sleep(0.8)
        pos_child3 = await page.evaluate("""(fn) => {
            const el = eval('(' + fn + ')')()
            return el ? el.scrollTop : -1
        }""", scroll_js)
        assert abs(pos_child3 - pos_child) < 5, f'二次往返也应恢复, 实际 {pos_child3}'
        print(f'PASS 4: 二次往返滚动位置稳定 ({pos_child3})')

        if errors:
            print('页面错误:', errors[:5])
            raise SystemExit(1)
        print('\n全部通过: 历史前进/后退恢复滚动位置')

asyncio.run(main())
