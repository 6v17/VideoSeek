import type { Inbound } from './types'

interface RemoteBridge {
  post_message: (raw: string) => void
  message_ready: { connect: (callback: (raw: string) => void) => void }
}

export type InboundHandler = (message: Inbound, parseMs: number) => void

let remote: RemoteBridge | null = null
const handlers = new Set<InboundHandler>()

export function onBridgeMessage(handler: InboundHandler): () => void {
  handlers.add(handler)
  return () => {
    handlers.delete(handler)
  }
}

/** Connect to the Python ``bridge`` object injected by QWebChannel. */
export function connectBridge(onStatus: (status: 'connected' | 'no-transport') => void): void {
  if (typeof qt === 'undefined' || !qt?.webChannelTransport || typeof QWebChannel === 'undefined') {
    onStatus('no-transport')
    return
  }
  new QWebChannel(qt.webChannelTransport, (channel) => {
    const bridge = channel.objects.bridge as RemoteBridge
    bridge.message_ready.connect((raw: string) => {
      const started = performance.now()
      let message: Inbound
      try {
        message = JSON.parse(raw) as Inbound
      } catch {
        console.error('bridge sent malformed JSON', raw.slice(0, 200))
        return
      }
      const parseMs = performance.now() - started
      for (const handler of handlers) handler(message, parseMs)
    })
    remote = bridge
    send({ type: 'ready' })
    onStatus('connected')
  })
}

export function send(message: object): void {
  remote?.post_message(JSON.stringify(message))
}

/** Answer a request that Python started (used by the self-test harness). */
export function reply(id: number, ok: boolean, result: unknown = null, error = ''): void {
  send({ type: 'reply', id, ok, result, error })
}
