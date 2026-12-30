import type { ClefChange, ClefEvent, ClefReview, ClefStaffTimeline, ClefTimeline } from '../../../shared/types/clef'
// 谱号校对（C5）的纯工具函数：状态分类、规范化、人工标记、时间轴校验和修改检测。
// 这些函数不依赖 Vue / Pinia，供 store、画布、检查器和单元测试共用。

// 界面可编辑的谱号种类与大小；后端契约里出现其它值时保留原样，交给校验提示。
export const CLEF_KINDS = ['treble', 'bass', 'alto', 'tenor'] as const
export type SupportedClefKind = (typeof CLEF_KINDS)[number]
export const CLEF_SIZES = ['normal', 'small'] as const
// 低置信阈值：低于 0.70 的事件默认突出显示并等待人工确认。
export const CLEF_LOW_CONFIDENCE = 0.7
// 同一谱表上相邻生效事件的 x 间距至少为 0.8 个五线谱行距（interline）。
export const CLEF_MIN_SPACING = 0.8
// 人工编辑后提交给后端的操作者标识。
export const CLEF_OPERATOR = 'web-workbench'
export const CLEF_DEFAULT_INTERLINE = 20

export type ClefEventStatus = 'accepted' | 'pending' | 'low-confidence' | 'courtesy' | 'manual'

export function isSupportedClefKind(kind: unknown): kind is SupportedClefKind {
  return typeof kind === 'string' && (CLEF_KINDS as readonly string[]).includes(kind)
}

// 把谱号事件分成界面需要区分的五类：自动接受、待确认、低置信、courtesy 和人工。
// 优先保证“待确认 / 低置信”会被画布和检查器突出显示，courtesy 永远不算待确认。
export function clefEventStatus(event: Pick<ClefEvent, 'courtesy' | 'active' | 'confidence' | 'source'>): ClefEventStatus {
  if (event.courtesy) return 'courtesy'
  if (!event.active) return 'pending'
  if (typeof event.confidence !== 'number' || !Number.isFinite(event.confidence) || event.confidence < CLEF_LOW_CONFIDENCE) return 'low-confidence'
  if (event.source === 'manual') return 'manual'
  return 'accepted'
}

// 需要用户确认或重点查看的事件：待确认、低置信，或者仍在使用不支持谱号种类的生效事件。
export function isClefEventFlagged(event: Pick<ClefEvent, 'courtesy' | 'active' | 'confidence' | 'source' | 'kind'>): boolean {
  const status = clefEventStatus(event)
  if (status === 'pending' || status === 'low-confidence') return true
  return !event.courtesy && status === 'accepted' && !isSupportedClefKind(event.kind)
}

export function clefEventNeedsConfirmation(event: Pick<ClefEvent, 'courtesy' | 'active' | 'confidence' | 'source'>): boolean {
  const status = clefEventStatus(event)
  return status === 'pending' || status === 'low-confidence'
}

function positiveFinite(value: unknown): number | undefined {
  return typeof value === 'number' && Number.isFinite(value) && value > 0 ? value : undefined
}

function finiteNumber(value: unknown, fallback: number): number {
  return typeof value === 'number' && Number.isFinite(value) ? value : fallback
}

// 把缺失字段的谱号时间轴补全并深拷贝，旧的 manual 事件或空 bbox 不会让界面读到 undefined。
export function normalizeClefTimeline(
  timeline: ClefTimeline | null | undefined,
  fallback: { interline?: number | null } = {},
): ClefTimeline | null {
  if (!timeline) return null
  const interline = positiveFinite(timeline.interline) ?? positiveFinite(fallback.interline) ?? CLEF_DEFAULT_INTERLINE
  const staves = Array.isArray(timeline.staves) ? timeline.staves : []
  return {
    schemaVersion: finiteNumber(timeline.schemaVersion, 1),
    ruleVersion: finiteNumber(timeline.ruleVersion, 1),
    interline,
    staves: staves.map((staff, staffIndex) => normalizeClefStaff(staff, staffIndex)),
  }
}

function normalizeClefStaff(staff: ClefStaffTimeline, staffIndex: number): ClefStaffTimeline {
  const staffNumber = finiteNumber(staff.staff, staffIndex + 1)
  const events = Array.isArray(staff.events) ? staff.events : []
  return {
    system: finiteNumber(staff.system, 0),
    staff: staffNumber,
    staffInPart: finiteNumber(staff.staffInPart, 0),
    events: events.map((event, eventIndex) => normalizeClefEvent(event, staffNumber, eventIndex)),
    centerY: finiteOrNull(staff.centerY),
  }
}

