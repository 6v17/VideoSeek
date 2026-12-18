// Qt ships this client next to QWebChannel; the page loads it same-origin.
declare class QWebChannel {
  constructor(transport: unknown, ready: (channel: { objects: Record<string, unknown> }) => void)
}

declare const qt: { webChannelTransport: unknown } | undefined
