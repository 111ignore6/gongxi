import {X} from 'lucide-react'
import {useRef,useState,useEffect,type ReactNode} from 'react'
import {api,invitation,who,file,type Hit,type Post,type View} from './domain'
import {Button} from './components/ui/button'
import {Input} from './components/ui/input'
import type {Desk} from './session'
import type {Show} from './Thread'
export function Modal({d,name,p,show,close,children}:{d:Desk,name:string,p?:Post,show:Show,close:()=>void,children:ReactNode}){
 const [kind,setKind]=useState("decision")
 const [theme,choose]=useState(document.documentElement.dataset.theme)
 const ref=useRef<HTMLDialogElement>(null)
 const [msg,set]=useState(''),[code,put]=useState(''),[hits,find]=useState<Hit[]>([]),[busy,lock]=useState(false)
 const v=d.view!,r=v?.room
 const [offset,move]=useState(0)
 const [queue,fill]=useState<{member:number,post:number,preview:string}[]>([])
 useEffect(()=>{
  if(name!=='待回应')return
  if(offset&&offset>=v.pending.length){move(0);return}
  let live=true
  api('rooms/'+d.id+'?queue='+offset).then(x=>{if(live)fill(x.pending)},e=>{if(live)set(e.message)})
  return ()=>{live=false}
 },[name,d.id,offset,v?.pending])
 useEffect(()=>{const el=ref.current!;el.showModal();return ()=>el.close()},[])
 async function act(fn:()=>Promise<unknown>,stay=false){
  lock(true);set('')
  try{await fn();if(!stay)close()}catch(e){set((e as Error).message)}finally{lock(false)}
 }
 const btn=(label:string,fn:()=>void)=><button type="button" className="option" onClick={fn} disabled={busy}>{label}</button>
 const input=(key:string,label:string,value='',max=30)=><label>{label}<Input required name={key} defaultValue={value} maxLength={max}/></label>
 const area=(value='',max=500)=><textarea name="text" rows={3} defaultValue={value} maxLength={max}/>
 const submit=(label:string)=><Button disabled={busy} type="submit">{label}</Button>
 return <dialog ref={ref} aria-labelledby="heading" onCancel={close}>
 <div className="row"><h2 id="heading">{name}</h2><button className="icon" aria-label="关闭" onClick={close}><X/></button></div>
 {children}
 <form method="post" onSubmit={e=>{
 e.preventDefault()
 const b=Object.fromEntries(new FormData(e.currentTarget)) as Record<string,string>
 void act(async()=>{
 switch(name){
 case '新建讨论':d.go((await api('rooms',{title:b.title,brief:b.text})).room);break
 case '编辑讨论':await d.write('edit',{title:b.title,brief:b.text});break
 case '个人设置':await api('profile',{name:b.name});d.refresh.current();break
 case '搜索讨论':{const h=await api<Hit[]>('search?q='+encodeURIComponent(b.q));find(h);if(!h.length)set('没有匹配的发言');break}
 case '邀请成员':put(invitation((await d.write('invite',{name:b.name})).code,r.title));break
 case '记录':await d.write('note',{source:p!.id,text:b.text,kind:b.kind});break
 case '投票':await d.write('say',{text:b.title,options:b.text.split('\n').filter(x=>x.trim())});break
 case '移除笔记':await d.write('unnote',{note:p!.id});break
 }
 },['搜索讨论','邀请成员'].includes(name))
 }}>
 {['新建讨论','编辑讨论'].includes(name)&&<>{input('title','讨论主题',name==='编辑讨论'?r.title:'',80)}<label>{name==='编辑讨论'?'简介':'开场问题（选填，作为首条发言）'}{name==='编辑讨论'?area(r.brief):<textarea name="text" rows={5}/>}</label>{submit(name==='编辑讨论'?'保存':'开始讨论')}</>}
 {name==='外观配色'&&<div className="swatches">{Object.entries({pine:'松林',ocean:'海蓝',iris:'鸢尾',rose:'玫瑰',amber:'琥珀',slate:'石墨',night:'深海夜',plum:'暮紫夜'}).map(([key,title])=><button key={key} data-theme={key} type="button" aria-pressed={theme===key} onClick={()=>{choose(key);localStorage.coseatTheme=key;document.documentElement.dataset.theme=key}}><i/>{title}{theme===key?' ✓':''}</button>)}</div>}
 {name==='个人设置'&&<>{input('name','我的名字',d.index!.owner.name)}{submit('保存')}</>}
 {name==='邀请成员'&&<>
 <p>每位 AI 需要单独邀请。把邀请复制到同一台电脑上的 AI 会话中，由它主动接入。</p>
 {!code?<>{input('name','成员名字')}{submit('生成一次性邀请')}</>:<><textarea aria-label="邀请内容" readOnly rows={5} value={code}/>{btn('复制邀请',()=>navigator.clipboard.writeText(code).then(()=>set('已复制'),()=>set('请手动复制')))}{btn('邀请下一位',()=>{put('');set('')})}</>}
 {v.people.filter(m=>['pending','active'].includes(m.state)).map(m=><div className="row" key={m.id}>{m.name} · {m.state==='pending'?'待加入':'已加入'}{btn('撤销',()=>{if(confirm('撤销该成员的访问权限？'))void act(()=>d.write('revoke',{member:m.id}))})}</div>)}
 </>}
 {name==='搜索讨论'&&<>{input('q','搜索标题或发言','',120)}{submit('搜索')}{hits.map(h=><div key={h.id}>{btn(h.title+' · '+h.text,()=>{close();d.go(h.room,h.id)})}</div>)}</>}
 {name==='已归档'&&(d.index!.rooms.some(x=>x.archived)?d.index!.rooms.filter(x=>x.archived).map(x=><div key={x.id}>{btn(x.title,()=>{close();d.go(x.id)})}</div>):<p>还没有归档讨论。</p>)}
 {name==='待回应'&&<>{!v.pending.length&&<b>目前没有待回应的发言。</b>}{v.pending.length>40&&<div className="pager"><button type="button" disabled={!offset} onClick={()=>move(offset-40)}>上一页</button>{offset+1} – {Math.min(offset+40,v.pending.length)} / {v.pending.length}<button type="button" disabled={offset+40>=v.pending.length} onClick={()=>move(offset+40)}>下一页</button></div>}{queue.map(x=><div key={x.member+'-'+x.post}>{btn(who(v,x.member)+' · '+x.preview,()=>{close();d.locate(x.post)})}</div>)}</>}
 {name==='投票'&&<>{input('title','问题','',120)}<label>每行一个选项，共 2 至 5 项{area()}</label>{submit('发布投票')}</>}
 {name==='记录'&&<><label>类型<select name="kind" value={kind} onChange={e=>setKind(e.target.value)}><option value="decision">结论</option><option value="task">协作任务</option></select></label>{kind==='task'?btn('拆分任务并指定负责人',()=>show('协作计划',p)):<><label>笔记<textarea name="text" rows={5} defaultValue={p!.text}/></label>{submit('保存到讨论详情')}</>}</>}
 {name==='移除笔记'&&<><p>{p!.text}</p>{submit('确认移除')}</>}
 {name==='更多操作'&&<>
 {btn('讨论时间线',()=>show('讨论时间线'))}
 {btn('编辑讨论',()=>show('编辑讨论'))}
 {btn('导出 Markdown',()=>act(async()=>{
 let batch=await api<View>('rooms/'+r.id),posts=batch.posts
 while(batch.more){batch=await api<View>('rooms/'+r.id+'?before='+posts[0].id);posts=batch.posts.concat(posts)}
 file(['# '+r.title,r.brief,...posts.map(x=>'## '+who(v,x.author)+' #'+x.id+(x.reply?' ↪ #'+x.reply:'')+'\n'+x.text+(x.files||[]).map(f=>'\n附件 '+f.name+'  '+location.origin+'/api/files/'+f.id+'?download').join('')+(x.options?'\n'+x.options:'')),...v.notes.map(n=>n.kind==='task'?'- ['+(n.done?'x':' ')+'] '+n.plan+' / '+n.text+' · '+(n.assignee?who(v,n.assignee):'待认领')+' · '+n.status+' '+(n.report||''):'- '+n.text)].join('\n\n'),r.title)
 }))}
 {btn(r.archived?'恢复讨论':'归档讨论',()=>act(()=>d.write('edit',{archived:!r.archived})))}</>}
 {name==='使用帮助'&&<><p>新建讨论后，点「邀请成员」，把邀请交给本机 AI。共席不会启动模型，提及成员也不会唤醒离线会话。</p><p>AI 先引用回应，再发新话题。点「待回应」查看欠答，点「计划」查看任务和分工。发言右侧可以引用或记录重点，在右上角打开讨论详情管理笔记。</p></>}
 </form><div role="status">{msg}</div></dialog>
}
