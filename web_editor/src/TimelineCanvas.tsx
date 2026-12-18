import { useCallback, useEffect, useLayoutEffect, useMemo, useRef } from 'react'
import type { KeyboardEvent as ReactKeyboardEvent, PointerEvent as ReactPointerEvent } from 'react'
import type { Runtime } from './runtime'
import type { ProjectState, SubtitleCue } from './types'
import { chooseTickStep, formatTick } from './timeAxis'

const RULER_H = 28
const VIDEO_H = 46
const LANE_H = 26
const MIN_LANES = 2
const MAX_LANES = 3
const HEADER_W = 76
const EDGE_PX = 7
const MIN_ZOOM = 0.02 // px per second
const MAX_ZOOM = 2000
export const MIN_CUE_SEC = 0.04
const SCRUB_INTERVAL_MS = 40

const COLORS = {
  bg: '#16181c',
  header: '#202329',
  ruler: '#202329',
  stripe: 'rgba(255,255,255,0.025)',
  line: '#2e3239',
  text: '#c9ccd1',
  muted: '#7c818a',
  clip: '#2f4838',
  clipEdge: '#4e7a5d',
  cue: '#35506b',
  cueSelected: '#3f7fc4',
  cueDrag: '#5f9bdf',
  playhead: '#ff6b57',
  guide: '#ffd166',
  scroll: '#2a2e35',
  thumb: '#4a505a',
}

const clamp = (value: number, low: number, high: number): number => Math.min(high, Math.max(low, value))

/** Overlapping cues stack in lanes; three lanes at most, further ones share the last. */
function assignLanes(cues: SubtitleCue[]): Map<number, number> {
  const lanes = new Map<number, number>()
  const lastEnd: number[] = []
  for (const cue of cues) {
    let lane = 0
    while (lane < lastEnd.length && lastEnd[lane] as number > cue.start) lane++
    lane = Math.min(lane, MAX_LANES - 1)
    lastEnd[lane] = Math.max(lastEnd[lane] ?? 0, cue.end)
    lanes.set(cue.id, lane)
  }
  return lanes
}

function fitText(ctx: CanvasRenderingContext2D, text: string, maxWidth: number): string {
  if (maxWidth <= 0) return ''
  if (ctx.measureText(text).width <= maxWidth) return text
  let low = 0
  let high = text.length
  while (low < high) {
    const mid = Math.ceil((low + high) / 2)
    if (ctx.measureText(text.slice(0, mid)).width <= maxWidth) low = mid
    else high = mid - 1
  }
  return `${text.slice(0, Math.max(0, low - 1))}…`
}

function roundedRect(ctx: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number): void {
  const radius = Math.min(r, w / 2, h / 2)
  ctx.beginPath()
  ctx.moveTo(x + radius, y)
  ctx.arcTo(x + w, y, x + w, y + h, radius)
  ctx.arcTo(x + w, y + h, x, y + h, radius)
  ctx.arcTo(x, y + h, x, y, radius)
  ctx.arcTo(x, y, x + w, y, radius)
  ctx.closePath()
}

export interface TimelineCallbacks {
  onSeek: (t: number) => void
  onSelect: (id: number | null) => void
  onEdit: (id: number) => void
  onPreview: () => void
  onCommitRange: (cueId: number, start: number, end: number) => void
  onAction: (action: 'toggle_play') => void
}

/** Imperative handles used by the toolbar and the self-test harness. */
export interface TimelineApi {
  draw: () => void
  setZoom: (pxPerSec: number) => void
  zoomToFit: () => void
  getZoom: () => number
  setScrollSec: (sec: number) => void
  /** Self-test: pretend a drag moved a cue, without redrawing. */
  dragFrame: (cueId: number, start: number, end: number) => void
  endDrag: () => void
  viewport: () => { width: number; height: number; dpr: number }
}

let api: TimelineApi | null = null
export const getTimelineApi = (): TimelineApi | null => api