function finiteOrNull(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

function normalizeClefEvent(event: ClefEvent, staff: number, index: number): ClefEvent {
  const courtesy = event.courtesy === true
  return {
    id: typeof event.id === 'string' && event.id ? event.id : `clef-${staff}-${index}`,
    x: finiteNumber(event.x, 0),
    kind: typeof event.kind === 'string' && event.kind ? event.kind : 'unknown',
    size: typeof event.size === 'string' && event.size ? event.size : 'normal',
    courtesy,
    active: typeof event.active === 'boolean' ? event.active : !courtesy,
    source: typeof event.source === 'string' && event.source ? event.source : 'engine',
    confidence: finiteNumber(event.confidence, 0),
    bbox: Array.isArray(event.bbox) ? event.bbox.map(value => finiteNumber(value, 0)) : [],
    measure: typeof event.measure === 'number' && Number.isFinite(event.measure) ? event.measure : null,
  }
}

// 谱表按 system/staff/staffInPart 排序，事件按 x 再按 id 排序，得到稳定的比较与提交形式。
export function canonicalClefTimeline(timeline: ClefTimeline | null | undefined): ClefTimeline | null {
  const normalized = normalizeClefTimeline(timeline)
  if (!normalized) return null
  const staves = normalized.staves
    .map(staff => ({
      system: staff.system,
      staff: staff.staff,
      staffInPart: staff.staffInPart,
      centerY: staff.centerY,
      events: [...staff.events].sort(compareClefEvents),
    }))
    .sort((a, b) => a.system - b.system || a.staff - b.staff || a.staffInPart - b.staffInPart)
  return {
    schemaVersion: normalized.schemaVersion,
    ruleVersion: normalized.ruleVersion,
    interline: normalized.interline,
    staves,
  }
}

function compareClefEvents(a: ClefEvent, b: ClefEvent): number {
  return a.x - b.x || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0)
}

// 深拷贝时间轴，保证草稿和服务器快照不共用对象引用。
export function cloneClefTimeline(timeline: ClefTimeline | null | undefined): ClefTimeline | null {
  return normalizeClefTimeline(timeline)
}

// 判断两份谱号时间轴是否表示同一内容（忽略谱表/事件数组顺序与对象键顺序）。
export function clefTimelinesEqual(a: ClefTimeline | null | undefined, b: ClefTimeline | null | undefined): boolean {
  return JSON.stringify(canonicalClefTimeline(a)) === JSON.stringify(canonicalClefTimeline(b))
}

export function emptyClefTimeline(interline: number): ClefTimeline {
  return { schemaVersion: 1, ruleVersion: 1, interline: positiveFinite(interline) ?? CLEF_DEFAULT_INTERLINE, staves: [] }
}

// 在时间轴里按 id 找到事件和它所属的谱表；没找到返回 null。
export function findClefEvent(
  timeline: ClefTimeline | null | undefined,
  id: string | null | undefined,
): { staff: ClefStaffTimeline; event: ClefEvent } | null {
  if (!timeline || !id) return null
  for (const staff of timeline.staves ?? []) {
    const event = (staff.events ?? []).find(item => item.id === id)
    if (event) return { staff, event }
  }
  return null
}

// 统计整页谱号事件总量和生效事件数量，用于显示最近一次修改前后摘要。
export function clefTimelineSummary(timeline: ClefTimeline | null | undefined) {
  let events = 0
  let active = 0
  let flagged = 0
  const staves = timeline?.staves ?? []
  for (const staff of staves) {
    for (const event of staff.events ?? []) {
      events += 1
      if (event.active && !event.courtesy) active += 1
      if (isClefEventFlagged(event)) flagged += 1
    }
  }
  return { staves: staves.length, events, active, flagged }
}

// 人工修改一个事件：合并补丁，保持 courtesy 与 active 的一致性，并标记为 manual / confidence=1。
// 只改 x 等字段不会自动把待确认事件变成生效事件；需要生效请调用 confirmClefEvent。
export function markClefEventManual(event: ClefEvent, patch: Partial<ClefEvent> = {}): ClefEvent {
  const next = { ...event, ...patch }
  const courtesy = next.courtesy === true
  let active = typeof next.active === 'boolean' ? next.active : !courtesy
  if (courtesy) active = false
  else if (patch.active === undefined && patch.courtesy === false && event.courtesy === true) active = true
  return { ...next, courtesy, active, source: 'manual', confidence: 1 }
}

// 确认待确认事件：让它成为生效事件（courtesy 除外），并标记为人工来源、置信度 1。
export function confirmClefEvent(event: ClefEvent): ClefEvent {
  const courtesy = event.courtesy === true
  return { ...event, courtesy, active: !courtesy, source: 'manual', confidence: 1 }
}

