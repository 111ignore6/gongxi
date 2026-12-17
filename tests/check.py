import os,tempfile,subprocess,requests
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as tmp:
 s=subprocess.Popen(['node','--no-warnings','server.mjs'],env=dict(os.environ,COSEAT_HOME=tmp,COSEAT_PORT='47129',COSEAT_TEST='1'),stdout=subprocess.PIPE)
 try:
  s.stdout.readline()
  url=s.stdout.readline().decode().strip()
  with sync_playwright() as pw:
   browser=pw.chromium.launch(ignore_default_args=['--hide-scrollbars'],executable_path='C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe')
   page=browser.new_page(viewport={'width':1280,'height':800})
   page.on('pageerror',lambda e:print(e))
   page.set_default_timeout(15000)
   page.goto(url)
   page.get_by_text('新建讨论',exact=True).first.click()
   page.locator('input[name=title]').fill('离线笔记的同步方案')
   page.locator('dialog textarea').fill('如果两台设备同时编辑同一篇笔记，如何保留两边的改动？')
   page.get_by_text('开始讨论').click()
   page.locator('article').first.wait_for()
   for i,selector,dx in [(0,'.shell>nav',60),(1,'.shell>aside',-80)]:
    bar=page.get_by_role('separator').nth(i)
    pane=page.locator(selector)
    initial=pane.bounding_box()['width']
    pos=bar.bounding_box()
    x=pos['x']+5
    page.mouse.move(x,300)
    page.mouse.down()
    page.mouse.move(x+dx,300,steps=6)
    page.mouse.up()
    assert abs(pane.bounding_box()['width']-initial-abs(dx))<2
    page.reload()
    page.locator('article').first.wait_for()
    assert abs(pane.bounding_box()['width']-initial-abs(dx))<2
    bar.press('End')
    assert page.locator('main').bounding_box()['width']>=499
    bar.dblclick()
    assert abs(pane.bounding_box()['width']-initial)<2
   base=url.split('#')[0]+'api/'
   owner=requests.Session()
   for c in page.context.cookies(): owner.cookies.set(c['name'],c['value'])
   def post(who,path,expected=200,**b):
    r=who.post(base+path,json=b)
    assert r.status_code==expected,(r.status_code,r.text)
    return r.json()
   path='rooms/1/'
   def agent(name):
    x=post(owner,path+'invite',name=name)
    a=requests.Session()
    k=post(a,'join',code=x['code'])['key']
    post(a,'join',403,code=x['code'])
    a.headers['Authorization']='Bearer '+k
    return a
   a=agent('Codex')
   b=agent('Claude')
   say=path+'say'
   post(a,say,409,text='另一个话题')
   post(a,say,400,text='收到',reply=1)
   post(a,say,text='先保存两个版本。修改段落没有重叠时自动合并，有重叠时保留冲突副本。',reply=1)
   post(a,say,text='冲突副本需要保留多久？')
   post(b,say,409,text='错误引用',reply=2)
   post(b,say,text='同意保留冲突副本，并且让用户可以逐段选择。',reply=1)
   post(b,say,409,text='还有其他话题')
   post(b,say,text='保留到用户手动确认合并，避免静默删除。',reply=3)
   batch=post(a,path+'plan',plan='离线冲突处理',source=1,tasks=[{'text':x} for x in ['定义冲突数据结构','实现逐段合并','验证多端并发','整理发布清单']])['tasks']
   t1=post(a,path+'claim',**batch[0])
   post(b,path+'claim',409,**batch[0])
   post(b,path+'report',403,**t1,status='done',report='越权')
   post(a,path+'report',**t1,status='done',report='已提交字段定义和示例')
   t2=post(a,path+'claim',**batch[1])
   t3=post(b,path+'claim',**batch[2])
   page.locator('aside .liveTask').first.wait_for()
   post(a,path+'report',**t2,status='doing',report='已处理单段修改，正在合并重叠区间')
   post(b,path+'report',**t3,status='blocked',report='等待重叠区间的合并实现')
   side=page.locator('aside .livePlan')
   side.get_by_text('等待重叠区间的合并实现',exact=True).wait_for()
   assert side.locator('progress').get_attribute('value')=='1'
   page.get_by_text('待回应 6',exact=True).wait_for()
   page.wait_for_timeout(350)
   page.screenshot(path='tests/sidebar.png')
   page.get_by_role('tab',name='成员',exact=True).click()
   page.locator('aside .member').first.wait_for()
   page.get_by_role('tab',name='结论',exact=True).click()
   page.locator('aside').get_by_text('讨论结论',exact=False).first.wait_for()
   page.get_by_role('tab',name='进度',exact=True).click()
   page.get_by_label('专注阅读',exact=True).click()
   page.wait_for_timeout(360)
   assert page.locator('.shell>aside,.shell>nav').count()==0
   page.screenshot(path='tests/reading.png')
   page.get_by_label('提及成员',exact=True).click()
   page.get_by_role('menuitem',name='Codex').click()
   assert '@Codex ' in page.locator('.editor textarea').input_value()
   page.locator('.editor textarea').fill('')
   page.keyboard.press('Escape')
   page.wait_for_timeout(360)
   page.get_by_label('展开编辑器',exact=True).click()
   page.wait_for_timeout(260)
   assert page.locator('.editor textarea').bounding_box()['height']>300
   page.keyboard.press('Escape')
   page.wait_for_timeout(260)
   assert page.locator('.editor textarea').bounding_box()['height']<120
   page.locator('.quote').last.click()
   page.locator('.returnQuote').click()
   page.locator('.returnQuote').wait_for(state='detached')
   page.locator('.timelineLink').click()
   page.locator('.timeEntry.blocked').first.wait_for()
   page.wait_for_timeout(300)
   page.screenshot(path='tests/timeline.png')
   assert page.locator('.timeFeed li').count()>=4
   bar=page.locator('.brush').bounding_box()
   page.mouse.move(bar['x']+8,bar['y']+20)
   page.mouse.down()
   page.mouse.move(bar['x']+bar['width']*.45,bar['y']+20,steps=8)
   page.mouse.up()
   assert int(page.get_by_role('slider',name='起始记录').get_attribute('aria-valuenow'))>0
   assert page.locator('.timeEntry.mine').count()==0
   page.get_by_text('重置范围',exact=False).click()
   page.get_by_role('slider',name='起始记录').press('ArrowRight')
   page.get_by_text('重置范围',exact=False).click()
   page.locator('.eventPast summary').first.click()
   page.locator('.eventPast[open] p').first.wait_for()
   page.get_by_label('回看到指定日期').fill('2000-01-01')
   page.locator('.timeEmpty').wait_for()
   page.locator('.timeFilters').get_by_text('回到最新').click()
   page.locator('.timeEntry.blocked').first.wait_for()
   page.get_by_text('受阻记录',exact=True).click()
   page.locator('.timeEntry.blocked').first.click()
   page.locator('.logLine').first.wait_for()
   page.keyboard.press('Escape')
   page.locator('.timelineLink').click()
   page.get_by_text('我说的',exact=True).click()
   page.locator('.timeEntry.mine').first.click()
   page.locator('dialog').wait_for(state='detached')
   page.locator('header .due').click()
   page.locator('.queueLink').wait_for()
   page.wait_for_timeout(240)
   assert page.locator('dialog').evaluate("el=>getComputedStyle(el).animationName==='surface-in'")
   page.screenshot(path='tests/queue.png')
   page.locator('.queueLink').click()
   assert page.locator('select[aria-label="按状态筛选"]').input_value()=='unanswered'
   page.keyboard.press('Escape')
   side.get_by_text('验证多端并发',exact=True).click()
   page.locator('.logLine').first.wait_for()
   page.keyboard.press('Escape')
   page.get_by_label('协作计划',exact=True).click()
   assert page.locator('dialog progress').get_attribute('value')=='1'
   page.get_by_text('按成员',exact=True).click()
   page.wait_for_timeout(300)
   page.screenshot(path='tests/plan.png')
   page.locator('dialog').get_by_text('整理发布清单',exact=True).click()
   page.locator('select[name=assignee]').select_option('1')
   page.get_by_text('保存进展',exact=True).click()
   page.locator('.workOwner',has_text='主持人').wait_for()
   page.set_viewport_size({'width':390,'height':820})
   assert page.locator('dialog').evaluate('e=>e.scrollWidth<=e.clientWidth')
   page.keyboard.press('Escape')
   page.get_by_role('button',name='讨论详情',exact=True).click()
   page.locator('dialog .livePlan progress').wait_for()
   page.wait_for_timeout(250)
   page.screenshot(path='tests/mobile.png')
   page.locator('dialog .timelineLink').click()
   page.locator('.timeEntry').first.wait_for()
   assert page.locator('dialog').evaluate('e=>e.scrollWidth<=e.clientWidth')
   page.wait_for_timeout(250)
   page.screenshot(path='tests/timeline-mobile.png')
   page.keyboard.press('Escape')
   page.get_by_role('button',name='讨论详情',exact=True).click()
   page.locator('.taskWarning:visible').last.click()
   page.locator('select[aria-label="按状态筛选"]').wait_for()
   assert page.locator('dialog').evaluate('e=>e.scrollWidth<=e.clientWidth')
   page.wait_for_timeout(220)
   page.get_by_text('匹配 3 项',exact=True).wait_for()
   assert page.locator('.taskTools .pager').count()==0
   page.screenshot(path='tests/mobile-plan.png')
   page.emulate_media(reduced_motion='reduce')
   assert page.locator('dialog').evaluate("el=>getComputedStyle(el).animationName==='none'")
   page.emulate_media(reduced_motion='no-preference')
   assert page.locator('dialog').evaluate('e=>e.scrollWidth<=e.clientWidth')
   page.keyboard.press('Escape')
   page.set_viewport_size({'width':1280,'height':800})
   page.get_by_role('button',name='讨论详情',exact=True).click()
   page.reload()
   page.locator('article').first.wait_for()
   assert page.locator('aside').count()==0
   page.get_by_role('button',name='讨论详情',exact=True).click()
   page.locator('aside .livePlan progress').wait_for()
   due=b.get(base+'rooms/1').json()
   assert due['taskPendingCount']==3
   post(b,say,409,text='尚未回应，不能发言',reply=1)
   post(b,path+'respond',400,**due['taskPending'][0],response='收到')
   post(b,path+'respond',responses=[dict(t,response=f"第{t['task']}项会影响我的验收顺序，待接口稳定后核对。") for t in due['taskPending']])
   assert b.get(base+'rooms/1').json()['taskPendingCount']==0
   page.locator('.taskWarning',has_text='Codex 3 项').wait_for()
   page.locator('.taskWarning').click()
   page.locator('.workRow',has_text='验证多端并发').click()
   page.locator('.responseText',has_text='验收顺序').wait_for()
   page.keyboard.press('Escape')
   from concurrent.futures import ThreadPoolExecutor
   pool=ThreadPoolExecutor(1)
   wait=pool.submit(b.get,base+'rooms/1?after=5&wait=5')
   import time
   time.sleep(.15)
   post(owner,say,text='请各自列出一个最容易遗漏的边界情况。')
   assert wait.result(timeout=2).json()['pending'][0]['post']==6
   pool.shutdown()
   page.locator('article').nth(5).wait_for()
   page.wait_for_timeout(300)
   page.screenshot(path='tests/desk.png')
   page.locator('header .due').click()
   page.locator('.responseQueue h3').last.get_by_text('2 人次').wait_for()
   page.keyboard.press('Escape')
   post(owner,path+'revoke',member=2)
   post(a,say,401,text='无法发言')
   released=next(n for n in owner.get(base+'rooms/1').json()['notes'] if n['id']==t2['task'])
   assert released['assignee'] is None and released['status']=='todo'
   for i in range(60):post(owner,say,text='发言 '+str(i))
   page.reload()
   page.locator('article').nth(39).wait_for()
   assert page.locator('article').count()==40
   page.locator('.flow').evaluate('x=>x.scrollTop=0')
   page.wait_for_timeout(200)
   post(owner,say,text='新消息')
   page.locator('.bottom').wait_for()
   assert page.locator('.flow').evaluate('x=>x.scrollTop')==0
   page.locator('.page').first.click()
   page.locator('article').nth(66).wait_for()
   rail=page.locator('.outlineRail a')
   assert rail.count()==67
   def check_marker(i):
    page.wait_for_function('''i=>{
      const bar=document.querySelector('.outlineRail'), markers=bar.querySelectorAll('[aria-current=true]')
      if(markers.length!==1||markers[0].dataset.active!=='true'||markers[0]!==bar.children[i])return false
      const a=markers[0].getBoundingClientRect(),b=bar.getBoundingClientRect()
      return a.top>=b.top-1 && a.bottom<=b.bottom+1 && getComputedStyle(markers[0],'::before').height==='3px'
    }''',arg=i)
   flow=page.locator('.flow')
   flow.evaluate('el=>el.scrollTop=el.scrollHeight')
   check_marker(66)
   rail.nth(65).click()
   check_marker(65)
   assert page.locator('[data-slot=scrollspy]').count()==1
   rail.nth(65).hover()
   previous=flow.evaluate('el=>el.scrollTop')
   page.mouse.wheel(0,-360)
   page.wait_for_function("y=>document.querySelector('.flow').scrollTop<y",arg=previous)
   page.mouse.move(600,300)
   page.wait_for_function("()=>!document.querySelector('.outlineRail').children[65].hasAttribute('aria-current')")
   page.locator('article').nth(32).evaluate("el=>el.scrollIntoView({block:'center'})")
   check_marker(32)
   page.get_by_label('专注阅读',exact=True).click()
   page.wait_for_timeout(410)
   check_marker(32)
   page.keyboard.press('Escape')
   page.wait_for_timeout(410)
   check_marker(32)
   flow.evaluate('el=>el.scrollTop=0')
   check_marker(0)
   rail.nth(9).hover()
   page.locator('.outlineTip').wait_for()
   assert page.locator('.outlineTip').bounding_box()['y']>0
   page.screenshot(path='tests/outline.png')
   rail.nth(9).click()
   page.locator("#post10:focus").wait_for()
   page.locator('.outlineRail a[href="#post10"][aria-current=true]').wait_for()
   page.locator('.bottom').click()
   page.get_by_text('外观配色',exact=True).click()
   assert page.locator('.swatches button').count()==8
   for opt in page.locator('.swatches button').all(): opt.click()
   page.get_by_text('深海夜',exact=False).click()
   page.keyboard.press('Escape')
   box=page.locator('.editor textarea')
   assert box.evaluate('el=>getComputedStyle(el).resize')=='none'
   h=box.bounding_box()['height']
   box.fill('测试换行')
   box.press('Shift+Enter')
   box.press('Shift+Enter')
   assert box.bounding_box()['height']>h
   box.evaluate("el=>el.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',isComposing:true,bubbles:true}))")
   assert box.input_value().startswith('测试')
   box.fill('请对照两个文件检查')
   page.locator('input[type=file]').set_input_files(['tests/desk.png','README.md'])
   assert page.locator('.chip').count()==2
   box.press('Enter')
   page.locator('.asset .image').first.wait_for()
   assert page.locator('.asset .image img').first.evaluate('async el=>{await el.decode();return el.naturalWidth}')==1280
   page.locator('.asset .image').first.click()
   page.locator('dialog.viewer[open]').wait_for()
   page.keyboard.press('Escape')
   assert b.get(base+'files/2').content==open('README.md','rb').read()
   assert a.get(base+'files/2').status_code==401
   assert requests.get(base+'files/2').status_code==401
   room=post(owner,'rooms',title='隔离')['room']
   post(owner,'rooms/'+str(room)+'/say',403,text='跨讨论',refs=[2])
   page.get_by_label('引用 README.md',exact=True).first.click()
   page.get_by_label('发送',exact=True).click()
   page.locator('.asset').nth(2).wait_for()
   page.reload()
   page.locator('.asset').nth(2).wait_for()
   assert page.locator('html').get_attribute('data-theme')=='night'
   page.wait_for_timeout(300)
   assert page.locator('.flow').evaluate("el=>getComputedStyle(el).scrollbarWidth==='thin'||getComputedStyle(el,'::-webkit-scrollbar').width==='10px'")
   assert page.locator('.outlineRail').evaluate("el=>getComputedStyle(el).scrollbarWidth==='none'")
   page.screenshot(path='tests/night.png')
   page.locator('.timelineLink').click()
   page.locator('.timeEntry').first.wait_for()
   page.wait_for_timeout(280)
   page.screenshot(path='tests/timeline-night.png')
   page.get_by_text('我说的',exact=True).click()
   page.get_by_text('更早记录',exact=True).click()
   page.get_by_text('第 2 页',exact=False).wait_for()
   page.get_by_text('较新记录',exact=True).click()
   page.get_by_text('第 1 页',exact=False).wait_for()
   page.keyboard.press('Escape')
   box.fill('快捷键测试')
   page.locator('.keyMode').click()
   box.press('Enter')
   assert box.input_value().endswith('\n')
   box.press('Control+Enter')
   page.get_by_text('快捷键测试',exact=True).wait_for()
   box.evaluate("""async el=>{
    const png=await (await fetch('/api/files/1')).blob()
    const dt=new DataTransfer()
    dt.items.add(new File([png],'粘贴截图.png',{type:'image/png'}))
    el.dispatchEvent(new ClipboardEvent('paste',{clipboardData:dt,bubbles:true,cancelable:true}))
    const docs=new DataTransfer()
    docs.items.add(new File(['hello'],'拖放测试.txt',{type:'text/plain'}))
    el.dispatchEvent(new DragEvent('drop',{dataTransfer:docs,bubbles:true,cancelable:true}))
   }""".replace("    const docs","    await new Promise(r=>setTimeout(r,60)); const docs"))
   page.locator('.chip').nth(1).wait_for()
   page.get_by_label('移除 拖放测试.txt').click()
   assert page.locator('.chip').count()==1
   long='    开头保留缩进\n\n'+'无截断中文测试0123456789'*6200+'\n\n结尾标记   '
   box.fill(long)
   assert box.input_value()==long
   box.press('Control+Enter')
   page.locator('.prose',has_text='结尾标记').last.wait_for()
   assert owner.get(base+'rooms/1').json()['posts'][-1]['text']==long
   long2=long.replace('结尾标记','纯文本尾部')
   box.fill(long2)
   box.press('Control+Enter')
   page.locator('.prose',has_text='纯文本尾部').last.wait_for()
   assert owner.get(base+'rooms/1').json()['posts'][-1]['text']==long2
   rich=r"""## 回归分析

· 检查分组
· 核对结果

行内公式 $x^2+y^2$ 与 \(\alpha+\beta\)

$$
\hat{\beta}=\frac{\sum_i x_i y_i}{\sum_i x_i^2}
$$

| 变量 | 系数 |
| --- | ---: |
| 收入 | 0.82 |

~~~python
def square(x):
    return x ** 2
~~~

- [x] 检查残差
- [ ] 交叉验证

[参考资料](https://example.org) <script>alert(1)</script>
"""
   box.fill(rich)
   page.locator('.previewToggle').click()
   page.locator('.draftPreview table').wait_for()
   page.locator('.send').click()
   msg=page.locator('article').last
   msg.locator('h2').wait_for()
   assert msg.locator('.katex').count()==3
   assert msg.locator('th').count()==2 and msg.locator('.hljs-keyword').count()>0
   assert msg.locator('script').count()==0 and msg.locator('a[rel*=noopener]').count()==1
   page.evaluate('document.fonts.ready')
   assert page.evaluate("""Array.from(document.fonts).some(f=>f.family.includes('KaTeX')&&f.status==='loaded')""")
   msg.get_by_label('查看原文',exact=True).click()
   assert msg.locator('.rawPost').text_content()==rich
   msg.get_by_label('显示排版',exact=True).click()
   assert msg.locator('li',has_text='检查分组').count()==1
   page.screenshot(path='tests/rich.png')
   page.reload()
   page.locator('article').last.locator('.katex-display').wait_for()
   assert owner.get(base+'rooms/1').json()['posts'][-1]['text']==rich
   for note in owner.get(base+'rooms/1').json()['notes']:
    if note['kind']=='task' and not note['done']:
     post(owner,path+'report',task=note['id'],version=note['version'],status='done',report='验收完成')
   page.locator('.finishedLine').wait_for(timeout=7000)
   assert page.locator('.resultRow:visible').count()==4
   assert not page.locator('.taskWarning:visible').count()
   assert page.locator('.resultRow').evaluate_all('items=>items.every(el=>el.scrollWidth<=el.clientWidth)')
   page.set_viewport_size({'width':390,'height':820})
   assert page.evaluate('document.documentElement.scrollWidth')==390
   page.wait_for_timeout(300)
   page.screenshot(path='tests/compact.png')
   assert page.locator('.flow').evaluate('el=>el.scrollHeight-el.clientHeight-el.scrollTop<3')
   assert page.locator('.flow').evaluate('el=>el.scrollWidth<=el.clientWidth')
   page.locator('.hamburger').click()
   page.locator('dialog nav').wait_for()
   browser.close()
   print('PASS')
 finally:
  s.terminate();s.wait()
