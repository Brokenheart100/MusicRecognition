import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { ClefEvent, ClefTimeline } from '../../shared/types/clef'
import { canonicalClefTimeline, clefEventNeedsConfirmation, clefEventStatus, clefTimelinesEqual, confirmClefEvent, isClefEventFlagged, markClefEventManual, normalizeClefTimeline, validateClefTimeline } from '../../app/utils/score/clef'
import { clefTimelineChanged, draftFingerprint, normalizeDraft, revisionBaseline, revisionPayload, emptyDraft } from '../../app/utils/score/draft'

function event(overrides: Partial<ClefEvent> = {}): ClefEvent {
  return { id: 'e1', x: 100, kind: 'treble', size: 'normal', courtesy: false, active: true, source: 'engine', confidence: 0.9, bbox: [80, 40, 40, 80], measure: null, ...overrides }
}

function timeline(events: ClefEvent[], overrides: Partial<ClefTimeline> = {}): ClefTimeline {
  return { schemaVersion: 1, ruleVersion: 1, interline: 20, staves: [{ system: 1, staff: 1, staffInPart: 1, centerY: 80, events }], ...overrides }
}

test('clefEventStatus classifies accepted, pending, low-confidence, courtesy and manual events', () => {
  assert.equal(clefEventStatus(event()), 'accepted')
  assert.equal(clefEventStatus(event({ active: false })), 'pending')
  assert.equal(clefEventStatus(event({ confidence: 0.69 })), 'low-confidence')
  assert.equal(clefEventStatus(event({ courtesy: true, active: false, confidence: 0.2 })), 'courtesy')
  assert.equal(clefEventStatus(event({ source: 'manual', confidence: 1 })), 'manual')
  assert.equal(isClefEventFlagged(event({ active: false })), true)
  assert.equal(isClefEventFlagged(event({ confidence: 0.69 })), true)
  assert.equal(isClefEventFlagged(event({ courtesy: true, active: false })), false)
  // 生效事件使用不支持的谱号种类时也需要复核。
  assert.equal(isClefEventFlagged(event({ kind: 'unknown', confidence: 0.95 })), true)
  assert.equal(clefEventNeedsConfirmation(event({ active: false })), true)
  assert.equal(clefEventNeedsConfirmation(event({ confidence: 0.69 })), true)
  assert.equal(clefEventNeedsConfirmation(event({ source: 'manual', confidence: 1 })), false)
})

test('normalizeClefTimeline fills missing fields, keeps empty bbox and derives stable ids', () => {
  const normalized = normalizeClefTimeline({
    schemaVersion: 1, ruleVersion: 1, interline: 0,
    staves: [{ system: 1, staff: 2, staffInPart: 1, events: [{ id: '', x: 50, kind: 'treble', size: 'normal', courtesy: true, source: 'engine', confidence: 0.5, bbox: [] }] }],
  } as unknown as ClefTimeline, { interline: 18 })
  assert.equal(normalized?.interline, 18)
  const normalizedEvent = normalized?.staves[0]?.events[0]
  assert.equal(normalizedEvent?.id, 'clef-2-0')
  assert.equal(normalizedEvent?.active, false)
  assert.deepEqual(normalizedEvent?.bbox, [])
  assert.equal(normalizedEvent?.measure, null)
  assert.equal(normalizeClefTimeline(null), null)
  assert.equal(normalizeClefTimeline(undefined), null)
})

