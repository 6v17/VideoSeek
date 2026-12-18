/** Self-test driver: Python asks, the page measures and replies.
 *  PoC scaffolding only — nothing here is on the normal editing path. */
import { onBridgeMessage } from './bridge'
import { playheadArrivals, stateApply } from './measure'
import { getTimelineApi } from './TimelineCanvas'
import type { Runtime } from './runtime'
import type { Ack, Inbound } from './types'

export interface SelfTestDeps {
  rt: Runtime
  send: (message: object) => void
  commit: (kind: string, payload: Record<string, unknown>) => Promise<Ack>
  history: (kind: 'undo' | 'redo') => Promise<Ack>
  select: (id: number | null) => void
}

interface Summary {
  count: number
  min: number
  p50: number
  p95: number
  max: number
  mean: number
}

function summarize(values: number[]): Summary {
  if (values.length === 0) return { count: 0, min: 0, p50: 0, p95: 0, max: 0, mean: 0 }
  const sorted = [...values].sort((a, b) => a - b)
  const at = (ratio: number): number => sorted[Math.min(sorted.length - 1, Math.floor(ratio * sorted.length))] as number
  const mean = values.reduce((sum, value) => sum + value, 0) / values.length
  return { count: values.length, min: sorted[0] as number, p50: at(0.5), p95: at(0.95), max: sorted[sorted.length - 1] as number, mean }
}

const sleep = (ms: number): Promise<void> => new Promise((resolve) => setTimeout(resolve, ms))
const nextFrame = (): Promise<number> => new Promise((resolve) => requestAnimationFrame(resolve))

/** Animation frames in ``ms``. Ends by the clock even when no frame ever comes. */
async function frameRate(ms: number): Promise<number> {
  const deadline = performance.now() + ms
  let frames = 0
  for (;;) {
    const remaining = deadline - performance.now()
    if (remaining <= 0) break
    const arrived = await Promise.race([nextFrame().then(() => true), sleep(remaining).then(() => false)])
    if (arrived) frames++
  }
  return frames
}

function requireTimeline(): NonNullable<ReturnType<typeof getTimelineApi>> {
  const api = getTimelineApi()
  if (!api) throw new Error('timeline canvas is not mounted')
  return api
}

function requireProject(rt: Runtime) {
  if (!rt.project) throw new Error('no project state yet')
  return rt.project
}

/** One Python -> page -> Python message round trip, measured on this side. */
function echoRoundTrip(id: number): Promise<number> {
  return new Promise((resolve) => {
    const started = performance.now()
    const off = onBridgeMessage((message: Inbound) => {
      if (message.type !== 'echo_reply' || message.id !== id) return
      off()
      resolve(performance.now() - started)
    })
  })
}

