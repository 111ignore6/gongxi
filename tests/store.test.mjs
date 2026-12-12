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
