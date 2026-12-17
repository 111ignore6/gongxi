import {DropdownMenu} from 'radix-ui'
import {Markdown} from './RichText'
import {Outline} from './Outline'
import {Assets,Tray,type Item} from './Files'
import {LoaderCircle,Paperclip,Expand,Shrink,Eye,PenLine} from 'lucide-react'
import {useEffect,useLayoutEffect,useRef,useState,useMemo} from 'react'
import {ArrowDown,ArrowUp,AtSign,ChartNoAxesColumn,Check,CheckCheck,Copy,CornerUpLeft,FilePlus2,MessageSquarePlus,Reply,TextQuote,X} from 'lucide-react'
import {Avatar} from './Art'
import {Button} from './components/ui/button'
import {type View,type Post,who,labelDate,shortTime,members} from './domain'
import {type Desk} from './session'
export type Show=(name:string,post?:Post)=>void
export function Icon({label,children,onClick,selected=false}:{label:string,children:React.ReactNode,onClick:()=>void,selected?:boolean}){
  return <button type="button" title={label} aria-label={label} className={'icon '+(selected?'selected':'')} onClick={onClick}>{children}</button>
}
function Poll({v,p,d}:{v:View,p:Post,d:Desk}){
  const votes=v.votes.filter(x=>x.post===p.id)
  const mine=votes.find(x=>x.member===1)
  return <div className="poll">
    <div className="row"><ChartNoAxesColumn size={17}/><b>单选投票</b><small>{votes.length} 人已投票</small></div>
    <Markdown text={p.text}/>
    {(JSON.parse(p.options!) as string[]).map((o,i)=>{
      const count=votes.filter(x=>x.choice===i).length
      const pct=votes.length?Math.round(count/votes.length*100):0
      return <button key={i} disabled={!!v.room.archived} aria-pressed={mine?.choice===i} onClick={()=>d.write('vote',{post:p.id,choice:i}).catch(e=>d.notify(e.message))}>
        <span className="fill" style={{width:pct+'%'}}/><span className="radio">{mine?.choice===i&&<Check size={12}/>}</span><span>{o}</span><span>{count} 票</span><b>{pct}%</b>
      </button>
    })}
  </div>
}
function Composer({d,v,show,reply,setReply,input,files,change}:{files:Item[],change:(a:Item[])=>void,d:Desk,v:View,show:Show,reply?:Post,setReply:(p?:Post)=>void,input:React.RefObject<HTMLTextAreaElement|null>}){
  const key='draft-'+d.id
  const [draft,setDraft]=useState(()=>sessionStorage.getItem(key)||'')
  const [mention,setMention]=useState(false)
  const [expanded,expand]=useState(false)
  const [preview,previewing]=useState(false)
  useEffect(()=>{
    if(reply){previewing(false);requestAnimationFrame(()=>input.current?.focus())}
  },[reply,input])
  const [busy,setBusy]=useState(false)
  const picker=useRef<HTMLInputElement>(null)
  const composing=useRef(false)
  const [drag,setDrag]=useState(false)
  const [ctrl,setCtrl]=useState(localStorage.sendKey==='ctrl')
  const nonce=useRef(crypto.randomUUID())
  const update=(s:string)=>{setDraft(s);nonce.current=crypto.randomUUID();try{sessionStorage.setItem(key,s)}catch{sessionStorage.removeItem(key);d.notify('草稿超出浏览器存储容量，刷新前请先保存原文')}}
  useLayoutEffect(()=>{
    const el=input.current
    if(!el||CSS.supports('field-sizing','content'))return
    const fit=()=>{el.style.height='auto';el.style.height=el.scrollHeight+'px'}
    fit();window.addEventListener('resize',fit)
    return ()=>window.removeEventListener('resize',fit)
  },[draft,preview,expanded])
  useEffect(()=>{nonce.current=crypto.randomUUID()},[files,reply])
  function pick(list:FileList){
    if(busy)return
    change([...files,...Array.from(list)])
    input.current?.focus()
  }
  async function send(e:React.FormEvent){
    e.preventDefault()
    if(busy||composing.current||(!draft.trim()&&!files.length))return
    setBusy(true)
    try{
      const payload={text:draft,reply:reply?.id,nonce:nonce.current,refs:files.flatMap(f=>f instanceof File?[]:[f.id])}
      const body=new FormData()
      if(files.some(f=>f instanceof File))body.set('message',new Blob([JSON.stringify(payload)],{type:'application/json'}))
      for(const f of files)if(f instanceof File)body.append('file',f)
      await d.write('say',body.has('file')?body:payload)
      change([])
      update('');expand(false);previewing(false);setReply();setMention(false)
    }catch(e){d.notify((e as Error).message)}finally{setBusy(false);input.current?.focus()}
  }
  if(v.room.archived)return <div className="restore">讨论已归档 <Button variant="outline" onClick={()=>d.write('edit',{archived:0}).catch(e=>d.notify(e.message))}>恢复讨论</Button></div>
  return <form method="post" aria-label="发表观点" data-expanded={expanded} onSubmit={send} className={'editor'+(drag?' dragging':'')}
    onDragOver={e=>{if(e.dataTransfer.types.includes('Files')){e.preventDefault();setDrag(true)}}}
    onDragLeave={e=>{if(!(e.relatedTarget instanceof Node)||!e.currentTarget.contains(e.relatedTarget))setDrag(false)}}
    onDrop={e=>{setDrag(false);if(e.dataTransfer.files.length){e.preventDefault();pick(e.dataTransfer.files)}}}>
    <input hidden type="file" multiple ref={picker} onChange={e=>{if(e.target.files)pick(e.target.files);e.target.value=''}}/>
    {!!files.length&&<Tray files={files} remove={i=>{if(!busy)change(files.filter((_,j)=>j!==i))}}/>}
    {reply&&<div className="reply row"><Reply/><span>回复 {who(v,reply.author)}　{reply.text}</span><Icon label="取消回复" onClick={()=>setReply()}><X/></Icon></div>}
    {preview&&<div className="draftPreview"><Markdown text={draft||'尚未输入内容'}/></div>}
    <textarea hidden={preview} aria-label="发言内容"  name="text" rows={1} ref={input} value={draft} readOnly={busy}
      onPaste={e=>{if(e.clipboardData.files.length){e.preventDefault();pick(e.clipboardData.files)}}}
      onCompositionStart={()=>composing.current=true} onCompositionEnd={()=>composing.current=false}
      onChange={e=>update(e.target.value)} placeholder={reply?'回复 '+who(v,reply.author)+'…':'写下你的想法，或拖入文件…'}
      onKeyDown={e=>{
        if(composing.current||e.nativeEvent.isComposing||e.keyCode===229)return
        if(e.key==='Escape'&&(mention||expanded||reply)){
          e.preventDefault()
          if(mention)setMention(false)
          else if(expanded)expand(false)
          else setReply()
        }
        if(e.key==='Enter'&&!e.shiftKey&&!e.altKey&&((e.ctrlKey||e.metaKey)||(!ctrl&&!matchMedia('(pointer: coarse)').matches))){
          e.preventDefault();if(e.repeat)return;e.currentTarget.form?.requestSubmit()
        }
      }}/>
    <div className="row tools">
      <Icon label="添加文件或图片" onClick={()=>picker.current?.click()}><Paperclip/></Icon>
      <DropdownMenu.Root modal={false} open={mention} onOpenChange={setMention}>
        <DropdownMenu.Trigger className="icon" aria-label="提及成员" title="提及成员"><AtSign/></DropdownMenu.Trigger>
        <DropdownMenu.Portal>
          <DropdownMenu.Content className="mentionMenu" align="start" side="top" sideOffset={9} collisionPadding={12}
            onCloseAutoFocus={e=>{e.preventDefault();input.current?.focus()}}>
            <DropdownMenu.Label>提及成员</DropdownMenu.Label>
            {members(v).map(m=><DropdownMenu.Item key={m.id} textValue={m.name} onSelect={()=>{
              const at=input.current?.selectionStart??draft.length
              update(draft.slice(0,at)+'@'+m.name+' '+draft.slice(input.current?.selectionEnd??at))
              previewing(false)
              requestAnimationFrame(()=>input.current?.setSelectionRange(at+m.name.length+2,at+m.name.length+2))
            }}><Avatar name={m.name} user={m.id===1}/>{m.name}</DropdownMenu.Item>)}
          </DropdownMenu.Content>
        </DropdownMenu.Portal>
      </DropdownMenu.Root>
      <button type="button" aria-label="发起投票" onClick={()=>show('投票')} className="inlineBtn"><ChartNoAxesColumn/>发起投票</button>
      <button type="button" className="previewToggle" aria-pressed={preview} onClick={()=>{previewing(!preview);if(preview)requestAnimationFrame(()=>input.current?.focus())}}>{preview?<PenLine/>:<Eye/>}{preview?'编辑':'预览'}</button>
      <button type="button" className="keyMode"  title="切换发送快捷键" onClick={()=>{localStorage.sendKey=ctrl?'enter':'ctrl';setCtrl(!ctrl);input.current?.focus()}}>{ctrl?'Ctrl + Enter 发送':'Enter 发送 · Shift + Enter 换行'}</button>
      <Icon label={expanded?'收起编辑器':'展开编辑器'} selected={expanded} onClick={()=>{expand(!expanded);if(!preview)input.current?.focus()}}>{expanded?<Shrink/>:<Expand/>}</Icon>
      <Button type="submit" className="send"  aria-busy={busy} title="发送" aria-label="发送" disabled={busy||(!draft.trim()&&!files.length)}>{busy?<LoaderCircle/>:<ArrowUp/>}</Button>
    </div>
  </form>
}
const buffers=new Map<number,Item[]>()
export function Thread({d,show}:{d:Desk,show:Show}){
  const v=d.view!
  const {origin,returnTo}=d
  const [raw,toggleRaw]=useState<number>()
  const [reply,setReply]=useState<Post>()
  const input=useRef<HTMLTextAreaElement>(null)
  const [files,setFiles]=useState<Item[]>(()=>buffers.get(d.id)||[])
  function change(next:Item[]){
    if(next.length>6)return d.notify('每条发言最多 6 个文件')
    if(next.some(f=>!f.size))return d.notify('不能添加空文件')
    if(next.reduce((n,f)=>n+(f instanceof File?f.size:0),0)>16*1024*1024)return d.notify('单次上传合计不能超过 16 MB')
    if(next.length)buffers.set(d.id,next);else buffers.delete(d.id)
    setFiles(next)
  }
  useEffect(()=>{
    const el=d.scroller.current
    if(!el)return
    const resize=new ResizeObserver(()=>{
      if(d.following.current)el.scrollTop=el.scrollHeight
    })
    resize.observe(el)
    const content=el.querySelector('.inner')
    if(content)resize.observe(content)
    return ()=>resize.disconnect()
  },[])
  // Animate a single live arrival only. History paging and bursts keep their scroll anchor.
  const tail=v.posts.at(-1)?.id
  const previousTail=useRef(tail)
  useLayoutEffect(()=>{
    const previous=previousTail.current
    previousTail.current=tail
    if(!tail||tail===previous||d.history||d.scrollUp||v.posts.at(-2)?.id!==previous)return
    if(matchMedia('(prefers-reduced-motion: reduce)').matches)return
    const post=document.getElementById('post'+tail)
    if(post&&post.offsetHeight<(d.scroller.current?.clientHeight??0))
      post.animate([{opacity:.35,transform:'translateY(5px)'},{opacity:1,transform:'none'}],
        {duration:180,easing:'ease-out'})
  },[tail,d.history,d.scrollUp,v.posts,d.scroller])
  const due=useMemo(()=>{
    const result=new Map<number,number[]>()
    for(const x of v.pending){
      if(!result.has(x.post))result.set(x.post,[])
      result.get(x.post)!.push(x.member)
    }
    return result
  },[v.pending])
  return <main id="thread">
    <div className="threadBody">
    <div role="region" ref={d.scroller} onScroll={d.onScroll} className="flow" tabIndex={0} aria-label="讨论发言">
      <div className="inner">
      {v.more&&<button className="page" onClick={()=>d.page()}>查看更早的发言</button>}
      {v.posts.length===0&&<div className="empty"><MessageSquarePlus/><h2>聊聊「{v.room.title}」</h2><p>写下第一个问题，或邀请 AI 一起讨论。</p><Button onClick={()=>show('邀请成员')} variant="outline">邀请成员</Button></div>}
      {v.posts.map((p,i)=>{
        const name=who(v,p.author)
        const adjacent=p.reply&&p.reply===v.posts[i-1]?.id
        return <div key={p.id}>
          {(!i||labelDate(p.time)!==labelDate(v.posts[i-1].time))&&<div className="day">{labelDate(p.time)}</div>}
          <article className={p.author===1?'minePost':'peerPost'} tabIndex={-1} id={'post'+p.id}>
            {p.author!==1&&<Avatar name={name} user={false}/>}
            <div className="copy">
              <div className="row byline"><b>{p.author===1?'我':name}</b><time>{shortTime(p.time)}</time>
                <div className="row actions" role="group" aria-label="发言操作">
                  {!p.options&&<Icon label={raw===p.id?'显示排版':'查看原文'} selected={raw===p.id} onClick={()=>toggleRaw(raw===p.id?undefined:p.id)}><TextQuote/></Icon>}
                  <Icon label="复制发言"  onClick={()=>navigator.clipboard.writeText(p.text).then(()=>d.notify('已复制发言'),()=>d.notify('无法复制，请手动选择文字'))}><Copy/></Icon>
                  {!v.room.archived&&<>
                    <Icon label="引用回复" onClick={()=>{setReply(p);input.current?.focus()}}><CornerUpLeft/></Icon>
                    <Icon label="记录结论或待办" onClick={()=>show('记录',p)}><FilePlus2/></Icon>
                  </>}
                </div>
              </div>
              <div className="messageBody">
              {p.reply&&<button className={adjacent?"quote nearby":"quote"} title={p.quoted} onClick={()=>{returnTo(p.id);d.locate(p.reply)}}><CornerUpLeft/><span>{adjacent?'回复 '+who(v,p.quotedAuthor):who(v,p.quotedAuthor)+'　'+p.quoted}</span></button>}
              {p.options?<Poll d={d} p={p} v={v}/>:raw===p.id?<pre className="rawPost">{p.text}</pre>:<Markdown text={p.text}/>}
              <Assets files={p.files} add={v.room.archived?undefined:f=>{
                if(!files.some(a=>!(a instanceof File)&&a.id===f.id))change([...files,f])
                input.current?.focus()
              }}/>
              </div>
              {due.has(p.id)&&<button className="due" onClick={()=>show('待回应')}>等待 {due.get(p.id)?.map(id=>who(v,id)).join('、')} 回应</button>}
            </div>
          </article>
        </div>
      })}
      {d.history&&<button className="page" onClick={()=>d.page(true)}>加载后续发言</button>}
      </div>
    </div>
    {v.posts.length>1&&<Outline flow={d.scroller} view={v}/>}
    </div>
    <footer className="inner">
      {origin&&<button className="returnQuote" onClick={()=>{d.locate(origin);returnTo(undefined)}}><CornerUpLeft/>返回引用处</button>}
      {(d.scrollUp||d.unseen||d.history)&&<button className="bottom" onClick={()=>{returnTo(undefined);d.bottom()}}>{d.unseen?<CheckCheck/>:<ArrowDown/>}{d.unseen?'有新发言':'回到最新'}</button>}
      <Composer files={files} change={change} d={d} v={v} input={input} show={show} reply={reply} setReply={setReply}/>
    </footer>
  </main>
}
