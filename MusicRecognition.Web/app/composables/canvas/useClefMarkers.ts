import { computed } from 'vue'
import { clefEventStatus, isClefEventFlagged } from '~/utils/score/clef'

export interface ClefMarker {
  id: string; status: ReturnType<typeof clefEventStatus>; flagged: boolean; label: string; ariaLabel: string
  left: number; top: number; width: number; height: number; centerX: number; centerY: number; fontSize: number; ringPad: number
}

// 从当前修订的谱号时间轴生成画布标记。
// 位置优先用谱表 centerY；旧数据缺失时退回谱表内音符平均高度或事件 bbox 中心。
export function useClefMarkers(staffFilter: () => string) {
  const store = useWorkspaceStore()
  const { t } = useI18n()
  // 谱表没有 centerY 时，从该谱表已有音符的垂直中心求平均，作为旧数据的回退位置。
  const staffFallbackY = computed(() => {
    const samples = new Map<number, { sum: number; count: number }>()
    for (const note of store.notes) {
      const centerY = note.bounds.y + note.bounds.height / 2
      const entry = samples.get(note.staff) ?? { sum: 0, count: 0 }
      entry.sum += centerY; entry.count += 1
      samples.set(note.staff, entry)
    }
    return new Map([...samples].map(([staff, entry]) => [staff, entry.sum / entry.count]))
  })
  // 谱号事件标记：位置优先用谱表 centerY，缺失时退回 bbox 中心或音符平均高度；bbox 为零/为空时用行距估算默认大小。
  const clefMarkers = computed<ClefMarker[]>(() => {
    const timeline = store.clefTimeline
    if (!timeline) return []
    const interline = Number.isFinite(timeline.interline) && timeline.interline > 0 ? timeline.interline : Math.max(8, store.revision?.score.interline ?? 20)
    const markers: ClefMarker[] = []
    const kindText: Record<string, string> = { treble: t('clef.kindTreble'), bass: t('clef.kindBass'), alto: t('clef.kindAlto'), tenor: t('clef.kindTenor') }
    const shortText: Record<string, string> = { treble: t('clef.shortTreble'), bass: t('clef.shortBass'), alto: t('clef.shortAlto'), tenor: t('clef.shortTenor') }
    const statusText: Record<string, string> = {
      accepted: t('clef.statusAccepted'), pending: t('clef.statusPending'), 'low-confidence': t('clef.statusLowConfidence'),
      courtesy: t('clef.statusCourtesy'), manual: t('clef.statusManual'),
    }
    const selectedStaff = staffFilter()
    for (const staff of timeline.staves ?? []) {
      if (selectedStaff !== 'all' && String(staff.staff) !== selectedStaff) continue
      const fallbackY = typeof staff.centerY === 'number' && Number.isFinite(staff.centerY) ? staff.centerY : staffFallbackY.value.get(staff.staff)
      for (const event of staff.events ?? []) {
        const bbox = Array.isArray(event.bbox) ? event.bbox : []
        const hasBox = bbox.length >= 4 && bbox.every(value => typeof value === 'number' && Number.isFinite(value)) && bbox[2]! > 0 && bbox[3]! > 0
        const boxCenterY = hasBox ? bbox[1]! + bbox[3]! / 2 : undefined
        const centerY = fallbackY ?? boxCenterY ?? (store.revision ? store.revision.score.height / 2 : 0)
        const width = hasBox ? bbox[2]! : Math.max(interline * 1.25, 14)
        const height = hasBox ? bbox[3]! : Math.max(interline * 2.1, 22)
        const status = clefEventStatus(event)
        const flagged = isClefEventFlagged(event)
        const label = (shortText[event.kind] ?? '?') + (flagged ? '!' : '')
        const fontSize = Math.max(8, Math.min(height * 0.42, (width * 0.85) / Math.max(1, label.length * 0.62)))
        markers.push({
          id: event.id, status, flagged, label,
          ariaLabel: t('canvas.clefEventAria', { kind: kindText[event.kind] ?? event.kind, status: statusText[status] ?? status, staff: staff.staff, x: Math.round(event.x) }),
          left: event.x - width / 2, top: centerY - height / 2, width, height, centerX: event.x, centerY, fontSize, ringPad: Math.max(4, interline * 0.25),
        })
      }
    }
    return markers
  })
  return { clefMarkers }
}
