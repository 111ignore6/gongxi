import { DatabaseSync } from 'node:sqlite'
import { randomBytes, createHash } from 'node:crypto'
import { samples } from './sample.mjs'
export const secret=()=>randomBytes(32).toString('base64url')
export const hash=value=>createHash('sha256').update(value).digest('hex')
export function check(ok,message='请求无效',status=400){
  if(!ok) throw Object.assign(new Error(message),{status})
}
function bodyText(text){
  check(typeof text==='string'&&text.trim()&&!text.includes('\0'),'正文不能为空或包含空字符')
  return text
}
function clean(s,max=Number.MAX_SAFE_INTEGER,min=1){
  check(typeof s==='string'&&s.trim().length>=min&&s.trim().length<=max&&!s.includes('\0'),'请检查文字是否为空或超长')
  return s.trim()
}
export function openStore(file,seed){
  const db=new DatabaseSync(file)
  db.exec(`
    PRAGMA journal_mode=WAL;
    PRAGMA busy_timeout=3000;
    CREATE TABLE IF NOT EXISTS rooms(id INTEGER PRIMARY KEY,title TEXT,brief TEXT,star INTEGER DEFAULT 0,archived INTEGER DEFAULT 0,sample INTEGER DEFAULT 0,updated INTEGER);
    CREATE TABLE IF NOT EXISTS people(id INTEGER PRIMARY KEY,name TEXT,room INTEGER REFERENCES rooms,state TEXT,key TEXT UNIQUE,expires INTEGER);
    CREATE TABLE IF NOT EXISTS posts(id INTEGER PRIMARY KEY,room INTEGER REFERENCES rooms,author INTEGER REFERENCES people,text TEXT,time INTEGER,reply INTEGER REFERENCES posts,options TEXT,nonce TEXT,UNIQUE(author,nonce));
    CREATE INDEX IF NOT EXISTS timeline ON posts(room,id);
    CREATE INDEX IF NOT EXISTS members ON people(room);
    CREATE INDEX IF NOT EXISTS replies ON posts(author,reply);
    CREATE TABLE IF NOT EXISTS assets(id INTEGER PRIMARY KEY,room INTEGER REFERENCES rooms,name TEXT,mime TEXT,data BLOB);
    CREATE TABLE IF NOT EXISTS links(post INTEGER REFERENCES posts,asset INTEGER REFERENCES assets,PRIMARY KEY(post,asset));
    CREATE TABLE IF NOT EXISTS votes(post INTEGER REFERENCES posts,member INTEGER REFERENCES people,choice INTEGER,PRIMARY KEY(post,member));
    CREATE INDEX IF NOT EXISTS room_pending ON posts(room,id,author,reply);
    CREATE TABLE IF NOT EXISTS worklog(
      version INTEGER PRIMARY KEY AUTOINCREMENT,task INTEGER REFERENCES notes(id) ON DELETE CASCADE,
      actor INTEGER REFERENCES people(id),assignee INTEGER REFERENCES people(id),plan TEXT,status TEXT,report TEXT,time INTEGER);
    CREATE INDEX IF NOT EXISTS task_history ON worklog(task,version);
    CREATE TABLE IF NOT EXISTS task_round(task INTEGER PRIMARY KEY REFERENCES notes ON DELETE CASCADE,round INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS task_reply(task INTEGER REFERENCES notes ON DELETE CASCADE,round INTEGER,member INTEGER REFERENCES people,response TEXT,time INTEGER,PRIMARY KEY(task,round,member));
    CREATE TABLE IF NOT EXISTS notes(id INTEGER PRIMARY KEY,room INTEGER REFERENCES rooms,source INTEGER REFERENCES posts,text TEXT,kind TEXT,done INTEGER DEFAULT 0);
  `)
  db.exec('CREATE INDEX IF NOT EXISTS note_titles ON notes(room,kind,text)')
  const revisions=new Map()
  const initialRevision=secret()
  const run=(q,...a)=>db.prepare(q).run(...a)
  const get=(q,...a)=>db.prepare(q).get(...a)
  const all=(q,...a)=>db.prepare(q).all(...a)
  function transaction(fn){
    db.exec('BEGIN IMMEDIATE')
    try{ const out=fn();db.exec('COMMIT');return out }
    catch(e){db.exec('ROLLBACK');throw e}
  }
  if(!get('SELECT id FROM people WHERE id=1'))transaction(()=>{
    run("INSERT INTO people(name,state) VALUES('主持人','owner')")
    if(seed)samples(run)
  })
  function join(code){
    const key=secret()
    const user=get("UPDATE people SET key=?,state='active',expires=NULL WHERE key=? AND state='pending' AND expires>? AND room IN (SELECT id FROM rooms WHERE archived=0) RETURNING id,name,room",hash(key),hash(clean(code,100)),Date.now())
    check(user,'邀请已失效、已使用或讨论已归档',403)
    revisions.set(user.room,secret())
    return {...user,key}
  }
  const authenticate=key=>get("SELECT id,name,room,state FROM people WHERE state='active' AND key=?",hash(key))
  const owner=()=>get('SELECT id,name,state FROM people WHERE id=1')
  const list=()=>all('SELECT *, (SELECT max(id) FROM posts WHERE room=rooms.id) AS last FROM rooms ORDER BY updated DESC,id DESC')
  const people=r=>all(`SELECT id,name,CASE WHEN state='pending' AND expires<? THEN 'expired' ELSE state END state FROM people WHERE room=? OR id=1 ORDER BY id`,Date.now(),r)
  function roomFor(user,id){
    check(user.id===1||user.room===id,'没有该讨论的访问权限',403)
    const room=get('SELECT * FROM rooms WHERE id=?',id)
    check(room,'讨论不存在',404)
    return room
  }
  function pending(id,member=0,fields="m.id member,p.id post,substr(p.text,1,100) preview",tail="ORDER BY p.id,m.id"){
    return all(`SELECT ${fields} FROM people m JOIN posts p ON p.room=m.room
      WHERE m.state='active' AND m.room=? AND (?=0 OR m.id=?) AND p.author<>m.id
      AND (p.reply IS NULL OR p.author=1)
      AND NOT EXISTS(SELECT 1 FROM posts a WHERE a.author=m.id AND a.reply=p.id)
      ${tail}`,id,member,member)
  }
  const outstanding=` FROM notes n LEFT JOIN task_round r ON r.task=n.id
    WHERE n.room=? AND n.kind='task' AND n.done=0 AND NOT EXISTS
    (SELECT 1 FROM task_reply a WHERE a.task=n.id AND a.round=coalesce(r.round,0) AND a.member=?)`
  function missing(room,member,limit=40){
    return all('SELECT n.id task,coalesce(r.round,0) round'+outstanding+' ORDER BY n.id LIMIT ?',room,member,limit)
  }
  const tasksSQL=`SELECT n.*,coalesce((SELECT round FROM task_round WHERE task=n.id),0) round,coalesce(w.version,0) version,w.actor,w.assignee,coalesce(w.plan,'默认计划') plan,
    coalesce(w.status,CASE WHEN n.done THEN 'done' ELSE 'todo' END) status,w.report,w.time
    FROM notes n LEFT JOIN worklog w ON w.version=(SELECT max(version) FROM worklog WHERE task=n.id)`
  function record(task,actor,assignee,plan,status,report){
    check(['todo','doing','blocked','done'].includes(status),'状态无效')
    check(assignee||!['doing','blocked'].includes(status),'请先指定负责人')
    check(status!=='blocked'||report,'请填写阻塞原因')
    const old=get(tasksSQL+' WHERE n.id=?',task)
    run('UPDATE notes SET done=? WHERE id=?',+(status==='done'),task)
    const log=run('INSERT INTO worklog(task,actor,assignee,plan,status,report,time) VALUES(?,?,?,?,?,?,?)',
      task,actor,assignee,plan,status,report,Date.now())
    const version=Number(log.lastInsertRowid)
    if(!old.version||old.assignee!==assignee||old.plan!==plan||(old.done&&status!=='done'))
      run('INSERT OR REPLACE INTO task_round(task,round) VALUES(?,?)',task,version)
    return {task,version}
  }
  function read(user,id,q){
    const room=roomFor(user,id)
    if(q.has('timeline')){
      check(user.id===1,'仅组织者可查看时间线',403)
      const mode=q.get('timeline')
      check(['highlights','mine','work','blocked','done'].includes(mode))
      const time=Number(q.get('until')??Number.MAX_SAFE_INTEGER)
      const key=Number(q.get('key')??Number.MAX_SAFE_INTEGER)
      check(Number.isSafeInteger(time)&&time>=0&&Number.isSafeInteger(key))
      // Even post and odd worklog keys both increase within a millisecond.
      const entries=[]
      if(mode==='mine'||mode==='highlights'){
        entries.push(...all(`SELECT time,id*2 AS k,'mine' AS kind,substr(text,1,280) AS title,id AS post
          FROM posts WHERE room=? AND author=1 AND (time,id*2)<(?,?)
          ORDER BY time DESC,id DESC LIMIT 31`,id,time,key))
      }
      if(mode!=='mine'){
        const filter=mode==='highlights'?'AND (prev.status IS NOT w.status OR prev.assignee IS NOT w.assignee OR prev.plan IS NOT w.plan)':
          mode==='work'?'':'AND w.status=?'
        entries.push(...all(`SELECT w.time,w.version*2+1 AS k,w.status AS kind,w.task,w.actor,w.assignee,
          w.plan,substr(n.text,1,180) AS title,substr(w.report,1,280) AS report,
          prev.status AS previous,prev.assignee AS priorOwner
          FROM notes n JOIN worklog w ON w.task=n.id
          LEFT JOIN worklog prev ON prev.version=(SELECT max(version) FROM worklog WHERE task=w.task AND version<w.version)
          WHERE n.room=? AND (w.time,w.version*2+1)<(?,?) ${filter}
          ORDER BY w.time DESC,w.version DESC LIMIT 31`,id,time,key,...(['blocked','done'].includes(mode)?[mode]:[])))
      }
      entries.sort((a,b)=>b.time-a.time||b.k-a.k)
      return {entries:entries.slice(0,30),more:entries.length>30}
    }
    if(q.has('queue')){
      const offset=Number(q.get('queue'))
      check(user.id===1&&Number.isSafeInteger(offset)&&offset>=0)
      return {pending:pending(id,0,undefined,'ORDER BY p.id,m.id LIMIT 40 OFFSET '+offset)}
    }
    if(q.has('history')){
      const task=Number(q.get('history'))
      check(get("SELECT id FROM notes WHERE id=? AND room=? AND kind='task'",task,id),'任务不存在',404)
      return {responses:all('SELECT * FROM task_reply WHERE task=? ORDER BY time DESC',task),history:all('SELECT * FROM worklog WHERE task=? ORDER BY version DESC',task)}
    }
    const after=Number(q.get('after')||0),before=Number(q.get('before')||0)
    const forward=q.has('after')
    check(Number.isSafeInteger(after)&&Number.isSafeInteger(before)&&after>=0&&before>=0&&!(before&&forward))
    const posts=all(`SELECT p.*,s.author AS quotedAuthor, substr(s.text,1,120) AS quoted FROM posts p LEFT JOIN posts s ON p.reply=s.id
      WHERE p.room=? AND p.id ${forward?'>':'<'} ? ORDER BY p.id ${forward?'ASC':'DESC'} LIMIT 41`,id,forward?after:before||Number.MAX_SAFE_INTEGER)
    const more=posts.length>40
    if(more)posts.pop()
    if(!forward)posts.reverse()
    if(posts.length){
      const links=all('SELECT l.post,a.id,a.name,a.mime,length(a.data) size FROM links l JOIN assets a ON l.asset=a.id WHERE l.post IN ('+posts.map(()=>'?').join(',')+')',...posts.map(p=>p.id))
      for(const p of posts)p.files=links.filter(f=>f.post===p.id)
    }
    if(before||q.has('postsOnly'))return {posts,more}
    const ui=user.id===1&&q.has('ui')
    const rev=revisions.get(id)||initialRevision
    const result={posts,more,rev}
    if(user.id!==1){
      result.taskPending=missing(id,user.id)
      result.taskPendingCount=get('SELECT count(*) total'+outstanding,id,user.id).total
    }else{
      result.taskAttention=all("SELECT id member,name FROM people WHERE room=? AND state='active'",id)
        .map(m=>({...m,count:get('SELECT count(*) total'+outstanding,id,m.member).total}))
    }
    if(ui){
      result.due=pending(id,0,'m.id member,p.id post','').map(x=>[x.member,x.post])
    }else result.pending=pending(id,user.id===1?0:user.id)
    const notes=ui&&q.get('rev')===rev?undefined:all(tasksSQL+' WHERE n.room=? ORDER BY n.id DESC',id)
    if(notes&&user.id===1){
      const totals=new Map(all("SELECT a.task,count(*) total FROM task_reply a JOIN notes n ON a.task=n.id JOIN people p ON p.id=a.member LEFT JOIN task_round r ON r.task=a.task WHERE n.room=? AND p.state='active' AND a.round=coalesce(r.round,0) GROUP BY a.task",id).map(x=>[x.task,x.total]))
      for(const n of notes)if(n.kind==='task')n.unanswered=n.done?0:result.taskAttention.length-(totals.get(n.id)||0)
    }
    return {...result,room,people:people(id).filter(p=>user.id===1||!['pending','expired'].includes(p.state)),
      votes:all('SELECT v.* FROM votes v JOIN posts p ON v.post=p.id WHERE p.room=?',id),
      notes}
  }
  function search(query){
    const term=clean(query,120)
    return all(`SELECT p.id,p.room,r.title,r.sample,substr(p.text,max(1,instr(lower(p.text),lower(?))-22),100) text FROM posts p JOIN rooms r ON p.room=r.id
      WHERE instr(lower(p.text),lower(?))>0 OR instr(lower(r.title),lower(?))>0 GROUP BY p.id ORDER BY p.id DESC LIMIT 60`,term,term,term)
  }
  function create(b){
    return transaction(()=>{
      const opening=b.brief??''
      check(typeof opening==='string'&&!opening.includes('\0'))
      const room=Number(run('INSERT INTO rooms(title,brief,updated) VALUES(?,?,?)',clean(b.title,80),opening.length<=500?opening.trim():'',Date.now()).lastInsertRowid)
      if(b.brief?.trim())run('INSERT INTO posts(room,author,text,time) VALUES(?,1,?,?)',room,opening,Date.now())
      return {room}
    })
  }
  function write(user,id,action,b){
    const room=roomFor(user,id)
    const admin=user.id===1
    check(admin||['say','vote','plan','claim','report','respond'].includes(action),'仅组织者可操作',403)
    check(!room.archived||['edit','revoke'].includes(action),'讨论已归档，请先恢复',409)
    function source(post){
      const p=get('SELECT id,options FROM posts WHERE room=? AND id=?',id,Number(post))
      check(p,'原发言不存在')
      return p.id
    }
    function person(value){
      if(!value)return null
      const member=Number(value)
      check(people(id).some(p=>p.id===member&&['owner','active'].includes(p.state)),'负责人不在当前讨论')
      return member
    }
    if(!admin&&['plan','claim','report'].includes(action))check(!pending(id,user.id,'1','LIMIT 1').length,'请先回应待处理的发言',409)
    switch(action){
      case 'respond': {
        check(!admin,'组织者无需代答',403)
        const replies=b.responses??[b]
        check(Array.isArray(replies)&&replies.length&&replies.length<=40,'每批回应 1 到 40 项任务')
        for(const item of replies){
          const task=get(tasksSQL+" WHERE n.id=? AND n.room=? AND n.kind='task'",Number(item?.task),id)
          check(task,'任务不存在',404)
          check(item.round===task.round,'任务已重新分派，请重新读取',409)
          const response=bodyText(item.response)
          check(!/^(收到|好的?|明白|了解|已阅|ok|知道了|无|同意|已读|已完成|确认)[。！.! ]*$/i.test(response.trim()),'请说明具体安排、困难或协作意见')
          run('INSERT INTO task_reply VALUES(?,?,?,?,?) ON CONFLICT(task,round,member) DO UPDATE SET response=excluded.response,time=excluded.time',task.id,task.round,user.id,response,Date.now())
        }
        return {ok:true,remaining:missing(id,user.id)}
      }
      case 'plan': {
        const plan=clean(b.plan??'默认计划',60)
        const origin=b.source?source(b.source):null
        check(admin||origin,'请关联计划来源发言')
        check(Array.isArray(b.tasks)&&b.tasks.length>0&&b.tasks.length<=30,'每次可添加 1 至 30 个任务')
        const tasks=b.tasks.map(item=>{
          const text=clean(item?.text)
          const assignee=person(item.assignee)
          check(admin||!assignee||assignee===user.id,'只能为自己认领任务',403)
          check(!get(tasksSQL+" WHERE n.room=? AND n.kind='task' AND n.text=? AND coalesce(w.plan,'默认计划')=?",id,text,plan),'计划内已有同名任务',409)
          const n=run("INSERT INTO notes(room,source,text,kind) VALUES(?,?,?,'task')",id,origin,text)
          return record(Number(n.lastInsertRowid),user.id,assignee,plan,'todo','')
        })
        return {tasks}
      }
      case 'claim':
      case 'report':
      case 'done': {
        const task=get(tasksSQL+" WHERE n.room=? AND n.kind='task' AND n.id=?",id,Number(b.task??b.note))
        check(task,'任务不存在',404)
        check(b.version===task.version,'任务已更新，请重新查看后再操作',409)
        if(action==='claim'){
          check(!task.assignee&&!task.done,'该任务不可认领',409)
          return record(task.id,user.id,user.id,task.plan,'doing',clean(b.report??'',Number.MAX_SAFE_INTEGER,0))
        }
        check(admin||user.id===task.assignee,'仅负责人或组织者可更新',403)
        check(admin||(!('assignee' in b)&&!('plan' in b)),'仅组织者可调配',403)
        const assigned='assignee' in b?person(b.assignee):task.assignee
        const status=action==='done'?(b.done?'done':'todo'):b.status
        const report=clean(b.report??'',Number.MAX_SAFE_INTEGER,admin?0:1)
        return record(task.id,user.id,assigned,clean(b.plan??task.plan,60),status,report)
      }
      case 'edit':
        run('UPDATE rooms SET title=?,brief=?,star=?,archived=? WHERE id=?',clean(b.title??room.title,80),clean(b.brief??room.brief,500,0),+(!!(b.star??room.star)),+(!!(b.archived??room.archived)),id)
        break
      case 'invite': {
        const code=secret(),name=clean(b.name,30)
        check(!people(id).some(p=>p.name.toLowerCase()===name.toLowerCase()&&!['expired','revoked'].includes(p.state)),'该名字已经使用，请换个称呼')
        const member=run("INSERT INTO people(name,room,state,key,expires) VALUES(?,?,'pending',?,?)",name,id,hash(code),Date.now()+1800000)
        return {code,member:Number(member.lastInsertRowid)}
      }
      case 'revoke':
        check(run("UPDATE people SET key=NULL,state='revoked' WHERE room=? AND id=? AND state IN ('active','pending')",id,Number(b.member)).changes,'成员不存在')
        for(const task of all(tasksSQL+' WHERE n.room=? AND w.assignee=? AND n.done=0',id,Number(b.member)))
          record(task.id,user.id,null,task.plan,'todo','原负责人已离开，等待重新分派')
        break
      case 'say': {
        const files=b.files??[],refs=b.refs??[]
        check(Array.isArray(files)&&Array.isArray(refs)&&files.length+refs.length<=6,'最多 6 个附件')
        check(!files.length||admin,'仅组织者可上传',403)
        const names=[]
        let bytes=0
        for(const f of files){
          check(Buffer.isBuffer(f.data)&&f.data.length,'不能上传空文件')
          f.name=clean(f.name,240).replace(/[\\/\x00-\x1f]/g,'_')
          bytes+=f.data.length
          names.push(f.name)
        }
        const ids=[...new Set(refs.map(Number))]
        for(const key of ids){
          const a=get('SELECT name FROM assets WHERE room=? AND id=?',id,key)
          check(a,'无法引用其他讨论的文件',403)
          names.push(a.name)
        }
        check(bytes<=16*1024*1024,'附件合计不能超过 16 MB',413)
        const text=bodyText(admin&&names.length&&!b.text?.trim()?'附件 · '+names.join('、'):b.text)
        const nonce=b.nonce?clean(b.nonce,80):null
        if(nonce){
          const old=get('SELECT id,room,text FROM posts WHERE author=? AND nonce=?',user.id,nonce)
          if(old){ check(old.room===id&&old.text===text,'重复的请求编号',409);return {post:old.id} }
        }
        if(!admin){
          const missingTasks=missing(id,user.id,10)
          if(missingTasks.length)throw Object.assign(new Error('暂停发言。请 GET /api/rooms/'+id+' 查看 taskPending 和 notes，再 POST /api/rooms/'+id+'/respond 提交 {task,round,response}。所有未完成任务均须回应，包括分给别人的任务。待回应编号 '+missingTasks.map(t=>t.task).join(', ')),{status:409,taskPending:missingTasks})
          const due=pending(id,user.id,'p.id post','ORDER BY p.id LIMIT 10')
          check(!due.length||(!b.options&&Number.isSafeInteger(b.reply)&&pending(id,user.id,'1','AND p.id='+b.reply).length),'请先逐条回应，待回应编号（前十项） '+due.map(x=>x.post).join(', '),409)
          check(!b.reply||!b.options,'投票请作为新发言发布')
          check(!/^(收到|好的?|明白|了解|已阅|ok|知道了)[。！.! ]*$/i.test(text.trim()),'请给出针对原文的具体回应')
        }
        let options=null
        if(b.options){
          check(Array.isArray(b.options)&&b.options.length>=2&&b.options.length<=5,'需要 2 至 5 个选项')
          const labels=b.options.map(o=>clean(o,60))
          check(new Set(labels).size===labels.length,'选项不能重复')
          options=JSON.stringify(labels)
        }
        const post=run('INSERT INTO posts(room,author,text,time,reply,options,nonce) VALUES(?,?,?,?,?,?,?)',id,user.id,text,Date.now(),b.reply?source(b.reply):null,options,nonce)
        for(const f of files){
          const h=f.data.subarray(0,12).toString('hex')
          const mime=h.startsWith('89504e470d0a1a0a')?'image/png':h.startsWith('ffd8ff')?'image/jpeg':/^47494638(37|39)61/.test(h)?'image/gif':/^52494646.{8}57454250/.test(h)?'image/webp':'application/octet-stream'
          ids.push(Number(run('INSERT INTO assets(room,name,mime,data) VALUES(?,?,?,?)',id,f.name,mime,f.data).lastInsertRowid))
        }
        for(const key of ids)run('INSERT INTO links VALUES(?,?)',Number(post.lastInsertRowid),key)
        run('UPDATE rooms SET updated=? WHERE id=?',Date.now(),id)
        return {post:Number(post.lastInsertRowid)}
      }
      case 'vote': {
        const poll=get('SELECT options FROM posts WHERE room=? AND id=?',id,Number(b.post))
        check(poll?.options&&Number.isInteger(b.choice)&&b.choice>=0&&b.choice<JSON.parse(poll.options).length,'选项不存在')
        run('INSERT OR REPLACE INTO votes VALUES(?,?,?)',Number(b.post),user.id,b.choice)
        break
      }
      case 'note':
        check(['task','decision'].includes(b.kind))
        run('INSERT INTO notes(room,source,text,kind) VALUES(?,?,?,?)',id,source(b.source),clean(b.text),b.kind)
        break
      case 'unnote': {
        const old=get(tasksSQL+' WHERE n.room=? AND n.id=?',id,Number(b.note))
        check(old&& (old.kind!=='task'||b.version===old.version),'任务已更新，请重新查看',409)
        check(run('DELETE FROM notes WHERE room=? AND id=?',id,Number(b.note)).changes)
        break
      }
      default: check(false,'接口不存在',404)
    }
    return {ok:true}
  }
  function rename(name){
    const value=clean(name,30)
    check(!get("SELECT id FROM people WHERE id<>1 AND name=? AND state IN ('sample','pending','active')",value),'名称与成员重复')
    run('UPDATE people SET name=? WHERE id=1',value)
  }
  function asset(user,id){
    const row=get('SELECT room FROM assets WHERE id=?',id)
    check(row,'附件不存在',404)
    roomFor(user,row.room)
    return get('SELECT name,mime,data FROM assets WHERE id=?',id)
  }
  function apply(u,id,a,b){
    const result=['say','plan','report','claim','done','revoke','respond'].includes(a)?transaction(()=>write(u,id,a,b)):write(u,id,a,b)
    if(['plan','report','claim','done','revoke','note','unnote','respond'].includes(a))revisions.set(id,secret())
    return result
  }
  return {asset,close:()=>db.close(),list,owner,read,join,authenticate,write:apply,search,create,rename}
}
