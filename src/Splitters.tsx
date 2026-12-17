import {useLayoutEffect,useRef} from 'react'
import './Splitters.css'

type Side='left'|'right'
const key=(side:Side)=>'coseat.split.'+side
const clamp=(n:number,min:number,max:number)=>Math.max(min,Math.min(max,n))

export function Splitters({left,right,ready}:{left:boolean,right:boolean,ready:boolean}){
 const last=useRef({left,right,ready})
 const host=useRef<HTMLDivElement>(null)
 useLayoutEffect(()=>{
   const group=host.current!,shell=group.parentElement!
   const toggled=ready&&last.current.ready&&(last.current.left!==left||last.current.right!==right)
   last.current={left,right,ready}
   if(toggled)shell.classList.add('switching')
   const settle=()=>shell.classList.remove('switching')
   const timer=setTimeout(settle,320)
   const handles={left:group.children[0] as HTMLElement,right:group.children[1] as HTMLElement}
   const saved={left:Number(localStorage.getItem(key('left'))),right:Number(localStorage.getItem(key('right')))}
   const sizes={left:0,right:0}
   const min={left:204,right:270},max={left:0,right:0}
   let width=0
   let drag:{side:Side,x:number,initial:number,id:number}|null=null
   function paint(){
     for(const side of ['left','right'] as const){
       const other=side==='left'?'right':'left'
       max[side]=Math.max(min[side],Math.min(side==='left'?420:560,width-sizes[other]-500))
       shell.style.setProperty('--pane-'+side,sizes[side]+'px')
       const handle=handles[side]
       handle.hidden=!sizes[side]
       handle.setAttribute('aria-valuemin',String(min[side]))
       handle.setAttribute('aria-valuemax',String(max[side]))
       handle.setAttribute('aria-valuenow',String(sizes[side]))
       handle.setAttribute('aria-valuetext',sizes[side]+' 像素')
     }
   }
   function layout(){
     width=shell.clientWidth
     const hasRight=right&&width>=1100
     sizes.left=left&&width>780?clamp(Math.round(saved.left*width)||(width<1100?220:242),min.left,Math.min(420,width-500-(hasRight?min.right:0))):0
     sizes.right=hasRight?clamp(Math.round(saved.right*width)||clamp(Math.round(width*.24),300,358),min.right,Math.min(560,width-500-sizes.left)):0
     paint()
   }
   function shift(side:Side,value:number){
     sizes[side]=clamp(value,min[side],max[side])
     paint()
   }
   function save(side:Side){
     saved[side]=sizes[side]/width
     localStorage.setItem(key(side),String(saved[side]))
   }
   const controller=new AbortController()
   const opts={signal:controller.signal}
   for(const side of ['left','right'] as const){
     const el=handles[side],sign=side==='left'?1:-1
     const reset=()=>{localStorage.removeItem(key(side));saved[side]=0;layout()}
     el.addEventListener('pointerdown',e=>{
       if(e.button!==0||!e.isPrimary||drag)return
       settle()
       el.setPointerCapture(e.pointerId)
       drag={side,x:e.clientX,initial:sizes[side],id:e.pointerId}
       el.classList.add('moving')
     },opts)
     el.addEventListener('pointermove',e=>{
       if(drag?.side===side&&drag.id===e.pointerId)shift(side,drag.initial+sign*Math.round(e.clientX-drag.x))
     },opts)
     el.addEventListener('pointerup',e=>{
       if(drag?.side===side&&drag.id===e.pointerId&&sizes[side]!==drag.initial)save(side)
     },opts)
     el.addEventListener('lostpointercapture',e=>{
       if(drag?.id===e.pointerId){drag=null;el.classList.remove('moving');layout()}
     },opts)
     el.addEventListener('dblclick',reset,opts)
     el.addEventListener('keydown',e=>{
       settle()
       if(e.key==='Enter'){e.preventDefault();reset();return}
       const step=sign*(e.shiftKey?40:10)
       const next:Record<string,number>={ArrowLeft:sizes[side]-step,ArrowRight:sizes[side]+step,Home:min[side],End:max[side]}
       if(!Object.hasOwn(next,e.key))return
       e.preventDefault();shift(side,next[e.key]);save(side)
     },opts)
   }
   layout()
   const observer=new ResizeObserver(()=>{if(shell.clientWidth!==width)layout()})
   observer.observe(shell)
   return ()=>{clearTimeout(timer);settle();controller.abort();observer.disconnect();for(const el of Object.values(handles))el.classList.remove('moving')}
 },[left,right,ready])
 return <div ref={host} className="splitters">
   {(['左','右'] as const).map(side=><div key={side} role="separator" aria-orientation="vertical" tabIndex={0} aria-label={side+'侧栏宽度'} title="左右拖动调整宽度，双击恢复默认。也可以按方向键调整，回车重置。"/>)}
 </div>
}
