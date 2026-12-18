/** Mutable editor state shared with the canvas and the self-test harness.
 *  It is changed in place so a playhead tick never needs a React render. */
import type { ProjectState } from './types'

export type CueDrag = {
  kind: 'move' | 'trim'
  cueId: number
  edge: 'start' | 'end'
  grabDt: number
  originStart: number
  originEnd: number
  seq: number
  sentSeq: number
  start: number
  end: number
  guide: number | null
  inFlight: boolean
  moved: boolean
}

export type ScrubDrag = { kind: 'scrub'; lastSeekAt: number }

export interface Runtime {
  project: ProjectState | null
  revision: number
  playhead: number
  playing: boolean
  selectedId: number | null
  drag: CueDrag | ScrubDrag | null
}

export function createRuntime(): Runtime {
  return { project: null, revision: 0, playhead: 0, playing: false, selectedId: null, drag: null }
}
