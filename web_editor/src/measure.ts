/** Samplers shared by App (which sees the messages) and the self-test driver. */

export const stateApply = {
  armed: false,
  startedAt: 0,
  parse: [] as number[],
  apply: [] as number[],
}

export const playheadArrivals = {
  armed: false,
  at: [] as number[],
  t: [] as number[],
  work: [] as number[],
}