export async function runSelfTest(message: { id: number; kind: string; params: Record<string, unknown> }, deps: SelfTestDeps): Promise<unknown> {
  const { kind, params } = message
  switch (kind) {
    case 'info': {
      const api = requireTimeline()
      return {
        dpr: window.devicePixelRatio || 1,
        viewport: api.viewport(),
        user_agent: navigator.userAgent,
        cues: deps.rt.project?.cues.length ?? 0,
        zoom: api.getZoom(),
        visibility: document.visibilityState,
        has_focus: document.hasFocus(),
      }
    }

    case 'frame_rate': {
      // Animation frames in the window, plus what Chromium thinks of the page:
      // a hidden or occluded page stops getting frames and throttles timers.
      const ms = Math.max(100, Number(params.ms ?? 1000))
      return { ms, frames: await frameRate(ms), visibility: document.visibilityState, has_focus: document.hasFocus() }
    }

    case 'latency': {
      const count = Math.max(1, Number(params.count ?? 200))
      const samples: number[] = []
      for (let index = 0; index < count; index++) {
        const pending = echoRoundTrip(index)
        deps.send({ type: 'echo', id: index })
        samples.push(await pending)
      }
      return summarize(samples)
    }

    case 'state_apply_start': {
      stateApply.armed = true
      stateApply.parse = []
      stateApply.apply = []
      stateApply.startedAt = 0
      return {}
    }

    case 'state_apply_stop': {
      stateApply.armed = false
      return { samples: stateApply.apply.length, parse_ms: summarize(stateApply.parse), apply_ms: summarize(stateApply.apply) }
    }

    case 'bench_drag': {
      const api = requireTimeline()
      const project = requireProject(deps.rt)
      const frames = Math.max(1, Number(params.frames ?? 300))
      const zoom = Number(params.px_per_sec ?? 0)
      if (zoom > 0) api.setZoom(zoom)
      else api.zoomToFit()
      api.draw()
      const cue = project.cues[Math.floor(project.cues.length / 2)] ?? project.cues[0]
      if (!cue) throw new Error('no cues to drag')
      const drawMs: number[] = []
      const frameMs: number[] = []
      let previous = await nextFrame()
      for (let index = 0; index < frames; index++) {
        const offset = index % 2 === 0 ? 0.05 : -0.05
        api.dragFrame(cue.id, Math.max(0, cue.start + offset), Math.min(project.duration, cue.end + offset))
        const started = performance.now()
        api.draw()
        drawMs.push(performance.now() - started)
        const now = await nextFrame()
        frameMs.push(now - previous)
        previous = now
      }
      api.endDrag()
      api.draw()
      return { frames, zoom: api.getZoom(), draw_ms: summarize(drawMs), frame_ms: summarize(frameMs), frames_over_25ms: frameMs.filter((value) => value > 25).length }
    }

    case 'bench_zoom': {
      const api = requireTimeline()
      requireProject(deps.rt)
      const frames = Math.max(1, Number(params.frames ?? 120))
      api.zoomToFit()
      const base = api.getZoom()
      const drawMs: number[] = []
      const frameMs: number[] = []
      let previous = await nextFrame()
      for (let index = 0; index < frames; index++) {
        // Ping-pong between the fitted view and eight times that, like a wheel zoom.
        const phase = index % 60 < 30 ? (index % 60) / 30 : (60 - (index % 60)) / 30
        api.setZoom(base * 8 ** phase)
        const started = performance.now()
        api.draw()
        drawMs.push(performance.now() - started)
        const now = await nextFrame()
        frameMs.push(now - previous)
        previous = now
      }
      api.zoomToFit()
      api.draw()
      return { frames, draw_ms: summarize(drawMs), frame_ms: summarize(frameMs), frames_over_25ms: frameMs.filter((value) => value > 25).length }
    }

    case 'protocol': {
      const project = requireProject(deps.rt)
      const cues = project.cues
      if (cues.length < 20) throw new Error('protocol test needs at least 20 cues')
      const first = cues[5] as NonNullable<(typeof cues)[number]>
      const second = cues[9] as NonNullable<(typeof cues)[number]>
      const victim = cues[12] as NonNullable<(typeof cues)[number]>
      const startRevision = deps.rt.revision
      const mid = (second.start + second.end) / 2
      const steps: Record<string, unknown> = {}
      steps.move = await deps.commit('set_range', { cue_id: first.id, start: first.start + 1.0, end: first.end + 1.0 })
      steps.text = await deps.commit('set_text', { cue_id: first.id, text: '时间轴 PoC：改过的台词' })
      steps.split = await deps.commit('split', { cue_id: second.id, at: mid, text_index: 2 })
      steps.delete = await deps.commit('delete', { cue_ids: [victim.id] })
      steps.stale = await new Promise<Ack>((resolve) => {
        const opId = `stale-${Date.now()}`
        const off = onBridgeMessage((message: Inbound) => {
          if (message.type !== 'ack' || message.op_id !== opId) return
          off()
          resolve(message)
        })
        deps.send({ type: 'commit', op_id: opId, base_revision: startRevision, kind: 'set_text', cue_id: first.id, text: 'stale write' })
      })
      steps.undo = [await deps.history('undo'), await deps.history('undo')]
      steps.redo = await deps.history('redo')
      return {
        steps,
        ids: { first: first.id, second: second.id, victim: victim.id, mid },
        final: { revision: deps.rt.revision, cues: deps.rt.project?.cues.length ?? 0 },
      }
    }

    case 'playhead_stats_start': {
      playheadArrivals.armed = true
      playheadArrivals.at = []
      playheadArrivals.t = []
      playheadArrivals.work = []
      return {}
    }

    case 'playhead_stats_stop': {
      playheadArrivals.armed = false
      const at = playheadArrivals.at
      const gaps: number[] = []
      for (let index = 1; index < at.length; index++) gaps.push((at[index] as number) - (at[index - 1] as number))
      const span = at.length > 1 ? ((at[at.length - 1] as number) - (at[0] as number)) / 1000 : 0
      return {
        count: at.length,
        span_sec: span,
        rate_hz: span > 0 ? at.length / span : 0,
        gap_ms: summarize(gaps),
        // Arrivals bunched inside 5 ms: the page was blocked and caught up in a burst.
        within_5ms: gaps.filter((value) => value < 5).length,
        handler_ms: summarize(playheadArrivals.work),
        t: playheadArrivals.t.slice(0, 400),
        visibility: document.visibilityState,
        has_focus: document.hasFocus(),
      }
    }

    case 'set_zoom': {
      const api = requireTimeline()
      const zoom = Number(params.px_per_sec ?? 0)
      if (zoom > 0) api.setZoom(zoom)
      else api.zoomToFit()
      api.setScrollSec(Math.max(0, Number(params.scroll_sec ?? 0)))
      api.draw()
      return { zoom: api.getZoom() }
    }

    case 'select': {
      deps.select(params.cue_id == null ? null : Number(params.cue_id))
      return {}
    }

    default:
      throw new Error(`unknown self-test kind ${kind}`)
  }
}
