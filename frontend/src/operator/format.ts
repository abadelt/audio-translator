/** Formatting and small decisions of the Operator view (PROJ-5), kept pure for tests. */

export const LANGUAGE_NAMES: Record<string, string> = {
  de: 'German',
  en: 'English',
  fr: 'French',
  nl: 'Dutch',
}

export function languageName(code: string | null | undefined): string {
  if (!code) return '–'
  return LANGUAGE_NAMES[code] ?? code.toUpperCase()
}

/** 0:42, 12:05, 1:02:03 */
export function duration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) return '–'
  const s = Math.max(0, Math.floor(seconds))
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  const sec = String(s % 60).padStart(2, '0')
  return h > 0 ? `${h}:${String(m).padStart(2, '0')}:${sec}` : `${m}:${sec}`
}

/** Seconds with one decimal; "–" when there is no value yet (EC-12). */
export function seconds(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '–'
  return `${value.toFixed(1)} s`
}

/** Lag up to 3 s normal, above 3 s a warning, above 5 s critical (AK-40); text, not only color. */
export function lagLabel(level: string | null | undefined): string {
  if (level === 'critical') return 'Critical (over 5 s)'
  if (level === 'warning') return 'Warning (over 3 s)'
  if (level === 'normal') return 'On target (up to 3 s)'
  return 'No Segment spoken yet'
}

export function dbfs(value: number | null | undefined): string {
  if (value === null || value === undefined) return '–'
  return `${value.toFixed(0)} dBFS`
}

/** Position of a level on the meter, 0..1 (−60 dBFS .. 0 dBFS). */
export function meterFraction(value: number | null | undefined): number {
  if (value === null || value === undefined) return 0
  return Math.min(1, Math.max(0, (value + 60) / 60))
}

/** The state counts as stale (connection lost) after this long without an answer (AK-43). */
export const STALE_MS = 5000

export function isStale(lastOk: number, now: number): boolean {
  return now - lastOk >= STALE_MS
}

/** Points of the Lag sparkline in a w×h box; time on x (window), Lag on y (0..max(6, peak)). */
export function sparkPoints(
  history: [number, number][],
  end: number,
  window: number,
  w: number,
  h: number,
): { points: string; max: number } {
  if (history.length === 0) return { points: '', max: 6 }
  const max = Math.max(6, ...history.map(([, lag]) => lag))
  const start = end - window
  const pts = history.map(([t, lag]) => {
    const x = ((t - start) / window) * w
    const y = h - (lag / max) * h
    return `${Math.max(0, Math.min(w, x)).toFixed(1)},${Math.max(0, Math.min(h, y)).toFixed(1)}`
  })
  return { points: pts.join(' '), max }
}

/** Euro amount for the cost tile (PROJ-6): €0.0123 below 1 €, else €4.20. */
export function euro(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '–'
  if (Math.abs(value) < 1) return `€${value.toFixed(value === 0 ? 2 : 4)}`
  return `€${value.toFixed(2)}`
}

/** Amount of "Continue for another €10": the cap from the config, without needless zeros. */
export function euroStep(value: number): string {
  if (Number.isInteger(value)) return `€${value}`
  return Math.abs(value) < 1 ? euro(value) : `€${value.toFixed(2)}`
}

/** Text of the cost state (AK-28, AK-29): never only a color. */
export function costLabel(level: string | null | undefined): string {
  if (level === 'reached') return 'Budget cap reached'
  if (level === 'warning') return '80 % of the budget cap reached'
  return 'Within budget'
}

/** Share of the cap for the bar, 0..1. */
export function costFraction(total: number, cap: number): number {
  if (!(cap > 0)) return 0
  return Math.min(1, Math.max(0, total / cap))
}

export const STAGE_TITLES: Record<string, string> = {
  vad: 'VAD',
  recognition: 'Recognition',
  translation: 'Translation',
  synthesis: 'Speech synthesis',
}
