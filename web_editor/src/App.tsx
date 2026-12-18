import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { KeyboardEvent as ReactKeyboardEvent } from 'react'
import { connectBridge, onBridgeMessage, reply, send } from './bridge'
import { playheadArrivals, stateApply } from './measure'
import { createRuntime } from './runtime'
import type { CueDrag, Runtime } from './runtime'
import { runSelfTest } from './selftest'
import { getTimelineApi, MIN_CUE_SEC, TimelineCanvas } from './TimelineCanvas'
import type { TimelineCallbacks } from './TimelineCanvas'
import { formatClock } from './timeAxis'
import type { Ack, Inbound, ProjectState } from './types'

// A dragged edge this many pixels from an anchor snaps to it.
const SNAP_PX = 6

export default function App() {
  const runtimeRef = useRef<Runtime | null>(null)
  if (runtimeRef.current === null) runtimeRef.current = createRuntime()
  const rt = runtimeRef.current

  const [project, setProject] = useState<ProjectState | null>(null)
  const [selectedId, setSelectedState] = useState<number | null>(null)
  const [playing, setPlaying] = useState(false)
  const [status, setStatus] = useState('connecting')
  const [notice, setNotice] = useState('')
  const timeRef = useRef<HTMLSpanElement>(null)
  const textRef = useRef<HTMLTextAreaElement>(null)
  const focusEditor = useRef(false)
  const nextOp = useRef(1)
  const pendingAcks = useRef(new Map<string, (ack: Ack) => void>())

  const selected = useMemo(() => project?.cues.find((cue) => cue.id === selectedId) ?? null, [project, selectedId])

  const setSelected = useCallback(
    (id: number | null) => {
      rt.selectedId = id
      setSelectedState(id)
      getTimelineApi()?.draw()
    },
    [rt],
  )

  /** Send one editing operation and resolve when Python acknowledges that op id. */
  const trackOp = useCallback((emit: (opId: string) => void): Promise<Ack> => {
    return new Promise((resolve) => {
      const opId = `op${nextOp.current++}`
      pendingAcks.current.set(opId, resolve)
      emit(opId)
    })
  }, [])

  const commit = useCallback(
    (kind: string, payload: Record<string, unknown> = {}): Promise<Ack> =>
      trackOp((opId) => send({ type: 'commit', op_id: opId, base_revision: rt.revision, kind, ...payload })),
    [rt, trackOp],
  )

  const history = useCallback(
    (kind: 'undo' | 'redo'): Promise<Ack> => trackOp((opId) => send({ type: kind, op_id: opId })),
    [trackOp],
  )

  const togglePlay = useCallback(() => send({ type: 'set_playing', playing: !rt.playing }), [rt])

  const previewAnchors = useCallback(
    (drag: CueDrag): number[] => {
      const project = rt.project
      const zoom = getTimelineApi()?.getZoom() ?? 1
      if (!project) return []
      const window = 24 / zoom
      const near = (value: number): boolean => Math.abs(value - drag.start) <= window || Math.abs(value - drag.end) <= window
      const anchors = [rt.playhead]
      for (const clip of project.clips) {
        if (near(clip.tl_in)) anchors.push(clip.tl_in)
        if (near(clip.tl_out)) anchors.push(clip.tl_out)
      }
      for (const cue of project.cues) {
        if (cue.id === drag.cueId) continue
        if (near(cue.start)) anchors.push(cue.start)
        if (near(cue.end)) anchors.push(cue.end)
      }
      return anchors
    },
    [rt],
  )

  /** At most one preview is in flight; a new one goes out as soon as the last is answered. */
  const sendPreview = useCallback(() => {
    const drag = rt.drag
    if (!drag || drag.kind === 'scrub' || drag.inFlight || drag.sentSeq >= drag.seq) return
    drag.inFlight = true
    drag.sentSeq = drag.seq
    const zoom = getTimelineApi()?.getZoom() ?? 1
    send({
      type: 'preview',
      seq: drag.seq,
      cue_id: drag.cueId,
      start: drag.start,
      end: drag.end,
      snap_sec: SNAP_PX / zoom,
      anchors: previewAnchors(drag),
    })
  }, [previewAnchors, rt])

  useEffect(() => {
    if (focusEditor.current) {
      focusEditor.current = false
      textRef.current?.focus()
      textRef.current?.select()
    }
  }, [selectedId])

  // Runs after React committed a state message: time from message to applied state.
  useEffect(() => {
    if (stateApply.armed && stateApply.startedAt > 0) {
      stateApply.apply.push(performance.now() - stateApply.startedAt)
      stateApply.startedAt = 0
    }
  }, [project])

  const onMessage = useCallback(
    (message: Inbound, parseMs: number) => {
      switch (message.type) {
        case 'state': {
          if (stateApply.armed) {
            stateApply.parse.push(parseMs)
            stateApply.startedAt = performance.now()
          }
          rt.project = message
          rt.revision = message.revision
          setProject({
            revision: message.revision,
            duration: message.duration,
            clips: message.clips,
            cues: message.cues,
            undo: message.undo,
            redo: message.redo,
          })
          setStatus(`revision ${message.revision} · ${message.cues.length} 条字幕`)
          getTimelineApi()?.draw()
          break
        }
        case 'ack': {
          const resolve = message.op_id ? pendingAcks.current.get(message.op_id) : undefined
          if (message.op_id) pendingAcks.current.delete(message.op_id)
          // The ack names the new revision. Take it here: the full state that
          // follows is a separate message, so a quick next edit must not quote
          // the old revision or Python rejects it as stale.
          if (message.ok && message.revision > rt.revision) rt.revision = message.revision
          setNotice(message.ok ? '' : `${message.kind} 被拒绝：${message.code}`)
          resolve?.(message)
          break
        }
        case 'preview_result': {
          const drag = rt.drag
          if (drag && drag.kind !== 'scrub' && drag.cueId === message.cue_id) {
            drag.inFlight = false
            if (message.ok && message.seq >= drag.seq) {
              drag.start = message.start ?? drag.start
              drag.end = message.end ?? drag.end
              drag.guide = message.snapped ?? null
            }
            sendPreview()
          }
          getTimelineApi()?.draw()
          break
        }
        case 'playhead': {
          const arrivedAt = performance.now()
          rt.playhead = message.t
          if (rt.playing !== message.playing) {
            rt.playing = message.playing
            setPlaying(message.playing)
          }
          if (timeRef.current) {
            timeRef.current.textContent = `${formatClock(message.t)} / ${formatClock(rt.project?.duration ?? 0)}`
          }
          getTimelineApi()?.draw()
          if (playheadArrivals.armed) {
            playheadArrivals.at.push(arrivedAt)
            playheadArrivals.t.push(message.t)
            playheadArrivals.work.push(performance.now() - arrivedAt)
          }
          break
        }
        case 'echo_request':
          send({ type: 'echo', id: message.id })
          break
        case 'request':
          void runSelfTest(message, { rt, send, commit, history, select: setSelected }).then(
            (result) => reply(message.id, true, result),
            (error: unknown) => reply(message.id, false, null, String(error)),
          )
          break
        case 'error':
          setNotice(`bridge error: ${message.code}`)
          break
        case 'hello':
        case 'echo_reply':
          break
      }
    },
    [commit, history, rt, sendPreview, setSelected],
  )

  const connected = useRef(false)
  useEffect(() => {
    if (connected.current) return
    connected.current = true
    connectBridge((next) => setStatus(next === 'connected' ? 'waiting for state' : 'no Qt WebChannel transport'))
    return () => {
      connected.current = false
    }
  }, [])

  useEffect(() => onBridgeMessage(onMessage), [onMessage])

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null
      if (target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA')) return
      const command = event.ctrlKey || event.metaKey
      if (event.code === 'Space') {
        event.preventDefault()
        togglePlay()
      } else if (command && !event.shiftKey && event.code === 'KeyZ') {
        event.preventDefault()
        void history('undo')
      } else if (command && (event.code === 'KeyY' || (event.shiftKey && event.code === 'KeyZ'))) {
        event.preventDefault()
        void history('redo')
      } else if ((event.code === 'Delete' || event.code === 'Backspace') && rt.selectedId !== null) {
        event.preventDefault()
        void commit('delete', { cue_ids: [rt.selectedId] })
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [commit, history, rt, togglePlay])

  const callbacks = useMemo<TimelineCallbacks>(
    () => ({
      onSeek: (t) => send({ type: 'seek', t }),
      onSelect: (id) => setSelected(id),
      onEdit: (id) => {
        setSelected(id)
        focusEditor.current = true
      },
      onPreview: () => sendPreview(),
      onCommitRange: (cueId, start, end) => {
        void commit('set_range', { cue_id: cueId, start, end })
      },
      onAction: () => togglePlay(),
    }),
    [commit, sendPreview, setSelected, togglePlay],
  )

  const zoomBy = (factor: number) => {
    const api = getTimelineApi()
    if (!api) return
    api.setZoom(api.getZoom() * factor)
    api.draw()
  }

  const commitRange = (cueId: number, start: number, end: number) => {
    if (Number.isFinite(start) && Number.isFinite(end)) void commit('set_range', { cue_id: cueId, start, end })
  }

  const blurOnEnter = (event: ReactKeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'Enter') event.currentTarget.blur()
  }

  const splitAtPlayhead = () => {
    if (!selected) return
    const at = rt.playhead
    if (at <= selected.start + MIN_CUE_SEC || at >= selected.end - MIN_CUE_SEC) {
      setNotice('播放头不在当前字幕内，无法分割')
      return
    }
    const ratio = (at - selected.start) / (selected.end - selected.start)
    void commit('split', { cue_id: selected.id, at, text_index: Math.round(selected.text.length * ratio) })
  }

  return (
    <div className="app">
      <header className="toolbar">
        <button className="icon" onClick={togglePlay} title="播放 / 暂停（空格）">
          {playing ? '⏸' : '▶'}
        </button>
        <button onClick={() => void history('undo')} disabled={!project?.undo} title="撤销（Ctrl+Z）">
          ↶ 撤销
        </button>
        <button onClick={() => void history('redo')} disabled={!project?.redo} title="重做（Ctrl+Shift+Z）">
          ↷ 重做
        </button>
        <span className="sep" />
        <button onClick={() => zoomBy(1 / 1.5)} title="缩小">
          －
        </button>
        <button
          onClick={() => {
            getTimelineApi()?.zoomToFit()
            getTimelineApi()?.draw()
          }}
        >
          适应宽度
        </button>
        <button onClick={() => zoomBy(1.5)} title="放大">
          ＋
        </button>
        <span className="time" ref={timeRef}>
          0:00:00.000
        </span>
        <span className="status">{status}</span>
        {notice && <span className="notice">{notice}</span>}
      </header>
      <div className="body">
        <div className="canvas-wrap">
          <TimelineCanvas project={project} rt={rt} callbacks={callbacks} />
        </div>
        <aside className="side">
          <div className="side-title">字幕</div>
          {selected ? (
            <>
              <label className="field">
                <span>开始</span>
                <input
                  key={`${selected.id}:s:${selected.start}`}
                  type="number"
                  step={0.01}
                  min={0}
                  max={project?.duration ?? 0}
                  defaultValue={selected.start.toFixed(3)}
                  onBlur={(event) => commitRange(selected.id, Number(event.currentTarget.value), selected.end)}
                  onKeyDown={blurOnEnter}
                />
              </label>
              <label className="field">
                <span>结束</span>
                <input
                  key={`${selected.id}:e:${selected.end}`}
                  type="number"
                  step={0.01}
                  min={0}
                  max={project?.duration ?? 0}
                  defaultValue={selected.end.toFixed(3)}
                  onBlur={(event) => commitRange(selected.id, selected.start, Number(event.currentTarget.value))}
                  onKeyDown={blurOnEnter}
                />
              </label>
              <label className="field">
                <span>说话人</span>
                <input
                  key={`${selected.id}:p:${selected.speaker}`}
                  type="text"
                  defaultValue={selected.speaker}
                  onBlur={(event) => {
                    if (event.currentTarget.value !== selected.speaker) {
                      void commit('set_speaker', { cue_id: selected.id, speaker: event.currentTarget.value })
                    }
                  }}
                  onKeyDown={blurOnEnter}
                />
              </label>
              <textarea
                key={`t${selected.id}`}
                ref={textRef}
                rows={5}
                defaultValue={selected.text}
                placeholder="字幕文字"
                onBlur={(event) => {
                  if (event.currentTarget.value !== selected.text) {
                    void commit('set_text', { cue_id: selected.id, text: event.currentTarget.value })
                  }
                }}
              />
              <div className="row">
                <button onClick={splitAtPlayhead}>在播放头处分割</button>
                <button className="danger" onClick={() => void commit('delete', { cue_ids: [selected.id] })}>
                  删除
                </button>
              </div>
            </>
          ) : (
            <p className="hint">点击字幕块选中；拖动移动，拖边缘伸缩；双击改字。</p>
          )}
        </aside>
      </div>
      <footer className="help">
        滚轮：水平滚动 · Ctrl+滚轮：缩放 · 标尺拖动：走带 · Delete：删除 · 空格：播放 · Ctrl+Z / Ctrl+Shift+Z：撤销重做
      </footer>
    </div>
  )
}
