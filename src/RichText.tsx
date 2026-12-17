import MarkdownIt from 'markdown-it'
import {katex} from '@mdit/plugin-katex'
import 'katex/dist/katex.min.css'
import hljs from 'highlight.js/lib/core'
import python from 'highlight.js/lib/languages/python'
import javascript from 'highlight.js/lib/languages/javascript'
import typescript from 'highlight.js/lib/languages/typescript'
import bash from 'highlight.js/lib/languages/bash'
import json from 'highlight.js/lib/languages/json'
import sql from 'highlight.js/lib/languages/sql'
import r from 'highlight.js/lib/languages/r'
import css from 'highlight.js/lib/languages/css'
import xml from 'highlight.js/lib/languages/xml'
import {memo,useMemo} from 'react'
import './RichText.css'

for(const [name,grammar] of Object.entries({python,javascript,typescript,bash,json,sql,r,css,xml}))hljs.registerLanguage(name,grammar)
const md=new MarkdownIt({html:false,breaks:true,linkify:true,maxNesting:32})
const escape=md.utils.escapeHtml
md.use(katex,{delimiters:'all',mathFence:true,trust:false,maxExpand:500,maxSize:20,throwOnError:false})
md.disable('image')
md.validateLink=href=>/^(https?:\/\/|mailto:)/i.test(href)
const rules=md.renderer.rules
rules.link_open=(tokens,i,opts,_env,self)=>{
 tokens[i].attrSet('rel','noopener noreferrer nofollow')
 tokens[i].attrSet('target','_blank')
 return self.renderToken(tokens,i,opts)
}
rules.table_open=()=>'<div class="tableScroll" role="region" tabindex="0" aria-label="消息表格"><table>'
rules.table_close=()=>'</table></div>'
rules.th_open=(tokens,i,opts,_env,self)=>{
 tokens[i].attrSet('scope','col')
 return self.renderToken(tokens,i,opts)
}
rules.fence=(tokens,i)=>{
 const token=tokens[i]
 const lang=token.info.trim().split(/\s/)[0].toLowerCase()
 const src=token.content
 const body=src.length<100000&&lang&&hljs.getLanguage(lang)
   ?hljs.highlight(src,{language:lang,ignoreIllegals:true}).value:escape(src)
 return '<div class="snippet"><div><span>'+escape(lang||'text')+'</span><button type="button">复制代码</button></div><pre tabindex="0"><code>'+body+'</code></pre></div>'
}
// Recognize plain-text lists only inside paragraphs, leaving code and math intact.
md.core.ruler.before('inline','plain_list',state=>{
 const out:typeof state.tokens=[]
 state.tokens.forEach((t,i)=>{
   const lines=t.type==='inline'&&state.tokens[i-1]?.type==='paragraph_open'?t.content.split('\n'):[]
   if(lines.length<2||!lines.every(line=>/^[·•]\s+\S/.test(line))){out.push(t);return}
   state.tokens[i-1].hidden=true
   state.tokens[i+1].hidden=true
   out.push(new state.Token('bullet_list_open','ul',1))
   for(const line of lines){
     const item=new state.Token('inline','',0)
     item.content=line.slice(1).trimStart()
     item.children=[]
     out.push(new state.Token('list_item_open','li',1),item,new state.Token('list_item_close','li',-1))
   }
   out.push(new state.Token('bullet_list_close','ul',-1))
 })
 state.tokens=out
})
md.core.ruler.after('inline','checkboxes',state=>{
 const tokens=state.tokens
 for(let i=2;i<tokens.length;i++){
   if(tokens[i-2].type!=='list_item_open'||tokens[i].type!=='inline')continue
   const first=tokens[i].children?.[0]
   if(first?.type==='text')first.content=first.content.replace(/^\[([ xX])\]\s+/,(_,v)=>v===' '?'☐  ':'☑  ')
 }
})
export const Markdown=memo(({text}:{text:string})=>{
 const html=useMemo(()=>{
   try{return md.render(text)}
   catch{return '<pre>'+escape(text)+'</pre>'}
 },[text])
 return <div className="prose" onClick={async e=>{
   const button=(e.target as HTMLElement).closest('.snippet button')
   if(!button)return
   const code=button.closest('.snippet')?.querySelector('code')?.textContent
   if(code==null)return
   try{await navigator.clipboard.writeText(code);button.textContent='已复制'}
   catch{button.textContent='请手动复制'}
   setTimeout(()=>button.textContent='复制代码',1600)
 }} dangerouslySetInnerHTML={{__html:html}}/>
})