export interface ClefValidationIssue {
  code: 'missing-id' | 'duplicate-id' | 'duplicate-x' | 'invalid-x' | 'x-out-of-page' | 'unsupported-kind' | 'invalid-size' | 'courtesy-active' | 'active-spacing' | 'invalid-confidence'
  eventId?: string
  otherEventId?: string
  staff?: number
  kind?: string
  x?: number
  limit?: number
}

export interface ClefValidationResult {
  valid: boolean
  issues: ClefValidationIssue[]
}

// 校验谱号时间轴：事件 id 唯一、x 有限且在页面内、courtesy 必须 inactive、种类和大小受支持，
// 同谱表不能有两个事件落在相同 x；不同种类的生效事件间距至少为 0.8 * interline。
// 与后端 ClefTimeline.Validate 保持一致，自动遗留的不支持事件也需修正或删除后才能保存。
export function validateClefTimeline(
  timeline: ClefTimeline | null | undefined,
  page: { width?: number | null; interline?: number | null } = {},
): ClefValidationResult {
  const issues: ClefValidationIssue[] = []
  if (!timeline) return { valid: true, issues }
  const interline = positiveFinite(timeline.interline) ?? positiveFinite(page.interline) ?? CLEF_DEFAULT_INTERLINE
  const width = positiveFinite(page.width) ?? null
  const seenIds = new Set<string>()
  const staves = Array.isArray(timeline.staves) ? timeline.staves : []
  for (const staffEntry of staves) {
    const staff = finiteNumber(staffEntry.staff, 0)
    const events = Array.isArray(staffEntry.events) ? staffEntry.events : []
    for (const event of events) {
      const base = { eventId: event.id, staff, kind: event.kind, x: event.x }
      if (typeof event.id !== 'string' || !event.id) issues.push({ ...base, code: 'missing-id' })
      else if (seenIds.has(event.id)) issues.push({ ...base, code: 'duplicate-id' })
      else seenIds.add(event.id)
      if (typeof event.x !== 'number' || !Number.isFinite(event.x)) issues.push({ ...base, code: 'invalid-x' })
      else if (width !== null && (event.x < 0 || event.x >= width)) issues.push({ ...base, code: 'x-out-of-page', limit: width })
      if (event.courtesy && event.active) issues.push({ ...base, code: 'courtesy-active' })
      if (typeof event.confidence !== 'number' || !Number.isFinite(event.confidence)) issues.push({ ...base, code: 'invalid-confidence' })
      if (!isSupportedClefKind(event.kind)) issues.push({ ...base, code: 'unsupported-kind' })
      if (event.size !== 'normal' && event.size !== 'small') issues.push({ ...base, code: 'invalid-size' })
    }
    const positioned = events
      .filter(event => typeof event.x === 'number' && Number.isFinite(event.x))
      .slice()
      .sort(compareClefEvents)
    for (let index = 1; index < positioned.length; index++) {
      const previous = positioned[index - 1]!
      const current = positioned[index]!
      if (Math.abs(current.x - previous.x) <= 1e-9) {
        issues.push({ code: 'duplicate-x', eventId: current.id, otherEventId: previous.id, staff, kind: current.kind, x: current.x })
      }
    }
    const active = positioned.filter(event => event.active && !event.courtesy)
    const minimum = CLEF_MIN_SPACING * interline
    for (let index = 1; index < active.length; index++) {
      const previous = active[index - 1]!
      const current = active[index]!
      // 后端只把间距内不同种类的生效事件视为冲突；同种类重复事件允许存在。
      if (current.x - previous.x < minimum - 1e-9 && current.kind !== previous.kind) {
        issues.push({ code: 'active-spacing', eventId: current.id, otherEventId: previous.id, staff, kind: current.kind, x: current.x, limit: minimum })
      }
    }
  }
  return { valid: issues.length === 0, issues }
}

// 从修订快照（可能来自旧后端，缺少谱号字段）读取谱号时间轴；只保留需要的字段并做一次规范化。
export function scoreClefTimeline(score: { width: number; interline?: number; clefTimeline?: ClefTimeline | null }): ClefTimeline | null {
  return normalizeClefTimeline(score.clefTimeline ?? null, { interline: score.interline })
}

export function scoreClefReview(score: { width: number; clefReview?: ClefReview | null }): ClefReview | null {
  return score.clefReview ?? null
}

export function scoreClefChange(score: { width: number; clefChange?: ClefChange | null }): ClefChange | null {
  return score.clefChange ?? null
}