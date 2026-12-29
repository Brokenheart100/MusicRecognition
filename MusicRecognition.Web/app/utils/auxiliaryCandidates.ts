import type { Pitch } from '~~/shared/types/score'

// Copisteria 辅助漏音扫描候选：由 notes-1.json 的结构化 warning 解析而来。
// 只做解析/筛选与音高文案，不写草稿；补录由工作台复用现有手工补录流程。
export type AuxiliaryCandidate = {
  id: string; x: number; y: number; measure: number; staff: number; staffInPart: number; system: number; part: number; voice: number; pitch: Pitch
  // 新扫描产物带 Copisteria 置信度；旧版 warning 没有这两个字段，仍按低置信候选展示。
  confidence?: number; staffPositionConfidence?: number
}

const PITCH_STEPS = ['C', 'D', 'E', 'F', 'G', 'A', 'B'] as const

export function parseAuxiliaryCandidate(warning: string): AuxiliaryCandidate | null {
  if (!warning.startsWith('auxiliary-note:')) return null
  const fields: Record<string, string> = {}
  for (const part of warning.slice('auxiliary-note:'.length).split(';')) {
    const [key, value] = part.split('=')
    if (key && value !== undefined) fields[key] = value
  }
  const numericKeys = ['x', 'y', 'measure', 'staff', 'staffInPart', 'system', 'part', 'voice', 'alter', 'octave'] as const
  const parsed = Object.fromEntries(numericKeys.map(key => [key, Number(fields[key])])) as Record<typeof numericKeys[number], number>
  if (!fields.id || Object.values(parsed).some(value => !Number.isFinite(value))) return null
  if (!PITCH_STEPS.includes((fields.step ?? '') as typeof PITCH_STEPS[number])) return null
  if (!Number.isInteger(parsed.measure) || parsed.measure < 1 || !Number.isInteger(parsed.staff) || parsed.staff < 1) return null
  const candidate: AuxiliaryCandidate = {
    id: fields.id, x: parsed.x, y: parsed.y, measure: parsed.measure, staff: parsed.staff, staffInPart: parsed.staffInPart,
    system: parsed.system, part: parsed.part, voice: parsed.voice,
    pitch: { step: fields.step as Pitch['step'], alter: parsed.alter, octave: parsed.octave },
  }
  const probability = (raw: string | undefined) => {
    if (raw === undefined || raw === '') return undefined
    const value = Number(raw)
    return Number.isFinite(value) && value >= 0 && value <= 1 ? value : undefined
  }
  const confidence = probability(fields.confidence)
  const staffPositionConfidence = probability(fields.staffPositionConfidence)
  if (confidence !== undefined) candidate.confidence = confidence
  if (staffPositionConfidence !== undefined) candidate.staffPositionConfidence = staffPositionConfidence
  return candidate
}

export function pitchText(pitch: Pitch) {
  const accidental = pitch.alter > 0 ? '♯'.repeat(pitch.alter) : '♭'.repeat(-pitch.alter)
  return `${pitch.step}${accidental}${pitch.octave}`
}

// 把检查器里的候选清单滚到视野中央：候选位于检查器较下方，页头入口/识别提示需要把用户直接带到这里。
export function scrollToAuxiliaryCandidates() {
  if (typeof document === 'undefined') return
  window.setTimeout(() => {
    const details = document.querySelector('details.auxiliary-notes')
    if (!details) return
    // 视口不够高时整张校对卡片放不下（例如 1024×768）：优先把候选清单滚到可见位置，不让列表被视口下沿截断。
    const viewport = details.closest('.inspector-content')
    const fits = viewport ? details.getBoundingClientRect().height <= viewport.clientHeight + 1 : false
    const target = fits ? details : details.querySelector('.auxiliary-candidate-scroll') ?? details
    target.scrollIntoView({ behavior: 'smooth', block: 'center' })
    // 检查器从 display:none 打开时滚动区才参与布局；补发一次 scroll，让 UScrollArea 重新计算上下渐隐遮罩。
    details.querySelector('.auxiliary-candidate-scroll-area')?.dispatchEvent(new Event('scroll'))
  }, 120)
}

// 仍在等待确认的候选：忽略本次会话已忽略的；已有手工音符覆盖同一位置的候选视为已处理。
export function filterAuxiliaryCandidates(warnings: string[], manualCenters: { x: number; y: number }[], tolerance: number, ignored: string[]): AuxiliaryCandidate[] {
  const ignoredIds = new Set(ignored)
  return warnings
    .flatMap(warning => { const candidate = parseAuxiliaryCandidate(warning); return candidate ? [candidate] : [] })
    .filter(candidate => !ignoredIds.has(candidate.id) && !manualCenters.some(point => Math.hypot(point.x - candidate.x, point.y - candidate.y) <= tolerance))
}