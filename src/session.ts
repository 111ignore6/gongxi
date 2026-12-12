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
  const [unseen,setUnseen]=useState(false)
  const [scrollUp,setScrollUp]=useState(false)
  const scroller=useRef<HTMLDivElement>(null)
  const intent=useRef<'end'|'keep'|number>('end')
  const previous=useRef(0)
  const active=useRef(id)
  const pager=useRef(false)
  const refresh=useRef(()=>{})
  const following=useRef(true)
  const [version,reload]=useState(0)
  const roomPath='rooms/'+id
  function go(key:number,target?:number){
    if(active.current===key&&!target){bottom();return}
    active.current=key
    localStorage.room=String(key)
    intent.current=target||'end'
    following.current=!target
    select(key);setUnseen(false);setHistory(false);setScrollUp(false)
    setData(undefined);reload(n=>n+1)
  }
  function bottom(){
    if(history){go(id,-1);return}
    const el=scroller.current
    if(el)el.scrollTop=el.scrollHeight
    intent.current='end';following.current=true
    setUnseen(false);setScrollUp(false)
  }
  function locate(post:number){
    if(!view?.posts.some(p=>p.id===post)){go(id,post);return}
    const element=document.getElementById('post'+post)
    element?.scrollIntoView({block:'center'})
    if(!matchMedia('(prefers-reduced-motion: reduce)').matches)element?.animate([{background:'#ffdfb4'},{background:'transparent'}],{duration:1500})
  }
  function onScroll(){
    const el=scroller.current
    if(!el)return
    following.current=!history&&el.scrollHeight-el.scrollTop-el.clientHeight<32
    setScrollUp(!following.current)
    if(following.current)setUnseen(false)
  }
  useLayoutEffect(()=>{
    const el=scroller.current
    if(!el||!view)return
    if(previous.current){el.scrollTop+=el.scrollHeight-previous.current;previous.current=0}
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
    let running=false,queued=false,cursor=0,reading=false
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
          const v=await api<View>(roomPath+(cursor?'?after='+cursor:''))
          if(cancelled)return
          if(!from&&start&&!v.posts.some(p=>p.id===start)){
            const older=await api<View>(roomPath+'?before='+(start+1))
            if(cancelled)return
            cursor=last(v.posts)
            v.posts=older.posts;v.more=older.more
            reading=true;setHistory(true)
          }else cursor=last(v.posts)||cursor
          if(from&&v.more)queued=true
          if(from&&v.posts.length&&!following.current)setUnseen(true)
          setData(prev=>{
            if(!prev||!from||prev.room.id!==id)return v
            const posts=reading?prev.posts:prev.posts.concat(v.posts.filter(p=>p.id>last(prev.posts)))
            return {...v,posts,more:prev.more}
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
    pager.current=true
    try{
      const next=await api<{posts:Post[],more:boolean}>(roomPath+(forward?'?after='+last(view.posts):'?before='+view.posts[0].id))
      if(active.current!==id)return
      if(forward&&!next.more){go(id,-1);return}
      if(!forward)previous.current=scroller.current?.scrollHeight||0
      setData(old=>!old?old:{...old,posts:forward?[...old.posts,...next.posts]:[...next.posts,...old.posts],more:forward?old.more:next.more})
    }catch(e){notify((e as Error).message)}finally{pager.current=false}
  }
  async function write(action:string,body:unknown){
    const result=await api(roomPath+'/'+action,body)
    if(active.current===id){if(action==='say')bottom();refresh.current()}
    return result
  }
  return {index,id,view,status,notify,toast,unseen,scrollUp,history,scroller,onScroll,page,go,locate,bottom,write,refresh}
}
export type Desk=ReturnType<typeof useDesk>
