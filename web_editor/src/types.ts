export interface TimelineClip {
  id: string
  source: string
  tl_in: number
  tl_out: number
  src_in: number
  src_out: number
}

export interface SubtitleCue {
  id: number
  start: number
  end: number
  text: string
  speaker: string
}

export interface ProjectState {
  revision: number
  duration: number
  clips: TimelineClip[]
  cues: SubtitleCue[]
  undo: boolean
  redo: boolean
}

export interface Ack {
  type: 'ack'
  kind: string
  op_id: string | null
  ok: boolean
  revision: number
  code: string
  detail: string
  cue_ids: number[]
}

export interface PreviewResult {
  type: 'preview_result'
  seq: number
  ok: boolean
  cue_id?: number
  start?: number
  end?: number
  snapped?: number | null
  code?: string
}

/** Python -> JS. */
export type Inbound =
  | ({ type: 'state' } & ProjectState)
  | Ack
  | PreviewResult
  | { type: 'playhead'; t: number; playing: boolean }
  | { type: 'echo_request'; id: number }
  | { type: 'echo_reply'; id: number }
  | { type: 'hello'; protocol: number }
  | { type: 'request'; id: number; kind: string; params: Record<string, unknown> }
  | { type: 'error'; code: string; detail?: string }
