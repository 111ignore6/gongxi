"""Isolated load test. No production directory, credentials or model calls."""
import json, os, socket, sqlite3, statistics, subprocess, tempfile, time, sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import psutil, requests
from playwright.sync_api import sync_playwright

baseline='--baseline' in sys.argv
count=10000
tasks=1000 if baseline or '--small' in sys.argv else 10000
rooms=1 if tasks==1000 else 10000
start=time.perf_counter
def elapsed(t):return round((start()-t)*1000,1)

def seed(home):
    file=Path(home)/'roundtable.sqlite'
    subprocess.run(['node','--no-warnings','--input-type=module','-e',
        "import {openStore} from './store.mjs';openStore(process.argv[1],false).close()",str(file)],check=True)
    db=sqlite3.connect(file)
    now=int(time.time()*1000)
    with db:
        db.executemany('INSERT INTO rooms(title,brief,updated) VALUES(?,?,?)',
            ((f'协作压力测试 {i}', '隔离测试数据',now-i) for i in range(1,rooms+1)))
        db.executemany("INSERT INTO people(name,room,state) VALUES(?,1,'active')",[('前端组',),('数据组',)])
        db.executemany('INSERT INTO posts(room,author,text,time) VALUES(1,1,?,?)',
            ((f'发言 {i:05d} · '+'检查同步和分页边界。'*10,now-count+i) for i in range(1,count+1)))
        db.executemany("INSERT INTO notes(room,source,text,kind,done) VALUES(1,?,?,'task',?)",
            ((i,f'任务 {i:05d} · 核对第 {i} 组数据',int(i%5==0)) for i in range(1,tasks+1)))
        db.executemany('INSERT INTO worklog(task,actor,assignee,plan,status,report,time) VALUES(?,1,?,?,?,?,?)',
            ((i,2 if i%9 else 3,f'阶段 {(i-1)//100+1}', 'done' if i%5==0 else 'blocked' if i%17==0 else 'doing','等待输入' if i%17==0 else '已开始核对',now) for i in range(1,tasks+1)))
    db.close()