test('canonicalClefTimeline sorts staves and events and equality ignores ordering', () => {
  const first = timeline([event({ id: 'b', x: 200 }), event({ id: 'a', x: 100 })])
  const second: ClefTimeline = {
    schemaVersion: 1, ruleVersion: 1, interline: 20,
    staves: [
      { system: 2, staff: 2, staffInPart: 2, centerY: null, events: [event({ id: 'c', x: 50, kind: 'bass' })] },
      { system: 1, staff: 1, staffInPart: 1, centerY: 80, events: [event({ id: 'a', x: 100 }), event({ id: 'b', x: 200 })] },
    ],
  }
  const reordered: ClefTimeline = {
    schemaVersion: 1, ruleVersion: 1, interline: 20,
    staves: [second.staves[0]!, second.staves[1]!].slice().reverse(),
  }
  const canonical = canonicalClefTimeline(second)
  assert.deepEqual(canonical?.staves.map(staff => staff.staff), [1, 2])
  assert.deepEqual(canonical?.staves[0]?.events.map(item => item.id), ['a', 'b'])
  assert.deepEqual(canonicalClefTimeline(first)?.staves[0]?.events.map(item => item.id), ['a', 'b'])
  assert.equal(clefTimelinesEqual(second, reordered), true)
  assert.equal(clefTimelinesEqual(second, first), false)
  assert.equal(clefTimelinesEqual(null, null), true)
})

test('markClefEventManual and confirmClefEvent set manual source and confidence 1', () => {
  const pending = event({ id: 'p', active: false, confidence: 0.4, kind: 'unknown' })
  const moved = markClefEventManual(pending, { x: 150 })
  assert.equal(moved.x, 150)
  assert.equal(moved.source, 'manual')
  assert.equal(moved.confidence, 1)
  // 只修改坐标不会自动确认待确认事件。
  assert.equal(moved.active, false)
  assert.equal(moved.kind, 'unknown')
  const courtesy = markClefEventManual(event({ courtesy: true, active: true }), { courtesy: true })
  assert.equal(courtesy.courtesy, true)
  assert.equal(courtesy.active, false)
  assert.equal(courtesy.source, 'manual')
  const restored = markClefEventManual(event({ courtesy: true, active: false }), { courtesy: false })
  assert.equal(restored.courtesy, false)
  assert.equal(restored.active, true)
  const confirmed = confirmClefEvent(pending)
  assert.equal(confirmed.active, true)
  assert.equal(confirmed.source, 'manual')
  assert.equal(confirmed.confidence, 1)
  // courtesy 事件确认后仍保持 inactive。
  assert.equal(confirmClefEvent(event({ courtesy: true, active: false })).active, false)
})

test('validateClefTimeline checks spacing, kinds, page bounds, courtesy and ids', () => {
  const ok = validateClefTimeline(timeline([event({ id: 'a', x: 100 }), event({ id: 'b', x: 116 })]), { width: 600 })
  assert.equal(ok.valid, true)
  assert.deepEqual(ok.issues, [])
  // 同种类近邻不算冲突；不同种类生效事件间距小于 0.8 * interline 时才报错（与后端一致）。
  const sameKindClose = validateClefTimeline(timeline([event({ id: 'a', x: 100 }), event({ id: 'b', x: 115.9 })]), { width: 600 })
  assert.equal(sameKindClose.valid, true)
  const close = validateClefTimeline(timeline([event({ id: 'a', x: 100 }), event({ id: 'b', x: 115.9, kind: 'bass' })]), { width: 600 })
  assert.equal(close.valid, false)
  assert.ok(close.issues.some(issue => issue.code === 'active-spacing'))
  const sortedClose = validateClefTimeline(timeline([event({ id: 'b', x: 130 }), event({ id: 'a', x: 100 }), event({ id: 'c', x: 110, kind: 'bass' })]), { width: 600 })
  assert.ok(sortedClose.issues.some(issue => issue.code === 'active-spacing'))
  const outOfPage = validateClefTimeline(timeline([event({ id: 'a', x: 700 })]), { width: 600 })
  assert.ok(outOfPage.issues.some(issue => issue.code === 'x-out-of-page'))
  const edge = validateClefTimeline(timeline([event({ id: 'a', x: 600 })]), { width: 600 })
  assert.ok(edge.issues.some(issue => issue.code === 'x-out-of-page'))
  const negative = validateClefTimeline(timeline([event({ id: 'a', x: -1 })]), { width: 600 })
  assert.ok(negative.issues.some(issue => issue.code === 'x-out-of-page'))
  const unsupported = validateClefTimeline(timeline([event({ id: 'a', kind: 'unknown' })]), { width: 600 })
  assert.ok(unsupported.issues.some(issue => issue.code === 'unsupported-kind'))
  const courtesyActive = validateClefTimeline(timeline([event({ id: 'a', courtesy: true, active: true })]), { width: 600 })
  assert.ok(courtesyActive.issues.some(issue => issue.code === 'courtesy-active'))
  const duplicate = validateClefTimeline(timeline([event({ id: 'a', x: 100 }), event({ id: 'a', x: 200 })]), { width: 600 })
  assert.ok(duplicate.issues.some(issue => issue.code === 'duplicate-id'))
  const sameX = validateClefTimeline(timeline([event({ id: 'a', x: 100 }), event({ id: 'b', x: 100 })]), { width: 600 })
  assert.ok(sameX.issues.some(issue => issue.code === 'duplicate-x'))
  const nonFinite = validateClefTimeline(timeline([event({ id: 'a', x: Number.NaN })]), { width: 600 })
  assert.ok(nonFinite.issues.some(issue => issue.code === 'invalid-x'))
  // 后端校验整份时间轴，因此遗留的未知种类（包括待确认事件）也必须在保存前修正或删除。
  const pending = validateClefTimeline(timeline([event({ id: 'p', active: false, kind: 'unknown', confidence: 0.4 })]), { width: 600 })
  assert.ok(pending.issues.some(issue => issue.code === 'unsupported-kind'))
  const manualPending = validateClefTimeline(timeline([event({ id: 'p', active: false, kind: 'unknown', source: 'manual', confidence: 1 })]), { width: 600 })
  assert.ok(manualPending.issues.some(issue => issue.code === 'unsupported-kind'))
})

