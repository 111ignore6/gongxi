import {Markdown} from './RichText'
import {useEffect,useState} from 'react'
import {CircleCheck,ArrowLeft,ChevronDown,ChevronRight,Plus,UsersRound,ListChecks} from 'lucide-react'
import {Button} from './components/ui/button'
import {Input} from './components/ui/input'
import {Avatar} from './Art'
import {api,members,who,type Note,type Update,type Post} from './domain'
import type {Desk} from './session'
import './Plan.css'

export const states={todo:'待开始',doing:'进行中',blocked:'受阻',done:'已完成'}
const stamp=(t:number)=>new Date(t).toLocaleString('zh-CN',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit'})
export type Focus={member?:number,status?:string,plan?:string}
export function Plan({d,close,source,initial,focus}:{focus?:Focus,d:Desk,close:()=>void,source?:Post,initial?:Note}){
 const v=d.view!
 const tasks=v.notes.filter(n=>n.kind==='task')
 const names=[...new Set(tasks.map(t=>t.plan))]
 const people=members(v).filter(m=>m.state!=='sample')
 const owner=(id:number|null)=>id?who(v,id):'待认领'
 const [mode,modeTo]=useState<'list'|'edit'|'add'>(initial?'edit':source?'add':'list')
 const [group,groupBy]=useState(false)
 const [filter,filterBy]=useState(focus?.plan||'')
 const [query,search]=useState('')
 const [page,turn]=useState(0)
 const [state,pick]=useState(focus?.status||'')
 const [member,assign]=useState(String(focus?.member??''))
 const [selected,select]=useState<Note|undefined>(initial)
 const [answers,answer]=useState<{member:number,round:number,response:string,time:number}[]>([])
 const [log,history]=useState<Update[]>([])
 const [busy,lock]=useState(false)
 const [error,warn]=useState('')
 const [status,change]=useState<string>(initial?.status||'todo')
 const latest=tasks.find(t=>t.id===selected?.id)
 const readonly=!!v.room.archived
 const visible=filter&&names.includes(filter)?tasks.filter(t=>t.plan===filter):tasks
 const done=visible.filter(t=>t.done).length
 const blocked=visible.filter(t=>t.status==='blocked').length
 const groups=new Map<string,Note[]>()
 const needle=query.trim().toLowerCase()
 const matched=visible.filter(t=>(!member||String(t.assignee||0)===member)&&(!state||(state==='unanswered'?t.unanswered>0:state==='open'?!t.done:state==='free'?!t.assignee&&!t.done:t.status===state))&&(!needle||[t.text,t.plan,owner(t.assignee),t.report].join(' ').toLowerCase().includes(needle)))
 const pages=Math.max(1,Math.ceil(matched.length/40))
 const current=Math.min(page,pages-1)
 const start=current*40
 for(const t of matched){
   const k=group?String(t.assignee||0):t.plan
   if(!groups.has(k))groups.set(k,[])
   groups.get(k)!.push(t)
 }
 let offset=0
 const sections=[...groups].map(([key,rows])=>{
   const slice=rows.slice(Math.max(0,start-offset),Math.max(0,start+40-offset))
   offset+=rows.length
   return {key,rows,slice}
 }).filter(s=>s.slice.length)
 function open(t:Note){
   warn('');history([]);answer([]);select(t);change(t.status);modeTo('edit')
 }
 function back(){modeTo('list');select(undefined);warn('')}
 useEffect(()=>{
   if(!selected)return
   let live=true
   api<{history:Update[],responses:typeof answers}>('rooms/'+d.id+'?history='+selected.id).then(r=>{if(live){history(r.history);answer(r.responses)}},e=>{if(live)warn(e.message)})
   return ()=>{live=false}
 },[selected,d.id,latest?.version,v.notes])
 async function remove(task:Note){
   if(!confirm('移除这项任务及其进展记录？原始发言会保留。'))return
   lock(true)
   try{await d.write('unnote',{note:task.id,version:task.version});filterBy('');search('');pick('');assign('');turn(0);back()}
   catch(e){warn((e as Error).message)}finally{lock(false)}
 }
 async function save(e:React.FormEvent<HTMLFormElement>){
   e.preventDefault()
   const b=Object.fromEntries(new FormData(e.currentTarget)) as Record<string,string>
   lock(true);warn('')
   try{
     const assignee=Number(b.assignee)||null
     if(selected)await d.write('report',{task:selected.id,version:selected.version,assignee,plan:b.plan,status,report:b.report})
     else await d.write('plan',{source:source?.id,plan:b.plan,tasks:b.tasks.split('\n').map(text=>text.trim()).filter(Boolean).map(text=>({text,assignee}))})
     filterBy('');search('');pick('');assign('');turn(0);back()
   }catch(e){warn((e as Error).message)}finally{lock(false)}
 }
 return <section className="planBoard">
 {mode==='list'?<>
  <div className="planBar">
    <select aria-label="筛选计划" value={filter} onChange={e=>{filterBy(e.target.value);turn(0)}}><option value="">全部计划</option>{names.map(n=><option key={n}>{n}</option>)}</select>
    <div className="planSwitch"><button aria-pressed={!group} onClick={()=>{groupBy(false);turn(0)}}><ListChecks/>按计划</button><button aria-pressed={group} onClick={()=>{groupBy(true);turn(0)}}><UsersRound/>按成员</button></div>
    {!readonly&&<Button onClick={()=>modeTo('add')}><Plus/>添加任务</Button>}
  </div>
  {visible.length?<><div className="planTotal" role="status">
   <div><b>{Math.round(done/visible.length*100)}%</b> 完成 {done} / {visible.length} <span>{visible.filter(t=>t.status==='doing').length} 进行中　{blocked} 受阻</span></div>
   <progress aria-label="任务完成进度" max={visible.length} value={done}/>
  </div>
   {(tasks.length>1||query||member||state)&&<div className="taskTools">
   <div><Input className="taskQuery" aria-label="搜索任务" placeholder="搜索任务、负责人或进展" value={query} onChange={e=>{search(e.target.value);turn(0)}}/>
   <select aria-label="按负责人筛选" value={member} onChange={e=>{assign(e.target.value);turn(0)}}><option value="">全部成员</option><option value="0">待认领</option>{v.people.filter(p=>!['pending','expired'].includes(p.state)).map(p=><option key={p.id} value={p.id}>{p.name}</option>)}</select>
   <select aria-label="按状态筛选"  value={state} onChange={e=>{pick(e.target.value);turn(0)}}><option value="">全部状态</option><option value="unanswered">待回应</option><option value="open">未完成</option><option value="free">待认领</option>{Object.entries(states).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></div>
   {pages>1&&<div className="pager"><button disabled={!current} onClick={()=>turn(current-1)}>上一页</button>{matched.length?start+1:0} – {Math.min(start+40,matched.length)} / {matched.length}<button disabled={current+1===pages} onClick={()=>turn(current+1)}>下一页</button></div>}
   {!matched.length&&<p className="filterEmpty">{state==='unanswered'&&!query&&!member?'当前范围内没有待回应任务。':'没有符合条件的任务。'} <button type="button" onClick={()=>{search('');assign('');pick('');turn(0)}}>清除筛选</button></p>}
   </div>}
  {sections.map(({key,rows,slice})=><section className="workGroup" key={key}>
   <h3>{group?owner(Number(key)):key}<small>{state||member||needle?'匹配 '+rows.length+' 项':rows.filter(t=>t.done).length+' / '+rows.length+' 完成'}</small></h3>
   {slice.map(t=><button className="workRow" key={t.id} onClick={()=>open(t)}>
    <span className={'workState '+t.status}>{states[t.status]}</span>
    <span className="workText"><b>{t.text}</b>{t.unanswered>0&&<small className="attention">{t.unanswered} 人未回应</small>}<small>{group&&t.plan+' · '}{t.report||(!t.assignee&&!t.done?'尚未分派':'暂无进展说明')}</small></span>
    <span className="workOwner">{!!t.assignee&&<Avatar name={owner(t.assignee)} user={t.assignee===1}/>}{owner(t.assignee)}</span>
    <small>{t.time?stamp(t.time):'—'}</small><ChevronRight/>
   </button>)}
  </section>)}
  <small>按已完成的任务数统计。状态由负责人或组织者更新，时间为最近一次更新。</small></>:<div className="planEmpty"><ListChecks/><b>把讨论结论拆成任务</b><p>为任务指定负责人，或留给成员主动认领。也可以从发言的「记录」菜单创建计划。</p></div>}
 </>:<>
   <button className="planBack" onClick={back}><ArrowLeft/>返回计划</button>
   <h3>{selected?.text||'添加任务'}</h3>
   {!!(selected?.source||source?.id)&&<button className="planBack" onClick={()=>{close();d.locate(selected?.source||source!.id)}}>查看来源发言 <ChevronRight/></button>}
   {selected&&latest?.version!==selected.version?<p role="alert">任务已变更。{latest&&<button onClick={()=>open(latest)}>载入最新进展</button>}</p>:
   !readonly&&<form key={selected?.version??'create'} onSubmit={save} method="post" aria-label="任务分工">
    <label>所属计划<Input name="plan" list="plans" required maxLength={60} defaultValue={selected?.plan||filter||names[0]||v.room.title.slice(0,60)}/></label>
    <datalist id="plans">{names.map(n=><option key={n} value={n}/>)}</datalist>
    {!selected&&<label>任务清单（每行一项，最多 30 项）<textarea required rows={4} name="tasks" defaultValue={source?.text} placeholder="整理样本数据&#10;核对分析结果"/></label>}
    <label>指定负责人（直接生效）<select name="assignee" onChange={e=>{if(selected&&Number(e.target.value)!==(selected.assignee||0))change('todo')}} defaultValue={selected?.assignee||''}><option value="">待认领</option>{people.map(m=><option key={m.id} value={m.id}>{m.name}</option>)}
    {!!selected?.assignee&&!people.some(m=>m.id===selected.assignee)&&<option value={selected.assignee} disabled>{owner(selected.assignee)}（已离开）</option>}</select></label>
    {selected&&<><label>状态<select value={status} onChange={e=>change(e.target.value)}>{Object.entries(states).map(([k,n])=><option key={k} value={k}>{n}</option>)}</select></label>
    <label>{status==='blocked'?'阻塞原因（必填）':'本次进展或成果位置'}<textarea name="report" rows={2} required={status==='blocked'} defaultValue={selected.status==='blocked'?selected.report||'':''}/></label></>}
    <small>指定后无需对方同意。创建、改派或重新开启任务后，全体 AI 必须逐项回应才能发言。完成后无需补答。</small>
    <Button type="submit" disabled={busy}>{selected?'保存进展':'加入计划'}</Button>
    {selected&&<button className="removeWork" type="button" disabled={busy} onClick={()=>remove(selected)}>移除任务</button>}
   </form>}
   {error&&<p role="alert">{error}</p>}
   {selected&&latest&&<section className="workGroup"><h3>任务回应 <small>{latest.done?'已完成 · 无需回应':latest.unanswered+' 人未回应'}</small></h3>
   {people.filter(m=>m.state==='active').map(m=>{
     const a=answers.find(x=>x.member===m.id&&x.round===latest.round)
     return <div key={m.id} className="logLine"><b>{m.name}{m.id===latest.assignee?' · 负责人':''}</b> <small>{a?stamp(a.time):latest.done?'无需回应':'未回应 · 暂不能发言'}</small>
       {a&&<div className="responseText"><Markdown text={a.response}/></div>}</div>
   })}
   {answers.some(x=>x.round!==latest.round)&&<details><summary>此前分工的回应</summary>{answers.filter(x=>x.round!==latest.round).map(x=><p key={x.round+'-'+x.member}>{owner(x.member)} · {stamp(x.time)}　{x.response}</p>)}</details>}
   </section>}
   {selected&&<section className="workGroup"><h3>进展记录</h3>{!log.length&&<small>暂无记录</small>}{log.map(l=><div className="logLine" key={l.version}><small>{stamp(l.time!)} · {owner(l.actor)} 更新 · {l.plan}</small><div>{owner(l.assignee)} · {states[l.status]}　{l.report&&<Markdown text={l.report}/>}</div></div>)}</section>}
 </>}
 </section>
}
export function LivePlan({d,inspect}:{d:Desk,inspect:(task?:Note,focus?:Focus)=>void}){
 const v=d.view!
 const all=v.notes.filter(n=>n.kind==='task')
 const plans=[...new Set(all.map(n=>n.plan))]
 const [chosen,choose]=useState('')
 const filter=plans.includes(chosen)?chosen:''
 const rows=filter?all.filter(n=>n.plan===filter):all
 const completed=rows.filter(n=>n.done).sort((a,b)=>b.version-a.version)
 const finished=completed.length===rows.length
 const count=(s:string)=>rows.filter(n=>n.status===s).length
 const order={blocked:0,doing:1,todo:2,done:3}
 const groups=new Map<number|null,Note[]>()
 for(const t of rows.filter(n=>!n.done).sort((a,b)=>order[a.status]-order[b.status]||b.version-a.version)){
   if(!groups.has(t.assignee))groups.set(t.assignee,[])
   groups.get(t.assignee)!.push(t)
 }
 const owner=(id:number|null)=>id?who(v,id):'待认领'
 return <section className="livePlan">
   <div className="planHeading"><button className="liveTitle" onClick={()=>inspect(undefined,{plan:filter})} title="打开完整协作计划"><ListChecks/>协作计划<ChevronRight/></button>
   {plans.length>1&&<label className="planSwitch"><span aria-hidden="true">{filter||"全部计划"}</span><ChevronDown/><select title={filter||"全部计划"} aria-label="侧栏计划筛选" value={filter} onChange={e=>choose(e.target.value)}>
    <option value="">全部计划</option>{plans.map(n=><option key={n}>{n}</option>)}
   </select></label>}</div>
   {rows.length?<><div className="planTotal" role="status" aria-live="polite" data-finished={finished}>
    {finished?<div className="finishedLine"><CircleCheck/>全部完成 <small>{completed.length} 项任务</small></div>:<>
    <div><strong title={filter||(plans.length===1?plans[0]:'全部计划')}>{plans.length>1?'任务进度':plans[0]}</strong><b>{Math.round(100*completed.length/rows.length)}%</b></div>
    </>}
    <progress aria-label="侧栏完成进度" value={completed.length} max={rows.length}/>
    {!finished&&<div className="liveCounts"><small>完成 {completed.length}/{rows.length}</small><small>进行中 {count('doing')}</small><small className={count('blocked')?'alertCount':''}>受阻 {count('blocked')}</small></div>}
   </div>
   {v.taskAttention?.some(a=>a.count>0)&&<button className="taskWarning" title="查看全部计划中仍需回应的任务" onClick={()=>inspect(undefined,{status:'unanswered'})}>
     <b>{filter?'全部计划 · ':''}任务待回应<ChevronRight/></b><span>{v.taskAttention.filter(a=>a.count).map(a=>a.name+' '+a.count+' 项').join('、')}</span><small>以上成员回应后可继续发言</small></button>}
   {[...groups.entries()].slice(0,5).map(([id,items])=><div key={id??0} className="liveMember">
    <div className="row">{id?<Avatar name={owner(id)} user={id===1}/>:<UsersRound/>}<b>{owner(id)}</b><small>{items.length} 项</small></div>
    {items.slice(0,2).map(t=><button className="liveTask" key={t.id} onClick={()=>inspect(t)} title={t.report||t.text}>
      <span className={'workState '+t.status}>{states[t.status]}</span><span>{t.text}</span>
      {(t.report||(!filter&&plans.length>1))&&<small>{!filter&&plans.length>1?t.plan+' · ':''}{t.report||'暂无回报'}</small>}
    </button>)}
    {items.length>2&&<button className="restWork" onClick={()=>inspect(undefined,{member:id||0,status:"open",plan:filter})}>另有 {items.length-2} 项 ›</button>}
   </div>)}
   {groups.size>5&&<button className="restWork" onClick={()=>inspect()}>查看其余 {groups.size-5} 组 ›</button>}
   {!!completed.length&&<details key={filter+String(finished)} open={finished} className="recentWork">
    <summary>{finished?'最近完成':'已完成 · '+completed.length}</summary>
    {completed.slice(0,finished?4:3).map(t=><button className="resultRow" key={t.id} onClick={()=>inspect(t)} title={t.text}>
      <span>{t.text}</span>
      <small>{t.assignee?owner(t.assignee):'未指定负责人'}{t.time&&<time>{stamp(t.time)}</time>}</small>
    </button>)}
    {completed.length>(finished?4:3)&&<button className="allResults" onClick={()=>inspect(undefined,{status:'done',plan:filter})}>查看全部 {completed.length} 项<ChevronRight/></button>}
   </details>}</>:<button className="liveEmpty" onClick={()=>inspect()}>{v.room.archived?'暂无计划':'添加任务，跟踪分工和进展'}</button>}
 </section>
}