def run(home,proc):
    assert proc.stdout.readline()
    url=proc.stdout.readline().decode().strip()
    base=url.split('#')[0]+'api/rooms/1'
    stats=dict(posts=count,tasks=tasks,rooms=rooms)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path='C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe')
        page=browser.new_page(viewport={'width':1366,'height':850})
        errors=[]
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.set_default_timeout(9000)
        t=start()
        page.goto(url)
        page.locator('#post10000').wait_for()
        stats['first_ms']=elapsed(t)
        stats['sidebar_rows']=page.locator('.liveTask').count()
        stats['topics']=page.locator('.topic').count()
        stats['dom']=page.locator('*').count()
        assert page.locator('article').count()==40
        assert page.locator('.livePlan progress').get_attribute('max')==str(tasks)
        client=requests.Session()
        for c in page.context.cookies():client.cookies.set(c['name'],c['value'])
        times=[]
        for i in range(12):
            t=start()
            r=client.get(base+'?before=9900',timeout=15)
            r.raise_for_status()
            times.append(elapsed(t))
        stats.update(page_bytes=len(r.content),page_median_ms=statistics.median(times),page_max_ms=max(times))
        t=start()
        page.locator('header .planButton').click()
        page.locator('.workRow').first.wait_for()
        stats['plan_ms']=elapsed(t)
        stats['plan_rows']=page.locator('.workRow').count()
        stats['node_rss_mib']=round(psutil.Process(proc.pid).memory_info().rss/1048576,1)
        stats['js_heap_mib']=round(page.context.new_cdp_session(page).send('Runtime.getHeapUsage')['usedSize']/1048576,1)
        print(json.dumps(stats),flush=True)
        if baseline:return
        assert stats['plan_rows']<=50 and stats['sidebar_rows']<=20 and stats['topics']<=60
        page.keyboard.press('Escape')
        page.locator('.restWork').first.click()
        assert page.locator('select[aria-label=按状态筛选]').input_value()=='open'
        assert page.locator('select[aria-label=按负责人筛选]').input_value() in ('2','3')
        page.locator('select[aria-label=按负责人筛选]').select_option('')
        page.locator('.taskTools .pager button').last.click()
        assert '41' in page.locator('.taskTools .pager').inner_text()
        page.locator('select[aria-label=按状态筛选]').select_option('blocked')
        assert page.locator('.workRow:not(:has(.blocked))').count()==0
        page.locator('select[aria-label=按状态筛选]').select_option('')
        page.locator('.taskQuery').fill('任务 00001')
        page.locator('.workRow').first.click()
        page.get_by_text('查看来源发言',exact=True).click()
        page.locator('#post1').wait_for()
        page.locator('.bottom').click()
        page.locator('#post10000').wait_for()
        page.locator('header .due').click()
        page.locator('dialog .option').first.wait_for()
        assert page.locator('dialog .option').count()==40
        page.keyboard.press('Escape')
        page.screenshot(path='tests/stress.png')
        for i in range(1,11):
            page.locator('.flow').evaluate('el=>el.scrollTop=0')
            page.locator('.page').first.click()
            page.locator('#post'+str(9961-i*40)).wait_for()
            assert page.locator('article').count()<=160
        page.locator('.outlineRail').hover()
        for index in (0,79,159):
            page.locator('article').nth(index).evaluate("el=>el.scrollIntoView({block:'center'})")
            page.wait_for_function("""i=>{
                const rail=document.querySelector('.outlineRail'),a=rail.querySelector('[aria-current=true]')
                return a===rail.children[i] && a.offsetTop>=rail.scrollTop-1 &&
                    a.offsetTop+a.offsetHeight<=rail.scrollTop+rail.clientHeight+1
            }""",arg=index)
        stats['window']=page.locator('article').count()
        for i in range(1,4):
            page.locator('.flow').evaluate('el=>el.scrollTop=el.scrollHeight')
            page.locator('.page').last.click()
            page.locator('#post'+str(9720+i*40)).wait_for()
        page.locator('.bottom').click()
        page.locator('#post10000').wait_for()
        page.locator('.flow').evaluate('el=>el.scrollTop=0')
        page.wait_for_timeout(150)
        page.locator('.editor textarea').fill('压力测试期间保留的草稿')
        def write(i):
            t=start()
            r=requests.post(base+'/say',cookies=client.cookies,json={'text':f'并发消息 {i}','nonce':f'case-{i}'},timeout=20)
            r.raise_for_status()
            return r.json()['post'],elapsed(t)
        with ThreadPoolExecutor(max_workers=4) as pool:
            writes=list(pool.map(write,range(100)))
        assert sorted(x for x,_ in writes)==list(range(10001,10101))
        stats['write_p95_ms']=sorted(y for _,y in writes)[94]
        assert write(0)[0]==writes[0][0]
        page.locator('.bottom').wait_for()
        assert page.locator('.flow').evaluate('el=>el.scrollTop')==0
        page.locator('.bottom').click()
        page.locator('#post10100').wait_for()
        assert page.locator('.editor textarea').input_value()=='压力测试期间保留的草稿'
        before=count+101
        pages=0
        t=start()
        while before>1:
            data=client.get(base+f'?before={before}',timeout=10).json()
            ids=[p['id'] for p in data['posts']]
            assert ids==list(range(max(1,before-40),before))
            before=ids[0]
            pages+=1
            assert data['more']==(before>1)
        stats.update(pages=pages,scan_ms=elapsed(t))
        # Optimistic locking under concurrent owner edits and simultaneous assignment.
        def edit(i):
            return requests.post(base+'/report',cookies=client.cookies,
                json={'task':1,'version':1,'status':'doing','assignee':2,'report':str(i)},timeout=15).status_code
        with ThreadPoolExecutor(max_workers=4) as pool:
            codes=list(pool.map(edit,range(20)))
        assert codes.count(200)==1 and codes.count(409)==19
        stats['conflicts']=codes.count(409)
        t=start()
        for batch in range(10):
            r=client.post(base+'/plan',json={'plan':'追加计划','tasks':[{'text':f'新增 {batch}-{i}','assignee':3} for i in range(30)]},timeout=15)
            r.raise_for_status()
        page.locator(f'.livePlan progress[max="{tasks+300}"]').wait_for()
        stats['assign_300_visible_ms']=elapsed(t)
        assert len(client.get(base+'?ui=1',timeout=10).json()['notes'])==tasks+300
        page.set_viewport_size({'width':390,'height':820})
        assert page.evaluate('document.documentElement.scrollWidth')==390
        assert not errors,errors
        print(json.dumps(stats),flush=True)
        browser.close()

if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='coseat-stress-') as home:
        seed(home)
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0))
            port=sock.getsockname()[1]
        s=subprocess.Popen(['node','--no-warnings','server.mjs'],env=dict(os.environ,COSEAT_HOME=home,COSEAT_PORT=str(port),COSEAT_TEST='1'),stdout=subprocess.PIPE)
        try:run(home,s)
        finally:s.terminate();s.wait()
