import {Plan,LivePlan,type Focus} from './Plan'
import {ListChecks} from 'lucide-react'
import {Palette} from 'lucide-react'
import {useState,useEffect} from 'react'
import {createRoot} from 'react-dom/client'
import {Archive,BookMarked,Check,ChevronDown,ChevronRight,CircleCheckBig,CircleHelp,Ellipsis,FileText,Menu,MessageCircle,PanelLeft,PanelRight,Plus,Search,Settings2,SquarePen,Star,UserPlus,UsersRound,X} from 'lucide-react'
import {Avatar} from './Art'
import {Button} from './components/ui/button'
import {Badge} from './components/ui/badge'
import {Thread,Icon,type Show} from './Thread'
import {type Note,type Post,type Room,members} from './domain'
import {useDesk,type Desk} from './session'
import {Modal} from './Modal'
import './style.css'
import './composer.css'
type PanelProps={d:Desk,show:Show,close:()=>void}
function Nav({d,show,close,collapse}:{collapse:()=>void}&PanelProps){
  const {owner,rooms}=d.index!
  const [demo,switchDemo]=useState(!!rooms.find(r=>r.id===d.id)?.sample)
  const [topicPage,flip]=useState([0,0])
  const real=rooms.some(r=>!r.sample)
  const hasDemo=rooms.some(r=>r.sample)
  useEffect(()=>{const room=rooms.find(r=>r.id===d.id);if(room)switchDemo(!!room.sample)},[d.id])
  const visible=rooms.filter(r=>!r.archived&&!!r.sample===demo)
  function pick(r:Room){d.go(r.id);close()}
  return <nav aria-label="讨论导航">
    <div className="brand row"><img src="/mark.svg" width="34" height="34" alt=""/>共席<span>COSEAT</span>
      <Icon label="收起导航" onClick={collapse}><PanelLeft/></Icon>
    </div>
    <Button className="create" onClick={()=>show('新建讨论')}><Plus/>新建讨论</Button>
    <button className="navItem" onClick={()=>show('搜索讨论')}><Search/>搜索讨论<kbd>Ctrl K</kbd></button>
    <button className="navItem" onClick={()=>show('已归档')}><Archive/>已归档</button>
    <div className="topics">
      {demo&&<div className="demoLine">示例空间{real&&<button onClick={()=>pick(rooms.find(r=>!r.sample)!)}>我的讨论 <ChevronRight/></button>}</div>}
      {[1,0].map(s=>{
        const group=visible.filter(r=>r.star===s)
        const page=Math.min(topicPage[s],Math.max(0,Math.ceil(group.length/30)-1))
        const turn=(by:number)=>flip(topicPage.map((n,i)=>i===s?page+by:n))
        return group.length>0&&<section key={s}>
          <h2>{s?'星标讨论':'最近讨论'}</h2>
          {group.slice(page*30,page*30+30).map(r=><button key={r.id} aria-current={r.id===d.id?'page':undefined} title={r.title} className="navItem topic" onClick={()=>pick(r)}>
            {s?<Star/>:<MessageCircle/>}<span>{r.title}</span></button>)}
          {group.length>30&&<div className="pager"><button disabled={!page} onClick={()=>turn(-1)}>上一页</button>{page+1}/{Math.ceil(group.length/30)}<button disabled={(page+1)*30>=group.length} onClick={()=>turn(1)}>下一页</button></div>}
        </section>
      })}
      {!visible.length&&<p className="sub">还没有进行中的讨论</p>}
    </div>
    {!demo&&hasDemo&&<button className="navItem" onClick={()=>pick(rooms.find(r=>r.sample)!) }><BookMarked/>示例空间</button>}
    <button className="navItem" onClick={()=>show("外观配色")}><Palette/>外观配色</button>
    <button className="navItem help" onClick={()=>show('使用帮助')}><CircleHelp/>使用帮助</button>
    <button className="profile row" onClick={()=>show('个人设置')}><Avatar name={owner.name} user/><div><b>{owner.name}</b><small>本地工作区</small></div><Settings2/></button>
  </nav>
}
function Details({d,show,close,inspect}:PanelProps&{inspect:(task?:Note,focus?:Focus)=>void}){
  const v=d.view!
  return <aside aria-label="讨论详情">
    <LivePlan key={d.id} d={d} inspect={inspect}/><hr/>

    <div className="row sectionTitle"><FileText/>讨论简介<Icon label="编辑讨论" onClick={()=>show('编辑讨论')}><SquarePen/></Icon></div>
    <p>{v.room.brief||'还没有简介'}</p>
    <hr/>
    <div className="row sectionTitle"><UsersRound/>参与成员 <span>{members(v).length}</span>
      {!v.room.archived&&<Icon label="管理成员" onClick={()=>show('邀请成员')}><Plus/></Icon>}</div>
    {members(v).map(m=><div className="row member" key={m.id}><Avatar name={m.name} user={m.id===1}/><b>{m.name}</b><small>{m.id===1?'组织者':m.state==='sample'?'示例 AI':'AI'}</small></div>)}
    <hr/>
    <div className="row sectionTitle"><BookMarked/>讨论结论 <span>{v.notes.filter(n=>n.kind==='decision').length}</span></div>
    {!v.notes.some(n=>n.kind==="decision")&&<p className="sub">可从发言记录结论，分工和进度见顶部「计划」。</p>}

    {v.notes.filter(n=>n.kind==='decision').map(n=><div key={n.id} className="note decision">
      <div className="row"><CircleCheckBig/>结论
        {!v.room.archived&&<Icon label="移除笔记" onClick={()=>show('移除笔记',{id:n.id,text:n.text} as Post)}><X/></Icon>}
      </div>
      <button className="source" title="查看来源发言" onClick={()=>{close();d.locate(n.source)}}>{n.text}</button>
    </div>)}
  </aside>
}
document.documentElement.dataset.theme=localStorage.coseatTheme||'pine'
function App(){
  const d=useDesk()
  const [collapsed,collapse]=useState(false)
  const [hidden,hide]=useState(()=>localStorage.detailsHidden==='yes')
  const [modal,open]=useState<{name:string,p?:Post,task?:Note,focus?:Focus}>()
  const show:Show=(name,p)=>open({name,p})
  const close=()=>open(undefined)
  const v=d.view
  const tasks=v?.notes.filter(n=>n.kind==='task')||[]
  useEffect(()=>{
    function key(e:KeyboardEvent){
      if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'&&d.index&&!modal){e.preventDefault();show('搜索讨论')}
    }
    document.addEventListener('keydown',key)
    return ()=>document.removeEventListener('keydown',key)
  },[modal,d.index])
  useEffect(()=>{document.title=(v?.room.title?v.room.title+' · ':'')+'共席'},[v?.room.title])
  if(!d.index)return <div className="empty boot"><img src="/mark.svg" width="52" alt="共席"/><p>{d.status}</p></div>
  const props={d,show,close,inspect:(task?:Note,focus?:Focus)=>open({name:'协作计划',task,focus})}
  function toggleDetails(){
    if(matchMedia('(max-width: 1099px)').matches)return show('讨论详情')
    localStorage.detailsHidden=hidden?'no':'yes'
    hide(!hidden)
  }
  const toggle=()=>matchMedia('(max-width: 780px)').matches?show('讨论导航'):collapse(!collapsed)
  return <div className={'shell'+(collapsed?' narrow':'')+(hidden?' wide':'')}>
    <a href="#thread" className="skip">跳至讨论</a>
    {!collapsed&&<Nav {...props} collapse={toggle}/>}
    <header>
      <button className="icon hamburger" aria-label="打开导航" onClick={toggle}><Menu/></button>
      {v&&<>
        <button className="title" title={v.room.title} onClick={()=>show('编辑讨论')}><h1>{v.room.title}</h1><ChevronDown/></button>
        <Icon label={v.room.star?'取消星标':'添加星标'} selected={!!v.room.star} onClick={()=>d.write('edit',{star:!v.room.star}).catch(e=>d.notify(e.message))}><Star fill={v.room.star?'currentColor':'none'}/></Icon>
        <Badge className={'state '+(v.room.archived?'archived':'')}>{v.room.archived?'已归档':'讨论中'}</Badge>
        <span className="spacer"/>
        <button className="planButton" onClick={()=>show('协作计划')} aria-label="协作计划"><ListChecks/>计划{!!tasks.length&&<span>{tasks.filter(t=>t.done).length}/{tasks.length}</span>}</button><button className="due" onClick={()=>show("待回应")}>待回应 {v.pending.length}</button>
        {!v.room.archived&&<Button className="invite" variant="outline" onClick={()=>show('邀请成员')} aria-label="邀请成员"><UserPlus/><span>邀请成员</span></Button>}
        <Icon label="更多操作" onClick={()=>show('更多操作')}><Ellipsis/></Icon>
        <i/><Icon label="讨论详情" onClick={toggleDetails}><PanelRight/></Icon>
      </>}
    </header>
    {v?<><Thread key={d.id} d={d} show={show}/>{!hidden&&<Details {...props}/>}</>:<div className="empty"><img src="/mark.svg" alt="" width="48"/><h2>{d.index.rooms.length?'正在打开讨论…':'今天想讨论什么？'}</h2><Button onClick={()=>show('新建讨论')}>新建讨论</Button></div>}
    {(d.status||d.toast)&&!modal&&<div className="toast" role="status">{d.toast||d.status}</div>}
    {modal&&<Modal key={modal.name} {...props} name={modal.name} p={modal.p}>
      {modal.name==='协作计划'&&v?<Plan d={d} close={close} source={modal.p} initial={modal.task} focus={modal.focus}/>:modal.name==='讨论导航'?<Nav {...props} collapse={close}/>:modal.name==='讨论详情'&&v?<Details {...props}/>:null}
    </Modal>}
  </div>
}
createRoot(document.getElementById('root')!).render(<App/>)
