import test from 'node:test'
import assert from 'node:assert/strict'
import {openStore} from '../store.mjs'

function setup(t){
  const db=openStore(':memory:',false)
  t.after(()=>db.close())
  const owner=db.owner()
  const {room}=db.create({title:'Thread',brief:'First question'})
  const {code}=db.write(owner,room,'invite',{name:'Tester'})
  const member=db.authenticate(db.join(code).key)
  return {db,owner,room,member,code}
}

test('one-time invitations and mandatory replies', t=>{
  const {db,room,member,code}=setup(t)
  assert.throws(()=>db.join(code),{status:403})
  const view=()=>db.read(member,room,new URLSearchParams())
  const post=b=>db.write(member,room,'say',b)
  assert.equal(view().pending.length,1)
  assert.throws(()=>post({text:'New question'}),{status:409})
  const answer={text:'A concrete reply',reply:view().pending[0].post,nonce:'once'}
  assert.deepEqual(post(answer),post(answer))
  assert.equal(view().pending.length,0)
  assert.equal(view().posts.length,2)
  post({text:'New question'})
})

test('files remain scoped to the room and access ends on revocation', t=>{
  const {db,room,owner,member}=setup(t)
  const other=db.create({title:'Other'}).room
  db.write(owner,room,'say',{text:'Example',files:[{name:'x.txt',data:Buffer.from('example')}]})
  const file=db.read(member,room,new URLSearchParams()).posts.at(-1).files[0]
  assert.equal(Buffer.from(db.asset(member,file.id).data).toString(),'example')
  assert.throws(()=>db.read(member,other,new URLSearchParams()),{status:403})
  assert.throws(()=>db.write(owner,other,'say',{text:'Ref',refs:[file.id]}),{status:403})
  const second=db.join(db.write(owner,room,'invite',{name:'Second'}).code)
  db.write(owner,room,'revoke',{member:second.id})
  assert.ok(!db.authenticate(second.key))
})

test('plan updates are atomic, versioned, room scoped and traceable', t=>{
  const {db,room,owner,member}=setup(t)
  const write=(actor,action,b)=>db.write(actor,room,action,b)
  const snapshot=()=>db.read(owner,room,new URLSearchParams()).notes
  const batch={source:1,plan:'Iteration',tasks:[{text:'Design'},{text:'Build'}]}
  assert.throws(()=>write(member,'plan',batch),{status:409})
  write(member,'say',{reply:1,text:'I suggest splitting design and implementation.'})
  assert.throws(()=>write(member,'plan',{...batch,tasks:[{text:'Design'},{text:'Build',assignee:1}]}),{status:403})
  assert.equal(snapshot().length,0)
  const [a,b]=write(member,'plan',batch).tasks
  const claim=write(member,'claim',a)
  assert.throws(()=>write(owner,'claim',a),{status:409})
  assert.throws(()=>write(owner,'unnote',{note:a.task,version:a.version}),{status:409})
  assert.throws(()=>write(member,'report',{...claim,status:'blocked',report:''}),{status:400})
  const blocked=write(member,'report',{...claim,status:'blocked',report:'Missing input'})
  const done=write(member,'report',{...blocked,status:'done',report:'Reviewed'})
  const query=new URLSearchParams({history:a.task})
  assert.equal(db.read(member,room,query).history.length,4)
  const other=db.create({title:'Other'}).room
  assert.throws(()=>db.read(owner,other,query),{status:404})
  write(member,'claim',b)
  write(owner,'revoke',{member:member.id})
  assert.equal(snapshot().find(n=>n.id===b.task).assignee,null)
  assert.equal(snapshot().find(n=>n.id===a.task).assignee,member.id)
  write(owner,'unnote',{note:a.task,version:done.version})
  assert.equal(snapshot().length,1)
})

test('original task notes remain editable and archived rooms reject new work',t=>{
  const {db,owner,room}=setup(t)
  db.write(owner,room,'note',{kind:'task',source:1,text:'Existing task'})
  const [old]=db.read(owner,room,new URLSearchParams()).notes
  assert.equal(old.version,0)
  db.write(owner,room,'report',{task:old.id,version:0,assignee:1,status:'doing'})
  db.write(owner,room,'edit',{archived:true})
  assert.throws(()=>db.write(owner,room,'plan',{tasks:[{text:'Another'}]}),{status:409})
})

