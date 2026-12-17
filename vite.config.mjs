import { defineConfig } from 'vite'
import tailwindcss from '@tailwindcss/vite'

// The supported desktop and mobile browsers all load WOFF2.
const mathFonts={
  name:'math-fonts',
  enforce:'pre',
  transform(css,id){
    if(id.endsWith('/katex/dist/katex.min.css')){
      return css.replace(/format\("woff2"\),[^}]+/g,'format("woff2")')
    }
  }
}
export default defineConfig({plugins:[mathFonts,tailwindcss()],build:{assetsInlineLimit:0,outDir:'app',target:'es2022'}})
