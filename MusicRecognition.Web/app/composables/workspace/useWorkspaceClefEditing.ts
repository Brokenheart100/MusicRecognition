import { computed, type ComputedRef, type Ref } from 'vue'
import type { Draft, Note, Revision } from '~~/shared/types/score'
import type { ClefEvent, ClefStaffTimeline, ClefTimeline } from '~~/shared/types/clef'
import { clefTimelineChanged } from '~/utils/score/draft'
import { confirmClefEvent, emptyClefTimeline, findClefEvent, isSupportedClefKind, markClefEventManual, normalizeClefTimeline, scoreClefChange, scoreClefReview, scoreClefTimeline, validateClefTimeline } from '~/utils/score/clef'

export interface WorkspaceClefEditingOptions {
  draft: Ref<Draft>
  revision: ComputedRef<Revision | null>
  notes: ComputedRef<Note[]>
  currentJobId: ComputedRef<string>
  editable: ComputedRef<boolean>
  change: (edit: (value: Draft) => void) => void
  selectedClefId: Ref<string | null>
  selectClef: (id: string | null) => void
}

// 谱号编辑状态与动作：草稿时间轴、校验、复核/变更信息、选中事件和新增/修改/确认/删除。
export function useWorkspaceClefEditing(options: WorkspaceClefEditingOptions) {
  const { draft, revision, notes, currentJobId, editable, change, selectedClefId, selectClef } = options
// 谱号（C5）：草稿里的时间轴用于画布和检查器预览；草稿尚未恢复时退回服务器快照。
  const clefTimeline = computed<ClefTimeline | null>(() => draft.value.clefTimeline ?? (revision.value ? scoreClefTimeline(revision.value.score) : null))
// 当前草稿时间轴的校验结果；有谱号改动且无效时保存会禁用并在检查器里显示原因。
  const clefValidation = computed(() => validateClefTimeline(draft.value.clefTimeline, { width: revision.value?.score.width, interline: revision.value?.score.interline }))
// 谱号时间轴是否相对当前修订基线发生变化；改动随保存一起提交并触发重算。
  const clefDirty = computed(() => !!revision.value && clefTimelineChanged(draft.value, revision.value.score))
  const clefSaveBlocked = computed(() => clefDirty.value && !clefValidation.value.valid)
// 后端门禁返回的谱号复核状态和最近一次人工修改记录。
  const clefReview = computed(() => revision.value ? scoreClefReview(revision.value.score) : null)
  const clefChange = computed(() => revision.value ? scoreClefChange(revision.value.score) : null)
// 当前选中的谱号事件（按 id 在草稿时间轴里查找）。
  const selectedClef = computed(() => findClefEvent(clefTimeline.value, selectedClefId.value)?.event ?? null)
// 编辑谱号事件（C5）：所有改动写入草稿并标记为人工来源、置信度 1，保存时才提交并触发后端重算。
  function updateClefEvent(id: string, patch: Partial<ClefEvent>) {
    if (patch.x !== undefined && !Number.isFinite(patch.x)) return
    change(d => {
      const found = findClefEvent(d.clefTimeline, id)
      if (!found) return
      const index = found.staff.events.findIndex(event => event.id === id)
      if (index < 0) return
      found.staff.events[index] = markClefEventManual(found.staff.events[index]!, patch)
    })
  }
// 确认待确认或低置信事件：设为生效（courtesy 除外），并标记为人工来源、置信度 1。
  function confirmClef(id: string) {
    change(d => {
      const found = findClefEvent(d.clefTimeline, id)
      if (!found) return
      const index = found.staff.events.findIndex(event => event.id === id)
      if (index < 0) return
      found.staff.events[index] = confirmClefEvent(found.staff.events[index]!)
    })
  }
// 删除一个谱号事件；只改草稿，不影响服务器上已保存的修订。
  function removeClef(id: string) {
    change(d => {
      const found = findClefEvent(d.clefTimeline, id)
      if (!found) return
      found.staff.events = found.staff.events.filter(event => event.id !== id)
    })
    if (selectedClefId.value === id) selectedClefId.value = null
  }
// 在画布点击位置新增人工谱号事件：按 y 坐标选择最近的谱表（优先 centerY），没有时间轴时按最近音符补建。
  function addClefEvent(input: { x: number; y: number; kind?: string }): string | null {
    const score = revision.value?.score
    if (!currentJobId.value || !score || !editable.value || !Number.isFinite(input.x) || !Number.isFinite(input.y)) return null
    const round = (value: number) => Math.round(value * 100) / 100
    // 后端要求事件 x 严格小于页面宽度，留出极小余量避免刚好落在右边界时被拒绝。
    const x = round(Math.max(0, Math.min(Math.max(0.01, score.width - 0.01), input.x)))
    const id = crypto.randomUUID()
// 找最近的音符，用它的谱表几何信息在没有 centerY 或时间轴为空时兜底。
    let nearest: Note | null = null
    let nearestDistance = Infinity
    for (const note of notes.value) {
      const centerY = note.bounds.y + note.bounds.height / 2
      const dx = note.bounds.x + note.bounds.width / 2 - input.x
      const distance = Math.abs(centerY - input.y) + Math.abs(dx) * 0.05
      if (distance < nearestDistance) { nearestDistance = distance; nearest = note }
    }
    const nearestCenterY = nearest ? round(nearest.bounds.y + nearest.bounds.height / 2) : round(input.y)
    change(d => {
      const timeline = normalizeClefTimeline(d.clefTimeline ?? emptyClefTimeline(score.interline), { interline: score.interline })!
      const staves = timeline.staves
// 有 centerY 时按垂直距离选谱表；否则按最近音符的 staff / staffInPart 匹配已有谱表。
      let target: ClefStaffTimeline | undefined
      let bestDistance = Infinity
      for (const staff of staves) {
        if (typeof staff.centerY === 'number' && Number.isFinite(staff.centerY)) {
          const distance = Math.abs(staff.centerY - input.y)
          if (distance < bestDistance) { bestDistance = distance; target = staff }
        }
      }
      if (!target && nearest) target = staves.find(staff => staff.staff === nearest!.staff) ?? (typeof nearest.staffInPart === 'number' ? staves.find(staff => staff.staffInPart === nearest!.staffInPart) : undefined)
      if (!target) target = staves[0]
      if (!target) {
        target = { system: nearest?.system ?? 1, staff: nearest?.staff ?? 1, staffInPart: typeof nearest?.staffInPart === 'number' ? nearest.staffInPart : 0, centerY: nearestCenterY, events: [] }
        staves.push(target)
      }
      let centerY = typeof target.centerY === 'number' && Number.isFinite(target.centerY) ? target.centerY : undefined
      if (centerY === undefined) {
        centerY = nearest && target.staff === nearest.staff ? nearestCenterY : round(input.y)
        target.centerY = centerY
      }
// 默认谱号种类沿用该谱表最近的生效谱号，没有则用高音谱号；添加后可在检查器里修改。
      const previousKind = [...target.events].reverse().find(event => !event.courtesy && isSupportedClefKind(event.kind))?.kind
      const kind = input.kind && isSupportedClefKind(input.kind) ? input.kind : previousKind ?? 'treble'
      target.events.push({ id, x, kind, size: 'normal', courtesy: false, active: true, source: 'manual', confidence: 1, bbox: [x, round(centerY), 0, 0], measure: null })
      target.events.sort((a, b) => a.x - b.x || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0))
      staves.sort((a, b) => a.system - b.system || a.staff - b.staff || a.staffInPart - b.staffInPart)
      d.clefTimeline = timeline
    })
    if (!findClefEvent(draft.value.clefTimeline, id)) return null
    selectClef(id)
    return id
  }
  return { clefTimeline, clefValidation, clefDirty, clefSaveBlocked, clefReview, clefChange, selectedClef, updateClefEvent, confirmClef, removeClef, addClefEvent }
}
