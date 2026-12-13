import {useLayoutEffect,useRef,useState} from 'react'
import {who,shortTime,type View} from './domain'
import './Outline.css'

export function Outline({view,flow}:{view:View,flow:React.RefObject<HTMLDivElement|null>}){
 const rail=useRef<HTMLElement>(null)
 const [tip,show]=useState<{i:number,y:number}>()
 const posts=view.posts
 useLayoutEffect(()=>{
   const root=flow.current,bar=rail.current
   if(!root||!bar)return
   const links=Array.from(bar.querySelectorAll('a'))
   const articles=Array.from(root.querySelectorAll('article'))
   const native=CSS.supports('scroll-target-group: auto')&&CSS.supports('selector(a:target-current)')
   let frame=0
   let current=bar.querySelector<HTMLAnchorElement>('[aria-current=true]')
   function sync(){
     frame=0
     if(!root||!bar)return
     let active=native?bar.querySelector<HTMLAnchorElement>('a:target-current'):null
     if(!active){
       const top=root.getBoundingClientRect().top+Math.min(45,root.clientHeight*.25)
       let lo=0,hi=articles.length
       while(lo<hi){
         const mid=(lo+hi)>>1
         if(articles[mid].getBoundingClientRect().top<=top)lo=mid+1
         else hi=mid
       }
       active=links[root.scrollHeight-root.scrollTop-root.clientHeight<2?links.length-1:Math.max(0,lo-1)]
     }
     if(!active)return
     if(current!==active)current?.removeAttribute('aria-current')
     current=active
     active.setAttribute('aria-current','true')
     if(!bar.matches(':hover,:focus-within')){
       const y=active.offsetTop
       if(y<bar.scrollTop||y+active.offsetHeight>bar.scrollTop+bar.clientHeight)
         bar.scrollTop=y-bar.clientHeight/2
     }
   }
   const schedule=()=>{if(!frame)frame=requestAnimationFrame(()=>{frame=requestAnimationFrame(sync)})}
   const observer=native?null:new IntersectionObserver(schedule,{root})
   articles.forEach(a=>observer?.observe(a))
   const resize=new ResizeObserver(schedule)
   resize.observe(root)
   root.addEventListener('scroll',schedule)
   root.addEventListener('scrollend',schedule)
   schedule()
   return ()=>{cancelAnimationFrame(frame);resize.disconnect();observer?.disconnect();root.removeEventListener('scroll',schedule);root.removeEventListener('scrollend',schedule)}
 },[posts,flow])
 function preview(el:HTMLElement,i:number){
   const rect=el.getBoundingClientRect(),body=rail.current!.parentElement!.getBoundingClientRect()
   show({i,y:Math.max(55,Math.min(body.height-55,rect.top-body.top+rect.height/2))})
 }
 const p=tip&&posts[tip.i]
 return <>
   <nav className="outlineRail" aria-label="发言导航" ref={rail} onMouseLeave={()=>show(undefined)} onWheel={()=>show(undefined)}>
    {posts.map((post,i)=><a key={post.id} href={'#post'+post.id}
      aria-label={who(view,post.author)+' · '+post.text.slice(0,90)}
      onMouseEnter={e=>preview(e.currentTarget,i)} onFocus={e=>preview(e.currentTarget,i)}
      onBlur={()=>show(undefined)} onKeyDown={e=>{if(e.key==='Escape')show(undefined)}}
      onClick={e=>{
        e.preventDefault();show(undefined)
        const target=document.getElementById('post'+post.id)
        target?.focus({preventScroll:true})
        target?.scrollIntoView({block:'start'})
      }}/>)}
   </nav>
   {p&&tip&&<div aria-hidden="true" className="outlineTip" style={{top:tip.y}}>
    <small>{who(view,p.author)} · {shortTime(p.time)}</small><div>{p.text.slice(0,180)}</div>
   </div>}
 </>
}
