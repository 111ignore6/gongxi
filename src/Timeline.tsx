import {Tabs,Slider} from 'radix-ui'
import {Button} from './components/ui/button'
import {Avatar} from './Art'
import {CircleCheck,History,ListChecks,ChevronDown,ArrowUpRight,CalendarDays} from 'lucide-react'
import {useEffect,useRef,useState} from 'react'
import {Check,MessageSquare,Pause,Play,RefreshCw,UserRound} from 'lucide-react'
import {api,labelDate,shortTime,who,type Note} from './domain'
import type {Desk} from './session'
import './Timeline.css'

const tabs={highlights:'关键节点',mine:'我说的',work:'任务进展',blocked:'受阻记录',done:'完成记录'}
type Mode=keyof typeof tabs
type Cursor={time:number,k:number}
type Entry=Cursor&{title:string,kind:'mine'|'todo'|'doing'|'blocked'|'done',actor:number,task:number,
  post:number,assignee:number|null,previous:string|null,priorOwner:number|null,plan:string,report:string}
type Page={entries:Entry[],more:boolean}
const symbols={mine:MessageSquare,todo:UserRound,doing:Play,blocked:Pause,done:Check}
const filters={highlights:History,mine:MessageSquare,work:ListChecks,blocked:Pause,done:CircleCheck}
const labels={mine:'我的发言',todo:'创建任务',doing:'开始处理',blocked:'遇到阻碍',done:'标记完成'}
const date=(t:number)=>new Date(t).getFullYear()===new Date().getFullYear()?labelDate(t):new Date(t).toLocaleDateString('zh-CN')

