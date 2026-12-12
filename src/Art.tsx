const sprites=[
  ['#ffe8c2','#4a302b','#f9b675','#f48039',[
  '..kk....kk..','..kakkkkak..','..kaaaaakk..','.kaaaaaaaak.','.kaawaawaak.','.kwkwwwwkwk.','.kwwwwkwwwk.','..kwwwwwwk..','...kkkkkk...','..krraarrk..','..krrrrrrk..']],
  ['#dfedff','#183865','#519bfd','#2073db',[
  '.....kk.....','.....ak.....','..kkkkkkkk..','.kaaaaaaaak.','.kakkkkkkak.','kkkwwkkwwkkk','kakwwkkwwkak','kkakkkkkkakk','.kaaaaaaaak.','..kkkkkkkk..','...kr..rk...']],
  ['#ffe4d5','#612e29','#ff905d','#e16340',[
  '............','...rrrrrr...','..raaaaaara.','.raaaaaaaar.','.rakaaaakar.','rrakaaaakarr','rraaaaaaaarr','..raaaaaara.','..rrarrrarr.','..r.r..r.r..','............']],
  ['#ece4ff','#452b76','#af88fc','#7952de',[
  '......w.....','.....wrw....','...rrrrrr...','..raaaaaar..','.rawwaawwar.','.rawkaakwar.','.rawwaawwar.','.raaaaaaaar.','.raaarr aaar.'.replace(" ",""),'.rarraarrar.','.rr..rr..rr.']]
] as const
export function Avatar({name,user=false}:{name:string,user?:boolean}){
  const n=user?0:/codex/i.test(name)?1:/claude/i.test(name)?2:/gemini/i.test(name)?3:1+(name.charCodeAt(0)||0)%3
  const [bg,k,a,r,lines]=sprites[n]
  return <svg className="avatar" aria-hidden="true" viewBox="0 0 16 16" shapeRendering="crispEdges" style={{background:bg}}>
    {Object.entries({k,a,r,w:'#fff9ef'}).map(([ch,color])=><path key={ch} fill={color} d={lines.map((s,y)=>[...s].map((p,x)=>p===ch?'M'+(x+2)+' '+(y+3)+'h1v1h-1z':'').join('')).join('')}/>)}
  </svg>
}
