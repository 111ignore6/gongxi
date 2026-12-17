export function Avatar({name,user=false}:{name:string,user?:boolean}){
 const initial=Array.from(name.trim())[0]?.toUpperCase()||'·'
 const hue=user?'var(--accent)':/deepseek/i.test(name)?'#977de5':/codex/i.test(name)?'#498ad4':/claude/i.test(name)?'#d78051':'var(--accent)'
 return <span className="avatar" aria-hidden="true" style={{'--identity':hue} as React.CSSProperties}>{initial}</span>
}