test('clef change detection and revisionPayload send clefTimeline and operator only when changed', () => {
  const numbering = { mode: 'FixedC' as const, keys: [] }
  const style = { fontSizePoints: null, color: '#000000' }
  const clef = timeline([event({ id: 'a', x: 100 })])
  const score = { notes: [], numbering, annotationStyle: style, clefTimeline: clef }
  const clean = normalizeDraft({ clefTimeline: clef })
  assert.equal(draftFingerprint(clean), revisionBaseline(score))
  assert.equal(clefTimelineChanged(clean, score), false)
  const reversed = normalizeDraft({ clefTimeline: timeline([event({ id: 'a', x: 100 })]) })
  assert.equal(draftFingerprint(reversed), draftFingerprint(clean))
  const cleanPayload = revisionPayload(clean, score)
  assert.equal('clefTimeline' in cleanPayload, false)
  assert.equal('operator' in cleanPayload, false)
  const changed = normalizeDraft({ clefTimeline: timeline([event({ id: 'a', x: 100 }), event({ id: 'b', x: 140 })]) })
  assert.equal(clefTimelineChanged(changed, score), true)
  assert.notEqual(draftFingerprint(changed), revisionBaseline(score))
  const payload = revisionPayload(changed, score)
  assert.equal(payload.operator, 'web-workbench')
  assert.deepEqual(payload.clefTimeline?.staves[0]?.events.map(item => item.id), ['a', 'b'])
  const cleared = normalizeDraft({ clefTimeline: null })
  assert.equal(clefTimelineChanged(cleared, score), true)
  const clearedPayload = revisionPayload(cleared, score)
  assert.equal(clearedPayload.clefTimeline, null)
  assert.equal(clearedPayload.operator, 'web-workbench')
  const emptyScore = { notes: [], numbering, annotationStyle: style }
  assert.equal(draftFingerprint(emptyDraft()), revisionBaseline(emptyScore))
  const added = revisionPayload(clean, emptyScore)
  assert.equal(added.operator, 'web-workbench')
  assert.deepEqual(added.clefTimeline?.staves[0]?.events.map(item => item.id), ['a'])
})