// In highlights, order each day by the latest activity for each task on this page.
function days(entries:Entry[],fold:boolean){
 const groups:{day:string,rows:Entry[][]}[]=[]
 for(const item of entries){
   const day=date(item.time)
   if(groups.at(-1)?.day!==day)groups.push({day,rows:[]})
   const rows=groups.at(-1)!.rows
   const prev=fold&&item.task?rows.find(row=>row[0].task===item.task):undefined
   if(prev)prev.push(item)
   else rows.push([item])
 }
 return groups
}
function description(e:Entry){
 if(e.kind==='mine')return labels.mine
 if(e.previous==='done'&&e.kind!=='done')return '重新打开'
 if(e.previous&&e.priorOwner!==e.assignee&&e.kind==='todo')return '调整负责人'
 if(e.previous===e.kind)return '更新进展'
 return labels[e.kind]
}
function dayEnd(day:string){
 const [y,m,d]=day.split('-').map(Number)
 return new Date(y,m-1,d+1).getTime()
}
export function Timeline({d,close,inspect}:{d:Desk,close:()=>void,inspect:(task:Note)=>void}){
 const v=d.view!
 const [mode,choose]=useState<Mode>('highlights')
 const [day,until]=useState('')
 const [pages,go]=useState<Cursor[]>([])
 const [range,select]=useState<number[]>()
 const [data,set]=useState<Page>()
 const [error,warn]=useState('')
 const panel=useRef<HTMLDivElement>(null)
 useEffect(()=>{
   let live=true
   const cursor=pages.at(-1)
   set(undefined);warn('');select(undefined)
   panel.current?.scrollTo(0,0)
   api<Page>('rooms/'+d.id+'?timeline='+mode+(cursor?'&until='+cursor.time+'&key='+cursor.k:day?'&until='+dayEnd(day)+'&key='+Number.MIN_SAFE_INTEGER:''))
     .then(result=>{if(live)set(result)},e=>{if(live)warn(e.message)})
   return ()=>{live=false}
 },[mode,pages,d.id,day])
 const person=(id:number|null)=>id===1?'我':id?who(v,id):'待认领'
 function open(item:Entry){
   if(item.kind==='mine'){close();d.locate(item.post);return}
   const task=v.notes.find(n=>n.id===item.task)
   if(task)inspect(task)
   else warn('任务已移除，请刷新时间线。')
 }
 function switchMode(next:string){choose(next as Mode);go([])}
 function reset(){until('');go([])}
 const sequence=data?.entries.slice().reverse()??[]
 const [lo,hi]=range??[0,sequence.length-1]
 const shown=sequence.slice(lo,hi+1).reverse()
 const crossesDay=sequence.length>1&&date(sequence[0].time)!==date(sequence[sequence.length-1].time)
 const stamp=(i:number)=>{
   if(!sequence[i])return ''
   const t=sequence[i].time
   return crossesDay?new Date(t).toLocaleDateString('zh-CN',{month:'numeric',day:'numeric'})+' '+shortTime(t):shortTime(t)
 }
 const span=stamp(lo)===stamp(hi)?'第 '+(lo+1)+(hi>lo?'–'+(hi+1):'')+' 条':stamp(lo)+' – '+stamp(hi)
 function event(row:Entry[]){
   const [e,...past]=row
   const Icon=symbols[e.kind]
   const actor=e.kind==='mine'?1:e.actor
   const hasOwner=e.kind!=='mine'&&e.actor!==e.assignee
   const title=e.kind==='mine'?'回到发言':'查看任务详情'
   return <li key={e.k} className={'event '+e.kind}>
     <span className="stem"/>
     <span className="timeIcon" aria-hidden="true"><Icon/></span>
     <button className={'timeEntry '+e.kind} type="button" onClick={()=>open(e)} title={title}>
       <span className="eventLine">
         <b>{e.title}</b><ArrowUpRight className="eventGo"/>
         <time dateTime={new Date(e.time).toISOString()}>{shortTime(e.time)}</time>
       </span>
       {e.report&&<span className="eventReport">{e.report}</span>}
       <span className="eventMeta">
         <Avatar name={who(v,actor)} user={actor===1}/>
         <strong>{person(actor)}</strong>
         <span className="eventAction">{e.kind==='mine'?'发言':description(e)}</span>
         {hasOwner&&<span>{e.assignee?'交给 '+person(e.assignee):'待认领'}</span>}
         {e.plan&&<em>{e.plan}</em>}
       </span>
     </button>
     {!!past.length&&<details className="eventPast">
       <summary><ChevronDown/>此前 {past.length} 次变化</summary>
       {past.map(x=><p key={x.k}><time>{shortTime(x.time)}</time> {person(x.actor)} · {description(x)}{x.assignee&&x.actor!==x.assignee?' · '+person(x.assignee):''}{x.report&&<span>{x.report}</span>}</p>)}
     </details>}
   </li>
 }
 return <Tabs.Root className="timeline" value={mode} onValueChange={switchMode} orientation="horizontal">
   <div className="timeFilters">
     <Tabs.List aria-label="筛选时间线">
       {(Object.keys(tabs) as Mode[]).map(k=>{
          const Icon=filters[k]
          return <Tabs.Trigger key={k} value={k}><Icon/>{tabs[k]}</Tabs.Trigger>
       })}
     </Tabs.List>
     <label className="timePick" title="查看所选日期及之前的记录">
       <span><CalendarDays/>{day?day.replaceAll('-',' / '):'按日期回看'}<ChevronDown/></span>
       <input aria-label="回看到指定日期" type="date" value={day}
         onClick={e=>e.currentTarget.showPicker?.()} onChange={e=>{until(e.target.value);go([])}}/>
     </label>
     <Button variant="ghost" type="button" onClick={reset} title="刷新并回到最新"><RefreshCw/>回到最新</Button>
   </div>
   {sequence.length>2&&<div className="overview">
     <div className="plotLabels"><span>我</span><span>任务</span><span>结果</span></div>
     <div className="plot">
       <div className="marks" aria-hidden="true">{sequence.map((e,i)=>
          <span key={e.k} className={e.kind} data-dim={i<lo||i>hi}><i/></span>
       )}</div>
       <Slider.Root className="brush" minStepsBetweenThumbs={1} min={0} max={sequence.length-1} value={[lo,hi]}
         onValueChange={v=>{select(v);panel.current?.scrollTo(0,0)}}>
         <Slider.Track><Slider.Range/></Slider.Track>
         <Slider.Thumb aria-label="起始记录" aria-valuetext={'第 '+(lo+1)+' 条 '+stamp(lo)}/>
         <Slider.Thumb aria-label="结束记录" aria-valuetext={'第 '+(hi+1)+' 条 '+stamp(hi)}/>
       </Slider.Root>
     </div>
     <div className="plotCaption"><span>{span}</span>
       {lo>0||hi<sequence.length-1?<button onClick={()=>select(undefined)}>重置范围 · {shown.length} / {sequence.length}</button>:
       <span>本页 {sequence.length} 条 · 拖动两端筛选</span>}</div>
   </div>}
   <Tabs.Content value={mode} ref={panel} className="timeFeed">
     {error?<p role="alert">{error}</p>:!data?<p>正在读取时间线…</p>:!data.entries.length?
      <div className="timeEmpty"><History/><p>{day?'所选日期及之前没有相关记录。':'暂无'+tabs[mode]+'。'}</p>{day&&<Button onClick={reset}>回到最新</Button>}</div>:
      days(shown,mode==='highlights').map(({day,rows})=>
        <section key={day}>
          <h3>{day}</h3>
          <ol aria-label={day}>{rows.map(event)}</ol>
        </section>)}
     {(pages.length>0||data?.more)&&<div className="pager">
       <Button variant="ghost" disabled={!pages.length} onClick={()=>go(pages.slice(0,-1))}>较新记录</Button>
       第 {pages.length+1} 页
       <Button variant="ghost" disabled={!data?.more} onClick={()=>{
         const last=data?.entries.at(-1)
         if(last)go([...pages,{time:last.time,k:last.k}])
       }}>更早记录</Button>
     </div>}
   </Tabs.Content>
 </Tabs.Root>
}