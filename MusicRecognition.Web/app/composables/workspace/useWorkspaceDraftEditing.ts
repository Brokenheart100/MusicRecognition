import { computed, type Ref } from 'vue'
import type { AnnotationStyle, Draft, Note, Numbering, Pitch, Revision } from '~~/shared/types/score'
import { applyDraftEdit } from '~/utils/score/draft'
import { cloneValue } from '~/utils/workspace/cloneValue'

export interface WorkspaceDraftEditingOptions {
  draft: Ref<Draft>
  notes: Readonly<Ref<Note[]>>
  revision: Readonly<Ref<Revision | null | undefined>>
  editable: Readonly<Ref<boolean>>
  selection: Readonly<Ref<string[]>>
  selectedId: Readonly<Ref<string | null>>
  history: { undo: () => void; redo: () => void }
  select: (ids: string[]) => void
}

// 草稿编辑动作：所有修改都通过 applyDraftEdit 生成新草稿，供撤销历史保留旧对象；
// 坐标/样式/编号规则集中在这里，store 只负责保存、上传、服务器同步等编排。
export function useWorkspaceDraftEditing(options: WorkspaceDraftEditingOptions) {
  const { draft, notes, revision, editable, selection, selectedId, history, select } = options
  // 所有草稿编辑的统一入口：不可编辑时忽略；applyDraftEdit 返回新草稿，没变化则为空。
  function change(edit: (value: Draft) => void) {
    if (!editable.value) return
    const next = applyDraftEdit(draft.value, edit)
    if (next) draft.value = next
  }
  // 读取音符当前音高：草稿里的修正优先，否则用服务器识别结果。
  function pitch(id: string) { return draft.value.pitches[id] ?? notes.value.find(n => n.id === id)?.pitch }
  // 读取标注位置：草稿优先，其次服务器排版给的标注位置；都没有返回 null。
  function placement(id: string) { return draft.value.placements[id] ?? notes.value.find(n => n.id === id)?.placement ?? null }
  // 修正音高：写入草稿的音高表，不直接改服务器数据。
  function correct(id: string, value: Pitch) { change(d => { d.pitches[id] = cloneValue(value) }) }
  // 单个标注定位：坐标四舍五入成整数像素，再走批量逻辑。
  function position(id: string, x: number, y: number) {
    positionMany([{ id, x: Math.round(x), y: Math.round(y) }])
  }
  // 批量定位（拖拽一组数字时用）：过滤非法坐标，把位置限制在纸面内并取消隐藏。
  function positionMany(values: { id: string; x: number; y: number }[]) {
    if (!values.length || values.some(value => !Number.isFinite(value.x) || !Number.isFinite(value.y))) return
    const ids = new Set(notes.value.map(note => note.id))
    change(d => {
      for (const value of values) {
        if (!ids.has(value.id)) continue
        d.placements[value.id] = {
          hidden: false,
          // 2 和 3 是贴边余量：至少留 2 像素，最多到纸宽高减 3，避免数字压到纸外。
          x: Math.max(2, Math.min((revision.value?.score.width ?? 3) - 3, value.x)),
          y: Math.max(2, Math.min((revision.value?.score.height ?? 3) - 3, value.y))
        }
      }
    })
  }
  // 隐藏或显示单个简谱数字：不删除标注，只是不画出来，导出时也不画。
  function hide(id: string) { change(d => { d.placements[id] = { ...(placement(id) ?? { x: null, y: null }), hidden: !placement(id)?.hidden } }) }
  // 批量隐藏或显示：只要有一个目标当前是显示的，就全部隐藏；否则全部显示。
  function hideMany(ids: string[]) {
    const known = new Set(notes.value.map(note => note.id))
    const targets = [...new Set(ids)].filter(id => known.has(id))
    if (!targets.length) return
    // 用当前状态决定这次是隐藏还是显示，让同一个按钮可以来回切换。
    const hidden = !targets.every(id => placement(id)?.hidden)
    change(d => {
      for (const id of targets) d.placements[id] = { ...(placement(id) ?? { x: null, y: null }), hidden }
    })
  }
  // 恢复自动位置：清掉手动坐标并取消隐藏，让服务端排版重新决定数字位置。
  function automatic(id: string) { change(d => { d.placements[id] = { hidden: false, x: null, y: null } }) }
  // 修改简谱换算设置（模式加转调记录），整页数字会按新设置重算。
  function numbering(value: Numbering) { change(d => { d.numbering = cloneValue(value) }) }
  // 修改整页默认标注样式（字号、颜色）。
  function annotationStyle(value: AnnotationStyle) { change(d => { d.annotationStyle = cloneValue(value) }) }
  // Editing targets the marquee/shift selection, else the primary note, else the whole page.
  const styleTargets = computed(() => selection.value.length ? selection.value : selectedId.value ? [selectedId.value] : [])
  // Drafts restored from an older local copy can lack the styles map, so every read falls back to the page style.
  // 某个音符最终生效的样式：草稿里的单独设置优先，否则用整页默认样式。
  function styleOf(id: string): AnnotationStyle {
    const value = draft.value.styles?.[id]
    return value ? { fontSizePoints: value.fontSizePoints, color: value.color } : { fontSizePoints: draft.value.annotationStyle.fontSizePoints, color: draft.value.annotationStyle.color }
  }
  // 这个音符的样式是否被单独改过，检查器据此显示恢复默认按钮。
  function styleOverridden(id: string) { return !!draft.value.styles?.[id] }
  // 给当前目标批量设置样式；和整页默认值相同的项会从单独设置里删掉，保持数据干净。
  function setStyle(patch: { fontSizePoints?: number | null; color?: string }) {
    const targets = styleTargets.value
    if (!targets.length) return
    change(d => {
      d.styles ??= {}
      for (const id of targets) {
        const base = d.styles[id] ?? d.annotationStyle
        const next = { fontSizePoints: patch.fontSizePoints !== undefined ? patch.fontSizePoints : base.fontSizePoints, color: (patch.color ?? base.color).toUpperCase() }
        // 逐项和整页默认值比较，相同就把这项覆盖移除。
        if (next.fontSizePoints === d.annotationStyle.fontSizePoints && next.color === d.annotationStyle.color.toUpperCase())
          d.styles = Object.fromEntries(Object.entries(d.styles).filter(([key]) => key !== id))
        else d.styles[id] = next
      }
    })
  }
  // 清除选中音符的单独样式，恢复成整页默认。
  function resetStyle() {
    const targets = styleTargets.value
    if (!targets.length) return
    change(d => { d.styles = Object.fromEntries(Object.entries(d.styles ?? {}).filter(([key]) => !targets.includes(key))) })
  }
  // 撤销和重做只改本地草稿，不访问服务器；历史记录由 useDraftHistory 维护。
  function undo() {
    if (!editable.value) return
    history.undo()
    select(selection.value)
  }
  function redo() {
    if (!editable.value) return
    history.redo()
    select(selection.value)
  }
  return { change, pitch, placement, correct, position, positionMany, hide, hideMany, automatic, numbering, annotationStyle, styleTargets, styleOf, styleOverridden, setStyle, resetStyle, undo, redo }
}
