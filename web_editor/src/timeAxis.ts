const STEPS = [0.04, 0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600]

/** Largest tick step whose labels still get ``minLabelPx`` pixels. */
export function chooseTickStep(pxPerSec: number, minLabelPx = 76): number {
  for (const step of STEPS) {
    if (step * pxPerSec >= minLabelPx) return step
  }
  return STEPS[STEPS.length - 1] as number
}

export function formatTick(sec: number, step: number): string {
  const minutes = Math.floor(sec / 60)
  const rest = sec - minutes * 60
  if (step < 0.1) return `${minutes}:${rest.toFixed(2).padStart(5, '0')}`
  if (step < 1) return `${minutes}:${rest.toFixed(1).padStart(4, '0')}`
  return `${minutes}:${String(Math.round(rest)).padStart(2, '0')}`
}

export function formatClock(sec: number): string {
  const ms = Math.max(0, Math.round(sec * 1000))
  const hours = Math.floor(ms / 3_600_000)
  const minutes = Math.floor((ms % 3_600_000) / 60_000)
  const seconds = Math.floor((ms % 60_000) / 1000)
  return `${hours}:${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}.${String(ms % 1000).padStart(3, '0')}`
}