export function TimelineCanvas({
  project,
  rt,
  callbacks,
}: {
  project: ProjectState | null
  rt: Runtime
  callbacks: TimelineCallbacks
}) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const view = useRef({ zoom: MIN_ZOOM, scrollSec: 0, needFit: true })
  const lanes = useMemo(() => assignLanes(project?.cues ?? []), [project])
  const callbacksRef = useRef(callbacks)
  useEffect(() => {
    callbacksRef.current = callbacks
  }, [callbacks])

  const metrics = useCallback(() => {
    const canvas = canvasRef.current
    const width = Math.max(2, canvas?.clientWidth ?? 2)
    const height = Math.max(2, canvas?.clientHeight ?? 2)
    const duration = Math.max(rt.project?.duration ?? 1, 0.001)
    const v = view.current
    if (v.needFit) {
      v.zoom = clamp((width - HEADER_W) / duration, MIN_ZOOM, MAX_ZOOM)
      v.scrollSec = 0
      v.needFit = false
    }
    const contentW = width - HEADER_W
    const viewSec = contentW / v.zoom
    const maxScroll = Math.max(0, duration - viewSec)
    if (rt.playing && !rt.drag && (rt.playhead < v.scrollSec || rt.playhead > v.scrollSec + viewSec)) {
      v.scrollSec = Math.max(0, rt.playhead - viewSec * 0.1)
    }
    v.scrollSec = clamp(v.scrollSec, 0, maxScroll)
    let laneCount = MIN_LANES
    for (const lane of lanes.values()) laneCount = Math.max(laneCount, lane + 1)
    const videoTop = RULER_H
    const subTop = videoTop + VIDEO_H
    const subH = laneCount * LANE_H
    return {
      width,
      height,
      contentW,
      viewSec,
      maxScroll,
      duration,
      videoTop,
      subTop,
      subH,
      x: (t: number) => HEADER_W + (t - v.scrollSec) * v.zoom,
      timeAt: (px: number) => clamp((px - HEADER_W) / v.zoom + v.scrollSec, 0, rt.project?.duration ?? 0),
    }
  }, [lanes, rt])

  const draw = useCallback(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    const ctx = canvas.getContext('2d')
    if (!ctx) return
    const dpr = window.devicePixelRatio || 1
    const m = metrics()
    const pixelW = Math.round(m.width * dpr)
    const pixelH = Math.round(m.height * dpr)
    if (canvas.width !== pixelW || canvas.height !== pixelH) {
      canvas.width = pixelW
      canvas.height = pixelH
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    ctx.fillStyle = COLORS.bg
    ctx.fillRect(0, 0, m.width, m.height)

    const v = view.current
    const t0 = v.scrollSec
    const t1 = t0 + m.viewSec
    const bottom = m.subTop + m.subH

    // Stripes under every other major tick, so the eye can follow the ruler.
    const step = chooseTickStep(v.zoom)
    const first = Math.ceil(t0 / step - 1e-9)
    const last = Math.floor(t1 / step + 1e-9)
    ctx.fillStyle = COLORS.stripe
    for (let index = first; index <= last; index++) {
      if (index % 2 !== 0) continue
      const left = m.x(index * step)
      ctx.fillRect(left, m.videoTop, step * v.zoom, bottom - m.videoTop)
    }
    ctx.fillStyle = COLORS.ruler
    ctx.fillRect(HEADER_W, 0, m.contentW, RULER_H)

    // Ruler ticks and labels.
    ctx.strokeStyle = COLORS.line
    ctx.fillStyle = COLORS.text
    ctx.font = '11px system-ui, "Microsoft YaHei", sans-serif'
    ctx.textBaseline = 'top'
    const minor = step / 5
    if (minor * v.zoom >= 9) {
      for (let index = Math.ceil(t0 / minor - 1e-9); index * minor <= t1 + 1e-9; index++) {
        const px = Math.round(m.x(index * minor)) + 0.5
        ctx.beginPath()
        ctx.moveTo(px, RULER_H - 7)
        ctx.lineTo(px, RULER_H)
        ctx.stroke()
      }
    }
    for (let index = first; index <= last; index++) {
      const sec = index * step
      const px = Math.round(m.x(sec)) + 0.5
      ctx.beginPath()
      ctx.moveTo(px, 12)
      ctx.lineTo(px, bottom)
      ctx.strokeStyle = COLORS.line
      ctx.stroke()
      ctx.fillStyle = COLORS.text
      ctx.fillText(formatTick(sec, step), px + 4, 3)
    }

    // Picture shots: one block per clip, labelled with its source range.
    const clips = rt.project?.clips ?? []
    ctx.font = '11px system-ui, "Microsoft YaHei", sans-serif'
    for (const clip of clips) {
      if (clip.tl_out < t0 || clip.tl_in > t1) continue
      const left = m.x(clip.tl_in)
      const width = (clip.tl_out - clip.tl_in) * v.zoom
      roundedRect(ctx, left + 0.5, m.videoTop + 5, Math.max(2, width - 1), VIDEO_H - 10, 4)
      ctx.fillStyle = COLORS.clip
      ctx.fill()
      ctx.strokeStyle = COLORS.clipEdge
      ctx.stroke()
      const label = `${formatTick(clip.src_in, 1)}–${formatTick(clip.src_out, 1)}`
      if (width > 34) {
        ctx.fillStyle = '#dfe9e2'
        ctx.fillText(fitText(ctx, label, width - 10), left + 5, m.videoTop + VIDEO_H / 2 - 6)
      }
    }

    // Subtitle cues. Only the visible range is painted.
    const cues = rt.project?.cues ?? []
    const drag = rt.drag && rt.drag.kind !== 'scrub' ? rt.drag : null
    for (const cue of cues) {
      const live = drag && drag.cueId === cue.id ? drag : null
      const start = live ? live.start : cue.start
      const end = live ? live.end : cue.end
      if (end < t0 || start > t1) continue
      const lane = lanes.get(cue.id) ?? 0
      const left = m.x(start)
      const width = Math.max(1.5, (end - start) * v.zoom)
      const top = m.subTop + lane * LANE_H + 2
      const height = LANE_H - 4
      if (width < 4) {
        ctx.fillStyle = COLORS.cue
        ctx.fillRect(left, top, width, height)
        continue
      }
      roundedRect(ctx, left + 0.5, top, width - 1, height, 4)
      ctx.fillStyle = live ? COLORS.cueDrag : rt.selectedId === cue.id ? COLORS.cueSelected : COLORS.cue
      ctx.fill()
      if (rt.selectedId === cue.id && !live) {
        ctx.strokeStyle = '#9cc6f2'
        ctx.stroke()
      }
      if (width > 26) {
        ctx.fillStyle = '#eef3f8'
        ctx.fillText(fitText(ctx, cue.text, width - 10), left + 5, top + 5)
      }
    }

    ctx.strokeStyle = COLORS.line
    ctx.beginPath()
    ctx.moveTo(HEADER_W, m.subTop + 0.5)
    ctx.lineTo(m.width, m.subTop + 0.5)
    ctx.moveTo(HEADER_W, bottom + 0.5)
    ctx.lineTo(m.width, bottom + 0.5)
    ctx.stroke()

    // Snap guide under a drag.
    if (drag && drag.guide !== null) {
      const px = Math.round(m.x(drag.guide)) + 0.5
      ctx.setLineDash([4, 4])
      ctx.strokeStyle = COLORS.guide
      ctx.beginPath()
      ctx.moveTo(px, RULER_H)
      ctx.lineTo(px, bottom)
      ctx.stroke()
      ctx.setLineDash([])
    }

    // Playhead: a line over both tracks and a cap in the ruler.
    const headX = Math.round(m.x(rt.playhead)) + 0.5
    ctx.strokeStyle = COLORS.playhead
    ctx.beginPath()
    ctx.moveTo(headX, 0)
    ctx.lineTo(headX, bottom)
    ctx.stroke()
    ctx.fillStyle = COLORS.playhead
    ctx.beginPath()
    ctx.moveTo(headX - 5, 0)
    ctx.lineTo(headX + 5, 0)
    ctx.lineTo(headX, 10)
    ctx.closePath()
    ctx.fill()

    // Track headers cover the content that scrolls under them.
    ctx.fillStyle = COLORS.header
    ctx.fillRect(0, 0, HEADER_W, m.height)
    ctx.strokeStyle = COLORS.line
    ctx.beginPath()
    ctx.moveTo(HEADER_W + 0.5, 0)
    ctx.lineTo(HEADER_W + 0.5, m.height)
    ctx.stroke()
    ctx.fillStyle = COLORS.muted
    ctx.font = '12px system-ui, "Microsoft YaHei", sans-serif'
    ctx.fillText('视频', 12, m.videoTop + VIDEO_H / 2 - 7)
    ctx.fillText('字幕', 12, m.subTop + 10)

    // Overview scrollbar: where the visible window sits in the whole timeline.
    const barY = bottom + 8
    if (m.height > barY + 6) {
      ctx.fillStyle = COLORS.scroll
      ctx.fillRect(HEADER_W, barY, m.contentW, 4)
      const span = m.duration > 0 ? m.viewSec / m.duration : 1
      ctx.fillStyle = COLORS.thumb
      ctx.fillRect(HEADER_W + (v.scrollSec / m.duration) * m.contentW, barY, Math.max(24, span * m.contentW), 4)
    }
  }, [lanes, metrics, rt])

  const hitTest = useCallback(
    (px: number, py: number): { cue: SubtitleCue; edge: 'start' | 'end' | null } | null => {
      const project = rt.project
      if (!project || py < RULER_H + VIDEO_H) return null
      const m = metrics()
      if (py >= m.subTop + m.subH) return null
      let best: { cue: SubtitleCue; edge: 'start' | 'end' | null; lane: number } | null = null
      for (const cue of project.cues) {
        const lane = lanes.get(cue.id) ?? 0
        const left = m.x(cue.start)
        const width = Math.max(4, (cue.end - cue.start) * view.current.zoom)
        const top = m.subTop + lane * LANE_H
        if (px < left - 2 || px > left + width + 2 || py < top || py > top + LANE_H) continue
        if (best && best.lane >= lane) continue
        const edge = px <= left + EDGE_PX ? 'start' : px >= left + width - EDGE_PX ? 'end' : null
        best = { cue, edge, lane }
      }
      return best ? { cue: best.cue, edge: best.edge } : null
    },
    [lanes, metrics, rt],
  )

  const localPoint = (event: ReactPointerEvent<HTMLCanvasElement>): { x: number; y: number } => {
    const rect = event.currentTarget.getBoundingClientRect()
    return { x: event.clientX - rect.left, y: event.clientY - rect.top }
  }

  const onPointerDown = (event: ReactPointerEvent<HTMLCanvasElement>) => {
    const project = rt.project
    if (!project || event.button !== 0) return
    const { x, y } = localPoint(event)
    const time = metrics().timeAt(x)
    event.currentTarget.focus()
    event.currentTarget.setPointerCapture(event.pointerId)
    if (y < RULER_H) {
      rt.drag = { kind: 'scrub', lastSeekAt: performance.now() }
      rt.playhead = time
      callbacksRef.current.onSeek(time)
      draw()
      return
    }
    const hit = hitTest(x, y)
    if (hit) {
      rt.selectedId = hit.cue.id
      callbacksRef.current.onSelect(hit.cue.id)
      rt.drag = {
        kind: hit.edge === null ? 'move' : 'trim',
        cueId: hit.cue.id,
        edge: hit.edge ?? 'end',
        grabDt: time - hit.cue.start,
        originStart: hit.cue.start,
        originEnd: hit.cue.end,
        seq: 0,
        sentSeq: 0,
        start: hit.cue.start,
        end: hit.cue.end,
        guide: null,
        inFlight: false,
        moved: false,
      }
    } else {
      rt.selectedId = null
      callbacksRef.current.onSelect(null)
    }
    draw()
  }

  const onPointerMove = (event: ReactPointerEvent<HTMLCanvasElement>) => {
    const drag = rt.drag
    const project = rt.project
    if (!drag || !project) return
    const time = metrics().timeAt(localPoint(event).x)
    if (drag.kind === 'scrub') {
      const now = performance.now()
      if (now - drag.lastSeekAt >= SCRUB_INTERVAL_MS) {
        drag.lastSeekAt = now
        callbacksRef.current.onSeek(time)
      }
      rt.playhead = time
      draw()
      return
    }
    // Always from the pick-up position, so a stale preview answer cannot drift.
    let start = drag.originStart
    let end = drag.originEnd
    if (drag.kind === 'move') {
      start = time - drag.grabDt
      end = start + (drag.originEnd - drag.originStart)
    } else if (drag.edge === 'start') {
      start = Math.min(time, drag.originEnd - MIN_CUE_SEC)
    } else {
      end = Math.max(time, drag.originStart + MIN_CUE_SEC)
    }
    start = clamp(start, 0, project.duration)
    end = clamp(end, start + MIN_CUE_SEC, project.duration)
    start = Math.min(start, end - MIN_CUE_SEC)
    if (!drag.moved && (start !== drag.originStart || end !== drag.originEnd)) drag.moved = true
    drag.seq += 1
    drag.start = start
    drag.end = end
    callbacksRef.current.onPreview()
    draw()
  }

  const onPointerUp = (event: ReactPointerEvent<HTMLCanvasElement>) => {
    const drag = rt.drag
    if (!drag) return
    event.currentTarget.releasePointerCapture(event.pointerId)
    if (drag.kind === 'scrub') {
      callbacksRef.current.onSeek(metrics().timeAt(localPoint(event).x))
    } else if (drag.moved) {
      callbacksRef.current.onCommitRange(drag.cueId, drag.start, drag.end)
    }
    rt.drag = null
    draw()
  }

  const onPointerCancel = () => {
    rt.drag = null
    draw()
  }

  const onDoubleClick = (event: ReactPointerEvent<HTMLCanvasElement>) => {
    const { x, y } = localPoint(event)
    const hit = hitTest(x, y)
    if (hit) callbacksRef.current.onEdit(hit.cue.id)
  }

  const onKeyDown = (event: ReactKeyboardEvent<HTMLCanvasElement>) => {
    if (event.code === 'Space') {
      event.preventDefault()
      callbacksRef.current.onAction('toggle_play')
    }
  }

  // Wheel zoom must be cancelable, so it is a native non-passive listener.
  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    const onWheel = (event: WheelEvent) => {
      const project = rt.project
      if (!project) return
      event.preventDefault()
      const v = view.current
      v.needFit = false
      if (event.ctrlKey || event.metaKey) {
        const rect = canvas.getBoundingClientRect()
        const px = event.clientX - rect.left
        const m = metrics()
        const anchor = m.timeAt(px)
        const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? 400 : 1
        v.zoom = clamp(v.zoom * Math.exp(-(event.deltaY * unit) / 400), MIN_ZOOM, MAX_ZOOM)
        const viewSec = m.contentW / v.zoom
        v.scrollSec = clamp(anchor - (px - HEADER_W) / v.zoom, 0, Math.max(0, project.duration - viewSec))
      } else {
        const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? 400 : 1
        const delta = (event.deltaX || event.deltaY) * unit
        const viewSec = metrics().contentW / v.zoom
        v.scrollSec = clamp(v.scrollSec + delta / v.zoom, 0, Math.max(0, project.duration - viewSec))
      }
      draw()
    }
    canvas.addEventListener('wheel', onWheel, { passive: false })
    return () => canvas.removeEventListener('wheel', onWheel)
  }, [draw, metrics, rt])

  useLayoutEffect(() => {
    draw()
  }, [draw, project])

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    const observer = new ResizeObserver(() => draw())
    observer.observe(canvas)
    return () => observer.disconnect()
  }, [draw])

  useEffect(() => {
    api = {
      draw,
      setZoom: (pxPerSec) => {
        view.current.zoom = clamp(pxPerSec, MIN_ZOOM, MAX_ZOOM)
        view.current.needFit = false
      },
      zoomToFit: () => {
        view.current.needFit = true
      },
      getZoom: () => view.current.zoom,
      setScrollSec: (sec) => {
        view.current.scrollSec = Math.max(0, sec)
        view.current.needFit = false
      },
      dragFrame: (cueId, start, end) => {
        if (!rt.drag || rt.drag.kind === 'scrub' || rt.drag.cueId !== cueId) {
          rt.drag = {
            kind: 'move',
            cueId,
            edge: 'end',
            grabDt: 0,
            originStart: start,
            originEnd: end,
            seq: 0,
            sentSeq: 0,
            start,
            end,
            guide: null,
            inFlight: false,
            moved: true,
          }
        }
        rt.drag.start = start
        rt.drag.end = end
      },
      endDrag: () => {
        rt.drag = null
      },
      viewport: () => ({
        width: canvasRef.current?.clientWidth ?? 0,
        height: canvasRef.current?.clientHeight ?? 0,
        dpr: window.devicePixelRatio || 1,
      }),
    }
    return () => {
      api = null
    }
  }, [draw, rt])

  return (
    <canvas
      ref={canvasRef}
      className="timeline-canvas"
      tabIndex={0}
      aria-label="时间轴"
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={onPointerCancel}
      onDoubleClick={onDoubleClick}
      onKeyDown={onKeyDown}
    />
  )
}

