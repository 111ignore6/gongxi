import {useEffect,useRef,useState} from 'react'
import {Download,FileText,Paperclip,X} from 'lucide-react'
import type {Attachment} from './domain'
export type Item=File|Attachment
const size=(n:number)=>n>=1048576?(n/1048576).toFixed(1)+' MB':Math.ceil(n/1024)+' KB'
const url=(a:Attachment)=>'/api/files/'+a.id
function Thumb({file}:{file:Item}){
 const [src,set]=useState('')
 useEffect(()=>{
   if(file instanceof File&&/^image\/(jpeg|png|gif|webp)$/.test(file.type)){
     const object=URL.createObjectURL(file)
     set(object);return ()=>URL.revokeObjectURL(object)
   }
 },[file])
 const path=file instanceof File?src:file.mime.startsWith('image/')?url(file):''
 return path?<img src={path} alt=""/>:<FileText/>
}
export function Tray({files,remove}:{files:Item[],remove:(i:number)=>void}){
 return <div className="tray">{files.map((f,i)=><div className="chip" key={f.name+i+f.size}><Thumb file={f}/><span title={f.name}>{f.name}<small>{size(f.size)}</small></span><button type="button" aria-label={'移除 '+f.name} onClick={()=>remove(i)}><X/></button></div>)}</div>
}
function Asset({f,add}:{f:Attachment,add?:(a:Attachment)=>void}){
 const dialog=useRef<HTMLDialogElement>(null)
 const [zoom,toggle]=useState(false)
 const src=url(f)
 return <div className="asset">
  {f.mime.startsWith('image/')&&<><button className="image" onClick={()=>dialog.current?.showModal()} aria-label={'查看大图 '+f.name}><img loading="lazy" decoding="async" alt={f.name} src={src}/></button>
   <dialog ref={dialog} className="viewer" aria-label={f.name} onClose={()=>toggle(false)}>
   <div className="row"><span>{f.name}</span><a href={src+'?download'} download aria-label="下载原图"><Download/></a><button aria-label="关闭大图" onClick={()=>dialog.current?.close()}><X/></button></div>
   <div><button className={zoom?'zoom':''} aria-label="切换原始尺寸" onClick={()=>toggle(!zoom)}><img loading="lazy" src={src} alt={f.name}/></button></div></dialog></>}
  <div className="row"><FileText/><a href={src+'?download'} title={f.name} download>{f.name}</a><small>{size(f.size)}</small>
  {add&&<button aria-label={'引用 '+f.name} title="引用到输入框" onClick={()=>add(f)}><Paperclip/></button>}
  <a href={src+'?download'} download aria-label={'下载 '+f.name}><Download/></a></div>
 </div>
}
export function Assets({files,add}:{files:Attachment[],add?:(a:Attachment)=>void}){
 return files?.length?<div className="assets">{files.map(f=><Asset key={f.id} f={f} add={add}/>)}</div>:null
}
