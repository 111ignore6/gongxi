import http from 'node:http'
import {mkdirSync,writeFileSync,readFileSync,existsSync} from 'node:fs'
import {join} from 'node:path'
import {homedir} from 'node:os'
import {execFile} from 'node:child_process'
import {createHmac} from 'node:crypto'
import {openStore,secret,hash,check} from './store.mjs'

const port=Number(process.env.COSEAT_PORT||4591)
const home=process.env.COSEAT_HOME||join(process.env.LOCALAPPDATA||homedir(),'CoSeatRoundtable')
const url='http://127.0.0.1:'+port
const open=process.argv.includes('--open')
const launchPath=join(home,'launch.key')
const signature=(key,value)=>createHmac('sha256',key).update(value).digest('hex')
const launchKey=secret(),sessions=new Set(),issued=new Map(),listeners=new Set()
let db
function launch(key){
  const stamp=Date.now()+'.'+secret()
  const target=url+'/#'+stamp+'.'+signature(key,stamp)
  if(open) execFile('rundll32.exe',['url.dll,FileProtocolHandler',target],{windowsHide:true},err=>{if(err)console.error('无法打开浏览器，请重新启动。')})
  else if(process.env.COSEAT_TEST==='1')console.log(target)
}
const send=(res,data)=>{res.setHeader('Content-Type','application/json; charset=utf-8');res.end(JSON.stringify(data))}
const sleepers=new Set()
function waitForChange(room,res,seconds){
  return new Promise(resolve=>{
    const finish=()=>{clearTimeout(timer);sleepers.delete(entry);res.off('close',finish);resolve()}
    const entry={room,finish}
    const timer=setTimeout(finish,Math.min(25,seconds)*1000)
    sleepers.add(entry);res.once('close',finish)
  })
}
function emit(room){
  for(const entry of sleepers)if(entry.room===room)entry.finish()
  for(const stream of listeners)stream.write('data: '+room+'\n\n')
}
const pulse=setInterval(()=>{for(const stream of listeners)stream.write(': ping\n\n')},25000)
pulse.unref()
const server=http.createServer(async(req,res)=>{
  res.setHeader('Cache-Control','no-store')
  res.setHeader('X-Content-Type-Options','nosniff')
  res.setHeader('Referrer-Policy','no-referrer')
  res.setHeader('Content-Security-Policy',"default-src 'self'; img-src 'self' blob:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; style-src 'self' 'unsafe-inline'")
  try{
    check(req.headers.host==='127.0.0.1:'+port&&(!req.headers.origin||req.headers.origin===url),'来源不符',403)
    const {pathname:path,searchParams:q}=new URL(req.url,url)
    const post=req.method==='POST'
    check(post||req.method==='GET','请求方式不支持',405)
    if(!path.startsWith('/api/')){
      check(!post&&(path==='/'||/^\/(assets\/[a-zA-Z0-9_.-]+\.(js|css|woff2|woff|ttf)|mark.svg|camp.svg)$/.test(path)),'资源不存在',404)
      const file=join(import.meta.dirname,'app',path==='/'?'index.html':path)
      check(existsSync(file),'请先构建前端',404)
      res.setHeader('Content-Type',({woff2:'font/woff2',woff:'font/woff',ttf:'font/ttf','css':'text/css','js':'text/javascript','html':'text/html','svg':'image/svg+xml'})[file.split('.').pop()])
      return res.end(readFileSync(file))
    }
    if(!post&&path==='/api/check')return send(res,{proof:signature(launchKey,'proof:'+q.get('challenge'))})
    const cookie='coseat'+port
    const sid=req.headers.cookie?.split('; ').find(x=>x.startsWith(cookie+'='))?.slice(cookie.length+1)
    const identify=()=>req.headers.authorization?db.authenticate(req.headers.authorization.replace(/^Bearer /,'')):
      sid&&sessions.has(hash(sid))?db.owner():null
    const publicPost=['/api/unlock','/api/join'].includes(path)
    if(post&&!publicPost)check(identify(),'请先登录',401)
    let b={}
    const multi=post&&req.headers['content-type']?.startsWith('multipart/form-data;')
    if(post&&!multi){
      check(req.headers['content-type']?.split(';')[0]==='application/json','仅支持 JSON',415)
      let raw=''
      req.setEncoding('utf8')
      for await(const chunk of req){raw+=chunk;if(publicPost)check(raw.length<65536,'请求过长',413)}
      try{b=JSON.parse(raw)}catch{check(false)}
      check(b&&typeof b==='object')
    }
    if(path==='/api/unlock'&&post){
      const [t,n,s]=String(b.ticket).split('.')
      for(const [k,v] of issued)if(Date.now()-v>90000)issued.delete(k)
      check(Math.abs(Date.now()-Number(t))<90000&&signature(launchKey,t+'.'+n)===s&&!issued.has(s),'请重新双击 COSEAT.cmd',403)
      issued.set(s,Number(t))
      const session=secret()
      sessions.add(hash(session))
      res.setHeader('Set-Cookie',cookie+'='+session+'; HttpOnly; Path=/api; SameSite=Strict')
      return send(res,{ok:true})
    }
    if(path==='/api/join'&&post){
      const result=db.join(b.code)
      emit(result.room)
      return send(res,result)
    }
    const user=identify()
    check(user,'请双击新版 COSEAT.cmd 打开共席',401)
    const asset=path.match(/^\/api\/files\/(\d+)$/)
    if(asset&&!post){
      const f=db.asset(user,Number(asset[1]))
      const inline=f.mime.startsWith('image/')&&!q.has('download')
      res.setHeader('Content-Type',inline?f.mime:'application/octet-stream')
      res.setHeader('Content-Disposition',(inline?'inline':'attachment')+"; filename*=UTF-8''"+encodeURIComponent(f.name))
      res.setHeader('Cross-Origin-Resource-Policy','same-origin')
      return res.end(f.data)
    }
    if(multi){
      check(user.id===1&&req.headers.origin===url&&/^\/api\/rooms\/\d+\/say$/.test(path),'仅本机组织者可上传',403)
      const length=Number(req.headers['content-length'])
      check(length>0,'缺少请求长度',413)
      const parts=[]
      for await(const chunk of req)parts.push(chunk)
      const form=await new Response(Buffer.concat(parts),{headers:{'Content-Type':req.headers['content-type']}}).formData()
      const message=form.get('message')
      try{b=JSON.parse(typeof message==='string'?message:await message.text())}catch{check(false,'无效发言')}
      const files=form.getAll('file')
      check(files.length<=6,'最多 6 个附件')
      b.files=await Promise.all(files.map(async file=>({name:file.name,data:Buffer.from(await file.arrayBuffer())})))
    }
    const route=path.match(/^\/api\/rooms\/(\d+)(?:\/([a-z]+))?$/)
    if(route){
      const id=Number(route[1])
      check(post===!!route[2])
      if(!post){
        const first=db.read(user,id,q)
        const seconds=Number(q.get('wait'))
        if(first.pending&&user.id!==1&&seconds>0&&q.has('after')&&!first.posts.length&&!first.pending.length&&!first.taskPendingCount&&!first.room.archived){
          await waitForChange(id,res,seconds)
          if(res.destroyed)return
          check(db.authenticate(req.headers.authorization.replace(/^Bearer /,'')),'访问已撤销',401)
          return send(res,db.read(user,id,q))
        }
        return send(res,first)
      }
      const result=db.write(user,id,route[2],b)
      emit(id)
      return send(res,result)
    }
    check(user.id===1,'仅组织者可操作',403)
    if(!post&&path==='/api/events'){
      res.writeHead(200,{'Content-Type':'text/event-stream','Connection':'keep-alive'})
      listeners.add(res)
      res.write('retry: 1800\ndata: 0\n\n')
      res.on('close',()=>listeners.delete(res))
      return
    }
    if(!post&&path==='/api/search')return send(res,db.search(q.get('q')))
    if(path==='/api/rooms'){
      if(!post)return send(res,{rooms:db.list(),owner:user})
      const created=db.create(b)
      emit(created.room)
      return send(res,created)
    }
    if(post&&path==='/api/profile'){db.rename(b.name);emit(0);return send(res,{ok:true})}
    check(false,'接口不存在',404)
  }catch(e){
    if(!e.status)console.error(e.message)
    res.statusCode=e.status||500
    send(res,{taskPending:e.taskPending,error:e.status?e.message:'操作失败，请检查本地服务'})
  }
})
server.on('error',async e=>{
  if(e.code==='EADDRINUSE'&&open&&existsSync(launchPath)){
    const key=readFileSync(launchPath,'utf8')
    const challenge=secret()
    const response=await fetch(url+'/api/check?challenge='+challenge,{redirect:'error',signal:AbortSignal.timeout(2000)}).catch(()=>null)
    if(response?.ok&&(await response.json()).proof===signature(key,'proof:'+challenge))return launch(key)
  }
  console.error('端口不可用，未关闭任何进程。',e.code)
  process.exitCode=1
})
server.listen(port,'127.0.0.1',()=>{
  mkdirSync(home,{recursive:true})
  db=openStore(join(home,'roundtable.sqlite'),process.env.COSEAT_DEMO==='1')
  writeFileSync(launchPath,launchKey,{mode:0o600})
  console.log('共席已启动 '+url+'   Ctrl+C 停止')
  launch(launchKey)
})