test('all AI must respond before speaking, including replies, completed work and reassignment', t=>{
  const {db,room,owner,member}=setup(t)
  const second=db.authenticate(db.join(db.write(owner,room,'invite',{name:'Observer'}).code).key)
  const read=u=>db.read(u,room,new URLSearchParams())
  const write=(u,a,b)=>db.write(u,room,a,b)
  const [assigned,free]=write(owner,'plan',{tasks:[{text:'Prepare release',assignee:member.id},{text:'Review'}]}).tasks
  const respond=u=>write(u,'respond',{responses:read(u).taskPending.map(x=>({...x,response:'Dependency review for '+x.task}))})
  const say=u=>write(u,'say',{text:'I will check the data.',reply:1})
  for(const u of [member,second]){
    assert.equal(read(u).taskPendingCount,2)
    assert.throws(()=>say(u),{status:409})
    assert.throws(()=>write(u,'say',{text:'Free post'}),{status:409})
    assert.throws(()=>write(u,'respond',{...read(u).taskPending[0],response:'收到'}),{status:400})
  }
  const old=read(second).taskPending[0]
  const completed=write(owner,'report',{...assigned,status:'done'})
  assert.deepEqual(read(second).taskPending.map(x=>x.task),[free.task])
  assert.equal(read(owner).notes.find(n=>n.id===assigned.task).unanswered,0)
  respond(member)
  say(member)
  assert.throws(()=>say(second),{status:409})
  respond(second)
  say(second)
  write(owner,'report',{...completed,status:'todo',assignee:second.id})
  assert.throws(()=>write(second,'respond',{...old,response:'Old revision'}),{status:409})
  assert.deepEqual(read(owner).taskAttention.map(a=>a.count),[1,1])
  assert.throws(()=>write(member,'say',{text:'Not mine'}),{status:409})
  respond(member)
  write(member,'say',{text:'Confirmed impact on my work.'})
  const newcomer=db.authenticate(db.join(write(owner,'invite',{name:'New'}).code).key)
  assert.equal(read(newcomer).taskPendingCount,2)
  assert.throws(()=>write(newcomer,'respond',{responses:[{...read(newcomer).taskPending[0],response:'Fine for me'},{task:free.task,round:-1,response:'Wrong version'}]}),{status:409})
  assert.equal(read(newcomer).taskPendingCount,2)
})

test('completion releases everyone immediately and reopening alone requires another response',t=>{
  const {db,room,owner,member}=setup(t)
  const read=u=>db.read(u,room,new URLSearchParams())
  const [task]=db.write(owner,room,'plan',{tasks:[{text:'Ship',assignee:member.id}]}).tasks
  const done=db.write(owner,room,'report',{...task,status:'done'})
  const late=db.authenticate(db.join(db.write(owner,room,'invite',{name:'Late'}).code).key)
  assert.deepEqual(read(owner).taskAttention.map(a=>a.count),[0,0])
  assert.equal(read(late).taskPendingCount,0)
  db.write(member,room,'say',{text:'Release is ready for review.',reply:1})
  db.write(owner,room,'report',{...done,status:'todo'})
  assert.deepEqual(read(owner).taskAttention.map(a=>a.count),[1,1])
  assert.equal(read(member).taskPendingCount,1)
})

test('opening and reply retain long source, whitespace and unicode',t=>{
  const {db,owner}=setup(t)
  const text='    code\n\n'+('测量 📐 '.repeat(30000))+'  \n'
  const {room}=db.create({title:'Long form',brief:text})
  db.write(owner,room,'say',{text,reply:2})
  assert.deepEqual(db.read(owner,room,new URLSearchParams()).posts.map(p=>p.text),[text,text])
})

test('organizer timeline separates updates and paginates posts and tasks without repeats',t=>{
  const {db,owner,room,member}=setup(t)
  const now=Date.now()+1
  t.mock.method(Date,'now',()=>now)
  const read=(timeline,extra={})=>db.read(owner,room,new URLSearchParams({timeline,...extra}))
  assert.throws(()=>db.read(member,room,new URLSearchParams('timeline=mine')),{status:403})
  const [task]=db.write(owner,room,'plan',{tasks:[{text:'Draft',assignee:member.id}]}).tasks
  const first=db.write(owner,room,'report',{...task,status:'doing'})
  db.write(owner,room,'report',{...first,status:'doing',report:'Halfway'})
  assert.equal(read('work').entries.length,3)
  assert.equal(read('highlights').entries.length,3)
  for(let i=0;i<35;i++)db.write(owner,room,'say',{text:'Review '+i})
  const a=read('highlights'),last=a.entries.at(-1)
  db.write(owner,room,'say',{text:'Another'})
  const b=read('highlights',{until:last.time,key:last.k})
  assert.equal(a.entries[0].title,'Review 34')
  assert.equal(b.entries.some(e=>e.title==='Another'),false)
  assert.equal(a.more,true)
  assert.equal(b.more,false)
  assert.equal(new Set([...a.entries,...b.entries].map(x=>x.k)).size,38)
})
