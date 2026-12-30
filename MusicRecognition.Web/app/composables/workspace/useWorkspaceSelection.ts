import { computed, ref, watch, type ComputedRef } from 'vue'
import type { Note, Revision } from '~~/shared/types/score'
import type { ClefTimeline } from '~~/shared/types/clef'
import { findClefEvent } from '~/utils/score/clef'

export interface WorkspaceSelectionOptions {
  notes: ComputedRef<Note[]>
  revision: ComputedRef<Revision | null>
  clefTimeline: () => ClefTimeline | null
}

// 音符/谱号选中状态：selectedId 主选中、selection 多选集合、框选区域和互斥的谱号选择。
export function useWorkspaceSelection(options: WorkspaceSelectionOptions) {
  const { notes, revision, clefTimeline } = options
// 选中集合：selectedId 是检查器的主音符，selection 支持 Shift 多选和框选。
  const selectedId = ref<string | null>(null)
  const selectedClefId = ref<string | null>(null)
  // Shift/ctrl click and the canvas marquee keep a set; selectedId stays the inspector's primary note.
  const selection = ref<string[]>([])
// 防止 selectedId 变化触发的同步和 select 主动设置互相打架。
  let syncingSelection = false
// 当前主选中音符；不存在时返回 null，检查器据此显示空状态。
  const selected = computed(() => notes.value.find(n => n.id === selectedId.value) ?? null)
// 当前多选集合里的音符对象，批量修改样式时用。
  const selectedNotes = computed(() => notes.value.filter(n => selection.value.includes(n.id)))
// 选中音符的包围盒加一点留白，作为区域重识别的范围；坐标与识别图像素一致。
  const selectionRegion = computed(() => {
    const chosen = selectedNotes.value
    const page = revision.value?.score
    if (!chosen.length || !page) return null
// 留白至少 4 像素，并随五线谱行距放大，避免只截到符头、丢掉临时记号或符干。
    const pad = Math.max(4, page.interline * 1.5)
    let left = Infinity, top = Infinity, right = -Infinity, bottom = -Infinity
    for (const note of chosen) {
      left = Math.min(left, note.bounds.x)
      top = Math.min(top, note.bounds.y)
      right = Math.max(right, note.bounds.x + note.bounds.width)
      bottom = Math.max(bottom, note.bounds.y + note.bounds.height)
    }
    left = Math.max(0, left - pad); top = Math.max(0, top - pad)
    right = Math.min(page.width, right + pad); bottom = Math.min(page.height, bottom + pad)
    if (right - left < 2 || bottom - top < 2) return null
    const round = (value: number) => Math.round(value * 100) / 100
    return { x: round(left), y: round(top), width: round(right - left), height: round(bottom - top) }
  })
  // Any direct selectedId write (canvas click, keyboard focus) keeps the set consistent.
  watch(selectedId, id => {
    if (syncingSelection) return
    if (!id) { if (selection.value.length) selection.value = []; return }
    selectedClefId.value = null
    if (!selection.value.includes(id)) selection.value = [id]
  }, { flush: 'sync' })
// 统一的选择入口：过滤不存在的音符 id、去重，并把第一个设为主选中。
  function select(ids: string[]) {
    syncingSelection = true
    selection.value = [...new Set(ids.filter(id => notes.value.some(n => n.id === id)))]
    if (selection.value.length) selectedClefId.value = null
    selectedId.value = selection.value[0] ?? null
    syncingSelection = false
  }
// Ctrl 或 Cmd 点击：已选中就移除，否则加入选择集合。
  function toggle(id: string) { select(selection.value.includes(id) ? selection.value.filter(value => value !== id) : [...selection.value, id]) }
// 框选：additive 为真时把新选中的并进原选择，否则替换。
  function selectRegion(ids: string[], additive = false) { select(additive ? [...selection.value, ...ids] : ids) }
// 选中某一小节某一谱表的全部音符：用于整段核对换谱号或可疑谱号的提示。
  function selectStaffMeasure(measure: number, staffInPart: number) {
    const ids = notes.value.filter(note => note.measure === measure && note.staffInPart === staffInPart).map(note => note.id)
    if (ids.length) selectRegion(ids)
    return ids.length
  }
  function clearSelection() { selectedClefId.value = null; select([]) }
// 选中一个谱号事件；与音符选择互斥，选中音符时也会清掉谱号选择。
  function selectClef(id: string | null) {
    if (!id) { selectedClefId.value = null; return }
    if (!findClefEvent(clefTimeline(), id)) { selectedClefId.value = null; return }
    selectedClefId.value = id
    if (selectedId.value || selection.value.length) select([])
  }
  return { selectedId, selectedClefId, selection, selected, selectedNotes, selectionRegion, select, toggle, selectRegion, selectStaffMeasure, clearSelection, selectClef }
}
