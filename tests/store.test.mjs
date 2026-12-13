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
