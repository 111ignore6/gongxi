import {focusPost} from './Outline'
import {useState,useEffect,useRef,useLayoutEffect} from 'react'
import {api,last,type Index,type View,type Post} from './domain'

export function useDesk(){
  const [index,setIndex]=useState<Index>()
  const [id,select]=useState(Number(localStorage.room||0))
  const [data,setData]=useState<View>()
  const view=data?.room.id===id?data:undefined
  const [status,setStatus]=useState('正在连接…')
  const [toast,notify]=useState('')
  const [history,setHistory]=useState(false)
  const [origin,returnTo]=useState<number>()
  const [unseen,setUnseen]=useState(false)
  const [scrollUp,setScrollUp]=useState(false)
  const scroller=useRef<HTMLDivElement>(null)
  const intent=useRef<'end'|'keep'|number>('end')
  // Keep a bounded window. Anchor pagination to an article that survives trimming.
  const limit=160
  const anchor=useRef<{node:HTMLElement,y:number}|null>(null)
  const reading=useRef(false)
  const epoch=useRef(0)
  const length=useRef(0)
  function browse(value:boolean){reading.current=value;setHistory(value)}
  const active=useRef(id)
  const pager=useRef(false)
  const refresh=useRef(()=>{})
  const following=useRef(true)
  const [version,reload]=useState(0)
  const roomPath='rooms/'+id
  function go(key:number,target?:number){
    if(active.current===key&&!target){bottom();return}
    epoch.current++;anchor.current=null;length.current=0
    if(active.current!==key)returnTo(undefined)
    active.current=key
    localStorage.room=String(key)
    intent.current=target||'end'
    following.current=!target
    select(key);setUnseen(false);browse(false);setScrollUp(false)
    setData(undefined);reload(n=>n+1)
  }
  // Layout controls can reflow hundreds of lines above the current paragraph.
  // Keep the same point visible during the animation and yield on manual scroll.
  const release=useRef(()=>{})
  useEffect(()=>()=>release.current(),[id])
  function keepPlace(){
    release.current()
    const el=scroller.current
    if(!el)return
    const rect=el.getBoundingClientRect()
    const y=rect.top+rect.height*.5
    const hit=document.elementFromPoint(rect.left+rect.width*.55,y)
    const post=hit?.closest('article')??el.querySelector(el.parentElement?.querySelector('.outlineRail [aria-current]')?.getAttribute('href')||'article')
    const block=hit?.closest('.prose > *, .quote, .asset')??post
    const follow=following.current
    if(!follow&&(!block||!el.contains(block)))return
    const start=block?.getBoundingClientRect()
    const ratio=start?(y-start.top)/Math.max(1,start.height):0
    const controller=new AbortController()
    let frame=0
    const until=performance.now()+360
    function restore(){
      if(!el?.isConnected){stop();return}
      if(follow)el.scrollTop=el.scrollHeight
      else if(block?.isConnected){
        const next=block.getBoundingClientRect()
        el.scrollTop+=next.top+ratio*next.height-y
      }
      if(performance.now()<until)frame=requestAnimationFrame(restore)
      else stop()
    }
    function stop(){cancelAnimationFrame(frame);controller.abort();release.current=()=>{}}
    release.current=stop
    for(const type of ['wheel','pointerdown','keydown'])window.addEventListener(type,stop,{signal:controller.signal,passive:true,capture:true})
    frame=requestAnimationFrame(restore)
  }
  function bottom(){
    if(reading.current){go(id,-1);return}
    const el=scroller.current
    if(el)el.scrollTop=el.scrollHeight
    intent.current='end';following.current=true
    setUnseen(false);setScrollUp(false)
  }
  function locate(post:number){
    if(!view?.posts.some(p=>p.id===post)){go(id,post);return}
    const element=document.getElementById('post'+post)
    if(element)focusPost(element)
    if(!matchMedia('(prefers-reduced-motion: reduce)').matches)element?.animate([{backgroundColor:'var(--active)'},{backgroundColor:'transparent'}],{duration:1100,easing:'ease-out'})
  }
  function onScroll(){
    const el=scroller.current
    if(!el)return
    following.current=!reading.current&&el.scrollHeight-el.scrollTop-el.clientHeight<32
    setScrollUp(!following.current)
    if(following.current)setUnseen(false)
  }
  useLayoutEffect(()=>{
    const el=scroller.current
    if(!el||!view)return
    length.current=view.posts.length
    if(anchor.current){
      const {node,y}=anchor.current
      if(node.isConnected)el.scrollTop+=node.getBoundingClientRect().top-y
      anchor.current=null
    }
    else if(typeof intent.current==='number'&&intent.current>0){locate(intent.current);intent.current='keep'}
    else if(following.current||intent.current===-1){bottom()}
    onScroll()
  },[view])
  useEffect(()=>{
    if(!toast)return
    const timer=setTimeout(()=>notify(''),3200)
    return ()=>clearTimeout(timer)
  },[toast])
  useEffect(()=>{
    let cancelled=false,events:EventSource|undefined,retry:number|undefined
    let running=false,queued=false,cursor=0
    let rev=''
    const start=typeof intent.current==='number'&&intent.current>0?intent.current:0
    async function load(){
      if(cancelled)return
      if(running){queued=true;return}
      running=true
      try{
        const list=await api<Index>('rooms')
        if(cancelled)return
        setIndex(list)
        if(!list.rooms.some(r=>r.id===id)){
          const first=list.rooms.find(r=>!r.archived&&!r.sample)??list.rooms.find(r=>!r.archived)??list.rooms[0]
          if(first){go(first.id);return}
        }else{
          const from=cursor
          const v=await api<View&{rev:string,due:[number,number][]}>(roomPath+'?ui=1'+(cursor?'&after='+cursor+'&rev='+rev:''))
          v.pending=v.due?.map(([member,post])=>({member,post,preview:''}))??v.pending
          rev=v.rev
          if(cancelled)return
          if(!from&&start&&!v.posts.some(p=>p.id===start)){
            const older=await api<View>(roomPath+'?before='+(start+1))
            if(cancelled)return
            cursor=last(v.posts)
            v.posts=older.posts;v.more=older.more
            browse(true)
          }else cursor=last(v.posts)||cursor
          if(from&&v.more)queued=true
          if(from&&v.posts.length&&!following.current){
            setUnseen(true)
            if(length.current+v.posts.length>limit)browse(true)
          }
          const freeze=reading.current
          setData(prev=>{
            if(!prev||!from||prev.room.id!==id)return v
            const posts=freeze?prev.posts:prev.posts.concat(v.posts.filter(p=>p.id>last(prev.posts)))
            return {...v,notes:v.notes??prev.notes,posts:posts.length>limit?posts.slice(-limit):posts,more:prev.more||posts.length>limit}
          })
        }
        setStatus('')
      }catch(e){
        if(cancelled)return
        setStatus((e as Error).message)
        clearTimeout(retry);retry=window.setTimeout(load,4000)
      }finally{
        running=false
        if(queued&&!cancelled){queued=false;void load()}
      }
    }
    refresh.current=load
    async function startSync(){
      const ticket=location.hash.slice(1)
      if(ticket){
        window.history.replaceState(null,'',location.pathname)
        await api('unlock',{ticket}).catch(()=>{})
      }
      if(cancelled)return
      events=new EventSource('/api/events')
      events.onmessage=()=>void load()
      events.onerror=()=>{if(!cancelled){setStatus('正在重新连接…');clearTimeout(retry);retry=window.setTimeout(load,1500)}}
    }
    void startSync()
    return ()=>{cancelled=true;events?.close();clearTimeout(retry)}
  },[id,version])
  async function page(forward=false){
    if(pager.current||!view)return
    const token=epoch.current
    pager.current=true
    try{
      const next=await api<{posts:Post[],more:boolean}>(roomPath+(forward?'?postsOnly=1&after='+last(view.posts):'?before='+view.posts[0].id))
      if(active.current!==id||epoch.current!==token)return
      const node=document.getElementById('post'+(forward?last(view.posts):view.posts[0].id))
      if(node)anchor.current={node,y:node.getBoundingClientRect().top}
      intent.current='keep'
      const trimmed=view.posts.length+next.posts.length>limit
      if(forward)browse(next.more)
      else if(trimmed)browse(true)
      setData(old=>{
        if(!old)return old
        const list=forward?[...old.posts,...next.posts]:[...next.posts,...old.posts]
        return {...old,posts:forward?list.slice(-limit):list.slice(0,limit),more:forward?(old.more||trimmed):next.more}
      })
      if(forward&&!next.more)refresh.current()
    }catch(e){notify((e as Error).message)}finally{pager.current=false}
  }
  async function write(action:string,body:unknown){
    const result=await api(roomPath+'/'+action,body)
    if(active.current===id){if(action==='say')bottom();refresh.current()}
    return result
  }
  return {following,keepPlace,origin,returnTo,index,id,view,status,notify,toast,unseen,scrollUp,history,scroller,onScroll,page,go,locate,bottom,write,refresh}
}
export type Desk=ReturnType<typeof useDesk>
