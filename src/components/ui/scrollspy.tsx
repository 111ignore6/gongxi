// ReUI @reui/scrollspy — https://reui.io/r/scrollspy.json
// Adapted for dynamic message windows, resize and clipped jump destinations.
"use client"

import type { ReactNode, RefObject } from "react"
import { useCallback, useLayoutEffect, useRef } from "react"

type ScrollspyProps = {
  children: ReactNode
  targetRef?: RefObject<
    HTMLElement | HTMLDivElement | Document | null | undefined
  >
  onUpdate?: (id: string) => void
  offset?: number
  smooth?: boolean
  className?: string
  dataAttribute?: string
  history?: boolean
  centered?: boolean
  sections?: string
}

export function Scrollspy({
  children,
  targetRef,
  onUpdate,
  className,
  offset = 0,
  smooth = true,
  centered = false,
  sections,
  dataAttribute = "scrollspy",
  history = true,
}: ScrollspyProps) {
  const selfRef = useRef<HTMLDivElement | null>(null)
  const anchorElementsRef = useRef<Element[] | null>(null)
  const prevIdTracker = useRef<string | null>(null)

  const pinned = useRef<{id:string, top:number} | null>(null)

  // Sets active nav, hash, prevIdTracker, and calls onUpdate
  const setActiveSection = useCallback(
    (sectionId: string | null, force = false) => {
      if (!sectionId || (!force && prevIdTracker.current === sectionId)) return
      anchorElementsRef.current?.forEach((item) => {
        const id = item.getAttribute(`data-${dataAttribute}-anchor`)
        if (id === sectionId) {
          item.setAttribute("data-active", "true")
          item.setAttribute("aria-current", "true")
        } else {
          item.removeAttribute("data-active")
          item.removeAttribute("aria-current")
        }
      })
      if (onUpdate) onUpdate(sectionId)
      if (history && (force || prevIdTracker.current !== sectionId)) {
        window.history.replaceState({}, "", `#${sectionId}`)
      }
      prevIdTracker.current = sectionId
    },
    [anchorElementsRef, dataAttribute, history, onUpdate]
  )

  const handleScroll = useCallback(() => {
    if (!anchorElementsRef.current || anchorElementsRef.current.length === 0)
      return

    let scrollElement =
      targetRef?.current === document
        ? document.documentElement
        : (targetRef?.current as HTMLElement)

    if (!scrollElement) return

    // If the scrollElement has a data-slot="scroll-area-viewport" inside, use that
    const viewport = scrollElement.querySelector(
      '[data-slot="scroll-area-viewport"]'
    )
    if (viewport instanceof HTMLElement) {
      scrollElement = viewport
    }

    const scrollTop =
      scrollElement === document.documentElement
        ? window.scrollY || document.documentElement.scrollTop
        : scrollElement.scrollTop

    if (pinned.current && Math.abs(pinned.current.top-scrollTop)<0.5) {
      return setActiveSection(pinned.current.id)
    }
    pinned.current = null
    const end = scrollElement.scrollHeight-scrollElement.clientHeight
    const half = scrollElement.clientHeight/2
    const line = centered ? half + .85*(Math.max(0,half-end+scrollTop)-Math.max(0,half-scrollTop)) : offset
    // Message anchors are in document order. Only read O(log n) section positions.
    const anchors = anchorElementsRef.current
    let lo = 0, hi = anchors.length
    while (lo < hi) {
      const mid = (lo+hi) >>> 1
      const anchor = anchors[mid]
      const section = document.getElementById(anchor.getAttribute('data-'+dataAttribute+'-anchor')!)
      const customOffset = Number(anchor.getAttribute('data-'+dataAttribute+'-offset') ?? line)
      if (section && section.offsetTop <= scrollTop+customOffset) lo = mid+1
      else hi = mid
    }
    const activeIdx = scrollTop<=1 ? 0 : scrollTop>=end-2 ? anchors.length-1 : Math.max(0,lo-1)

    // Set only one anchor active and sync the URL hash
    const activeAnchor = anchorElementsRef.current[activeIdx]
    const sectionId =
      activeAnchor?.getAttribute(`data-${dataAttribute}-anchor`) || null

    setActiveSection(sectionId)
  }, [centered, targetRef, dataAttribute, offset, setActiveSection])

  const scrollTo = useCallback(
    (anchorElement: HTMLElement) => (event?: Event) => {
      if (event) event.preventDefault()
      const sectionId =
        anchorElement
          .getAttribute(`data-${dataAttribute}-anchor`)
          ?.replace("#", "") || null
      if (!sectionId) return
      const sectionElement = document.getElementById(sectionId)
      if (!sectionElement) return

      let scrollToElement: HTMLElement | Window | null =
        targetRef?.current === document
          ? window
          : (targetRef?.current as HTMLElement)

      if (scrollToElement instanceof HTMLElement) {
        const viewport = scrollToElement.querySelector(
          '[data-slot="scroll-area-viewport"]'
        )
        if (viewport instanceof HTMLElement) {
          scrollToElement = viewport
        }
      }

      let customOffset = offset
      const dataOffset = anchorElement.getAttribute(
        `data-${dataAttribute}-offset`
      )
      if (dataOffset) {
        customOffset = parseInt(dataOffset, 10)
      }

      if (centered && scrollToElement instanceof HTMLElement) customOffset = Math.max(20,(scrollToElement.clientHeight-sectionElement.offsetHeight)/2)
      const scrollTop = sectionElement.offsetTop - customOffset

      if (scrollToElement && "scrollTo" in scrollToElement) {
        scrollToElement.scrollTo({
          top: scrollTop,
          left: 0,
          behavior: smooth ? "smooth" : "auto",
        })
      }
      if (!smooth && scrollToElement instanceof HTMLElement) pinned.current = {id:sectionId,top:scrollToElement.scrollTop}
      setActiveSection(sectionId, true)
    },
    [centered, dataAttribute, offset, smooth, targetRef, setActiveSection]
  )

  // Scroll to the section if the ID is present in the URL hash
  const scrollToHashSection = useCallback(() => {
    const hash = CSS.escape(window.location.hash.replace("#", ""))

    if (hash) {
      const targetElement = document.querySelector(
        `[data-${dataAttribute}-anchor="${hash}"]`
      ) as HTMLElement
      if (targetElement) {
        scrollTo(targetElement)()
      }
    }
  }, [dataAttribute, scrollTo])

  useLayoutEffect(() => {
    // Query elements and store them in the ref, avoiding unnecessary re-renders
    if (selfRef.current) {
      anchorElementsRef.current = Array.from(
        selfRef.current.querySelectorAll(`[data-${dataAttribute}-anchor]`)
      )
    }

    const root = targetRef?.current
    if (!root) return
    const viewport = root.querySelector<HTMLElement>('[data-slot="scroll-area-viewport"]') ?? root
    const controller = new AbortController()
    const {signal} = controller
    const resize = new ResizeObserver(schedule)
    let frame = 0
    function schedule(){
      if (!frame) frame = requestAnimationFrame(()=>{frame=0;handleScroll()})
    }
    prevIdTracker.current = null
    anchorElementsRef.current?.forEach(item=>{
      item.addEventListener("click",scrollTo(item as HTMLElement),{signal})
      const section = document.getElementById(item.getAttribute('data-'+dataAttribute+'-anchor')!)
      if (section) resize.observe(section)
    })
    if (viewport instanceof HTMLElement) resize.observe(viewport)
    viewport.addEventListener('scroll',schedule,{signal})
    viewport.addEventListener('postjump',e=>{
      const id = (e as CustomEvent<string>).detail
      if (viewport instanceof HTMLElement) pinned.current={id,top:viewport.scrollTop}
      setActiveSection(id,true)
    },{signal})
    if (history) scrollToHashSection()
    handleScroll()
    return ()=>{
      controller.abort()
      resize.disconnect()
      cancelAnimationFrame(frame)
    }
  }, [
    history, sections, setActiveSection,
    targetRef,
    selfRef,
    handleScroll,
    dataAttribute,
    scrollTo,
    scrollToHashSection,
  ])

  return (
    <div data-slot="scrollspy" className={className} ref={selfRef}>
      {children}
    </div>
  )
}