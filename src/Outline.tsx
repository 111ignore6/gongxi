import {Scrollspy} from './components/ui/scrollspy'
import {useCallback,useLayoutEffect,useRef,useState} from 'react'
import {who,shortTime,type View} from './domain'
import './Outline.css'

export function focusPost(element:HTMLElement){
 const root=element.closest<HTMLElement>('.flow')
 if(!root)return
 const box=element.getBoundingClientRect()
 const offset=Math.max(20,(root.clientHeight-box.height)/2)
 root.scrollTop+=box.top-root.getBoundingClientRect().top-offset
 root.dispatchEvent(new CustomEvent('postjump',{detail:element.id}))
}

export function Outline({view,flow}:{view:View,flow:React.RefObject<HTMLDivElement|null>}){
 const rail=useRef<HTMLElement>(null)
 const [tip,show]=useState<{i:number,y:number}>()
 const posts=view.posts
 const sections=posts.map(p=>p.id).join(',')
 const follow=useCallback(()=>{
   const bar=rail.current
   const active=bar?.querySelector<HTMLElement>('[data-active]')
   if(!bar||!active)return
   const range=bar.scrollHeight-bar.clientHeight
   if(range>0)bar.scrollTop=range*active.offsetTop/Math.max(1,bar.scrollHeight-active.offsetHeight)
   show(undefined)
 },[])
 useLayoutEffect(()=>{
   const root=flow.current,bar=rail.current
   if(!root||!bar)return
   function wheel(e:WheelEvent){
     if(e.ctrlKey||!e.deltaY)return
     e.preventDefault()
     root!.scrollTop+=e.deltaY*(e.deltaMode===1?18:e.deltaMode===2?root!.clientHeight:1)
   }
   const resize=new ResizeObserver(follow)
   resize.observe(bar)
   bar.addEventListener('wheel',wheel,{passive:false})
   return ()=>{resize.disconnect();bar.removeEventListener('wheel',wheel)}
 },[flow,follow])
 function preview(el:HTMLElement,i:number){
   const rect=el.getBoundingClientRect(),body=rail.current!.closest('.threadBody')!.getBoundingClientRect()
   show({i,y:Math.max(55,Math.min(body.height-55,rect.top-body.top+rect.height/2))})
 }
 const p=tip&&posts[tip.i]
 return <>
   <Scrollspy targetRef={flow} centered sections={sections} history={false} smooth={false} onUpdate={follow}>
   <nav className="outlineRail" aria-label="发言导航" ref={rail} onMouseLeave={()=>show(undefined)} onScroll={()=>show(undefined)} onWheel={()=>show(undefined)}>
    {posts.map((post,i)=><a data-scrollspy-anchor={'post'+post.id} key={post.id} href={'#post'+post.id}
      aria-label={who(view,post.author)+' · '+post.text.slice(0,90)}
      onMouseEnter={e=>preview(e.currentTarget,i)} onFocus={e=>preview(e.currentTarget,i)}
      onBlur={()=>show(undefined)} onKeyDown={e=>{if(e.key==='Escape')show(undefined)}}
      onClick={e=>{
        e.preventDefault();show(undefined)
        const target=document.getElementById('post'+post.id)
        target?.focus({preventScroll:true})

      }}/>)}
   </nav>
   </Scrollspy>
   {p&&tip&&<div aria-hidden="true" className="outlineTip" style={{top:tip.y}}>
    <small>{tip.i+1} / {posts.length}　{who(view,p.author)} · {shortTime(p.time)}</small><div>{p.text.slice(0,180)}</div>
   </div>}
 </>
}
