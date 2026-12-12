import { DatabaseSync } from 'node:sqlite'
import { randomBytes, createHash } from 'node:crypto'
import { samples } from './sample.mjs'
export const secret=()=>randomBytes(32).toString('base64url')
export const hash=value=>createHash('sha256').update(value).digest('hex')
export function check(ok,message='请求无效',status=400){
  if(!ok) throw Object.assign(new Error(message),{status})
}
function clean(s,max=8000,min=1){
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
    CREATE TABLE IF NOT EXISTS notes(id INTEGER PRIMARY KEY,room INTEGER REFERENCES rooms,source INTEGER REFERENCES posts,text TEXT,kind TEXT,done INTEGER DEFAULT 0);
  `)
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
  function pending(id,member=0){
    return all(`SELECT m.id member,p.id post,substr(p.text,1,100) preview FROM people m JOIN posts p ON p.room=m.room
      WHERE m.state='active' AND m.room=? AND (?=0 OR m.id=?) AND p.author<>m.id
      AND (p.reply IS NULL OR p.author=1)
      AND NOT EXISTS(SELECT 1 FROM posts a WHERE a.author=m.id AND a.reply=p.id)
      ORDER BY p.id`,id,member,member)
  }
  function read(user,id,q){
    const room=roomFor(user,id)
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
    const result={posts,more,pending:pending(id,user.id===1?0:user.id)}
    if(before)return result
    return {...result,room,people:people(id).filter(p=>user.id===1||!['pending','expired'].includes(p.state)),
      votes:all('SELECT v.* FROM votes v JOIN posts p ON v.post=p.id WHERE p.room=?',id),
      notes:all('SELECT * FROM notes WHERE room=? ORDER BY id DESC',id)}
  }
  function search(query){
    const term=clean(query,120)
    return all(`SELECT p.id,p.room,r.title,r.sample,substr(p.text,max(1,instr(lower(p.text),lower(?))-22),100) text FROM posts p JOIN rooms r ON p.room=r.id
      WHERE instr(lower(p.text),lower(?))>0 OR instr(lower(r.title),lower(?))>0 GROUP BY p.id ORDER BY p.id DESC LIMIT 60`,term,term,term)
  }
  function create(b){
    return transaction(()=>{
      const room=Number(run('INSERT INTO rooms(title,brief,updated) VALUES(?,?,?)',clean(b.title,80),clean(b.brief??'',500,0),Date.now()).lastInsertRowid)
      if(b.brief?.trim())run('INSERT INTO posts(room,author,text,time) VALUES(?,1,?,?)',room,b.brief.trim(),Date.now())
      return {room}
    })
  }
  function write(user,id,action,b){
    const room=roomFor(user,id)
    const admin=user.id===1
    check(admin||['say','vote'].includes(action),'仅组织者可操作',403)
    check(!room.archived||['edit','revoke'].includes(action),'讨论已归档，请先恢复',409)
    function source(post){
      const p=get('SELECT id,options FROM posts WHERE room=? AND id=?',id,Number(post))
      check(p,'原发言不存在')
      return p.id
    }
    switch(action){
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
        const text=clean(admin&&names.length&&!b.text?.trim()?'附件 · '+names.join('、'):b.text)
        const nonce=b.nonce?clean(b.nonce,80):null
        if(nonce){
          const old=get('SELECT id,room,text FROM posts WHERE author=? AND nonce=?',user.id,nonce)
          if(old){ check(old.room===id&&old.text===text,'重复的请求编号',409);return {post:old.id} }
        }
        if(!admin){
          const due=pending(id,user.id)
          check(!due.length||(!b.options&&due.some(x=>x.post===Number(b.reply))),'请先逐条回应，待回应编号 '+due.map(x=>x.post).join(', '),409)
          check(!b.reply||!b.options,'投票请作为新发言发布')
          check(!/^(收到|好的?|明白|了解|已阅|ok|知道了)[。！.! ]*$/i.test(text),'请给出针对原文的具体回应')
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
        run('INSERT INTO notes(room,source,text,kind) VALUES(?,?,?,?)',id,source(b.source),clean(b.text,300),b.kind)
        break
      case 'done':
        check(run("UPDATE notes SET done=? WHERE room=? AND id=? AND kind='task'",+!!b.done,id,Number(b.note)).changes)
        break
      case 'unnote':
        check(run('DELETE FROM notes WHERE room=? AND id=?',id,Number(b.note)).changes)
        break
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
  return {asset,close:()=>db.close(),list,owner,read,join,authenticate,write:(u,id,a,b)=>a==="say"?transaction(()=>write(u,id,a,b)):write(u,id,a,b),search,create,rename}
}
