import os,tempfile,subprocess,requests
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as tmp:
 s=subprocess.Popen(['node','--no-warnings','server.mjs'],env=dict(os.environ,COSEAT_HOME=tmp,COSEAT_PORT='47129',COSEAT_TEST='1'),stdout=subprocess.PIPE)
 try:
  s.stdout.readline()
  url=s.stdout.readline().decode().strip()
  with sync_playwright() as pw:
   browser=pw.chromium.launch(executable_path='C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe')
   page=browser.new_page(viewport={'width':1280,'height':800})
   page.on('pageerror',lambda e:print(e))
   page.set_default_timeout(4500)
   page.goto(url)
   page.get_by_text('新建讨论',exact=True).first.click()
   page.locator('input[name=title]').fill('离线笔记的同步方案')
   page.locator('dialog textarea').fill('如果两台设备同时编辑同一篇笔记，如何保留两边的改动？')
   page.get_by_text('开始讨论').click()
   page.locator('article').first.wait_for()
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
   page.screenshot(path='tests/sidebar.png')
   side.get_by_text('验证多端并发',exact=True).click()
   page.locator('.logLine').first.wait_for()
   page.keyboard.press('Escape')
   page.get_by_label('协作计划',exact=True).click()
   assert page.locator('dialog progress').get_attribute('value')=='1'
   page.get_by_text('按成员',exact=True).click()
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
   assert page.locator('dialog').evaluate('e=>e.scrollWidth<=e.clientWidth')
   page.keyboard.press('Escape')
   page.set_viewport_size({'width':1280,'height':800})
   page.get_by_role('button',name='讨论详情',exact=True).click()
   page.reload()
   page.locator('article').first.wait_for()
   assert page.locator('aside').count()==0
   page.get_by_role('button',name='讨论详情',exact=True).click()
   page.locator('aside .livePlan progress').wait_for()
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
   page.get_by_text('待回应 2',exact=True).click()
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
   rail.nth(9).hover()
   page.locator('.outlineTip').wait_for()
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
   page.screenshot(path='tests/night.png')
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
   page.set_viewport_size({'width':390,'height':820})
   assert page.evaluate('document.documentElement.scrollWidth')==390
   page.locator('.hamburger').click()
   page.locator('dialog nav').wait_for()
   browser.close()
   print('PASS')
 finally:
  s.terminate();s.wait()
