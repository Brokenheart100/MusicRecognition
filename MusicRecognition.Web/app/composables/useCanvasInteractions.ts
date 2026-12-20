import { ref } from 'vue'
import type { Annotation, Note, Pitch } from '~~/shared/types/score'

export type AddNoteContext = { x: number; y: number; measure: number; part: number; staff: number; voice: number; system: number; pitch: Pitch }
export type DragAnchor = { id: string; x: number; y: number; width: number; height: number }
type ReadonlyRef<T> = { readonly value: T }

interface CanvasInteractionOptions {
  labels: () => boolean
  emitAddNote: (context: AddNoteContext) => void
  svgEl: ReadonlyRef<SVGSVGElement | undefined>
  group: ReadonlyRef<SVGGElement | undefined>
  physical: ReadonlyRef<{ width: number; height: number }>
  visibleNotes: ReadonlyRef<readonly Note[]>
  entries: ReadonlyRef<readonly Annotation[]>
  selectedAnnotation: ReadonlyRef<Annotation | undefined>
  unannotatedIds: ReadonlyRef<ReadonlySet<string>>
  location: (annotation: Annotation) => readonly [number, number] | null
}

// 画布交互层：收集点选、拖拽、框选、放置、手工补录和新增谱号手势，并调用 workspace store。
// 视图几何来自渲染层，标注显示计算结果由 ScoreCanvas 传入，交互本身只负责状态和坐标换算。
export function useCanvasInteractions(options: CanvasInteractionOptions) {
  const store = useWorkspaceStore()
  const { labels, emitAddNote, svgEl, group, physical, visibleNotes, entries, selectedAnnotation, unannotatedIds, location } = options
  // placing 为真表示点一下放置模式：下一次点击会把选中的数字放到鼠标处。
  const placing = ref(false)
  // adding 为真表示手工补录模式：下一次点击会记录漏掉音符的位置并打开音高选择。
  const adding = ref(false)
  // addingClef 为真表示新增谱号模式：下一次点击会在该位置添加一个人工谱号事件。
  const addingClef = ref(false)
  // 框选状态：起点、当前点、是否按住 Shift 或 Ctrl（追加选择）、是否真的拖动了。
  const marquee = ref<{ startX: number; startY: number; x: number; y: number; additive: boolean; moved: boolean } | null>(null)
  // 拖拽状态：起点、当前位移、被拖动标注的快照，以及是否超过算拖动的阈值。
  const drag = ref<{ startX: number; startY: number; dx: number; dy: number; anchors: DragAnchor[]; moved: boolean } | null>(null)

  // 把鼠标的屏幕坐标换算成纸张内部坐标（会抵消旋转），拖拽和放置都用它。
  function point(event: PointerEvent) {
    const transform = group.value?.getScreenCTM()
    return transform ? new DOMPoint(event.clientX, event.clientY).matrixTransform(transform.inverse()) : null
  }
  // 把屏幕坐标换算成 SVG 的 viewBox 坐标，框选矩形用的是这一套坐标。
  function viewBoxPoint(event: PointerEvent) {
    const screen = svgEl.value?.getScreenCTM()
    return screen ? new DOMPoint(event.clientX, event.clientY).matrixTransform(screen.inverse()) : null
  }
  // 再把 viewBox 坐标换算到旋转前的纸张坐标，这样框选才能和音符的真实 bounds 比较。
  function localPoint(value: { x: number; y: number }) {
    // The paper group carries the page rotation, so marquee corners travel viewBox -> screen -> local.
    const screen = svgEl.value?.getScreenCTM(), local = group.value?.getScreenCTM()
    if (!screen || !local) return null
    const point = new DOMPoint(value.x, value.y).matrixTransform(screen)
    return new DOMPoint(point.x, point.y).matrixTransform(local.inverse())
  }
  // 按下空白处开始框选；按住 Shift、Ctrl 或 Cmd 表示把新框到的音符追加到已选集合。
  function startMarquee(event: PointerEvent) {
    const start = viewBoxPoint(event); if (!start) return
    svgEl.value?.setPointerCapture(event.pointerId)
    marquee.value = { startX: start.x, startY: start.y, x: start.x, y: start.y, additive: event.shiftKey || event.ctrlKey || event.metaKey, moved: false }
  }
  // 拖动时不断更新框选矩形；位移超过 4 像素才算拖拽，否则当作一次普通点击。
  function moveMarquee(event: PointerEvent) {
    const value = marquee.value; if (!value) return
    const current = viewBoxPoint(event); if (!current) return
    value.x = current.x; value.y = current.y
    value.moved ||= Math.abs(current.x - value.startX) + Math.abs(current.y - value.startY) > 4
  }
  // 松手时结算框选：没拖动就清空选择；拖了就找出与矩形相交的音符和简谱数字。
  function endMarquee() {
    const value = marquee.value; if (!value) return
    marquee.value = null
    if (!value.moved) { if (!value.additive) store.clearSelection(); return }
    const from = localPoint({ x: value.startX, y: value.startY }), to = localPoint({ x: value.x, y: value.y })
    if (!from || !to) return
    // 框选坐标在 viewBox 里，先换成纸张坐标；四个边界可能反着拉，所以取 min/max。
    const left = Math.min(from.x, to.x), right = Math.max(from.x, to.x), top = Math.min(from.y, to.y), bottom = Math.max(from.y, to.y)
    // 音符头和框选矩形有重叠即算选中，用音符的包围盒 bounds 判断。
    const ids = new Set(visibleNotes.value
      .filter(n => n.bounds.x < right && n.bounds.x + n.bounds.width > left && n.bounds.y < bottom && n.bounds.y + n.bounds.height > top)
      .map(n => n.id))
    // Labels live in the blank space around the staff, so a box drawn around
    // the numbers must select them even when no notehead falls inside the box.
    if (labels()) {
      for (const a of entries.value) {
        if (store.placement(a.noteId)?.hidden) continue
        const p = location(a)
        if (!p) continue
        if (p[0] < right && p[0] + a.width > left && p[1] < bottom && p[1] + a.height > top) ids.add(a.noteId)
      }
    }
    // selectRegion 负责去重、过滤不存在的 id，并同步主选中音符。
    store.selectRegion([...ids], value.additive)
  }
  // 指针按下的分流：放置模式就点一下放数字；否则点数字或音符开始拖拽（子元素拦截），
  // 点空白处则开始框选。
  function pointerDown(event: PointerEvent) { if (event.button !== 0 || !event.isPrimary) return; if (addingClef.value) { addClefAt(event); return } if (adding.value) { addAt(event); return } if (placing.value) { place(event); return } startMarquee(event) }
  // 指针移动：正在拖拽就更新拖拽预览，否则更新框选矩形。
  function pointerMove(event: PointerEvent) { if (drag.value) { move(event); return } moveMarquee(event) }
  // 指针抬起：结算拖拽或框选。
  function pointerUp() { if (drag.value) { end(); return } endMarquee() }
  // 找出可以拖动的标注：属于当前选择、没有被隐藏、且已经有位置。
  function movableAnchors(): DragAnchor[] {
    const ids = new Set(store.selection.length ? store.selection : store.selectedId ? [store.selectedId] : [])
    return entries.value.flatMap(a => {
      if (!ids.has(a.noteId) || store.placement(a.noteId)?.hidden) return []
      const p = location(a)
      return p ? [{ id: a.noteId, x: p[0], y: p[1], width: a.width, height: a.height }] : []
    })
  }
  // 把整组标注的位移限制在纸面内：留 2 到 3 像素边距，防止数字被拖到纸外看不见。
  function boundedDelta(anchors: DragAnchor[], dx: number, dy: number) {
    // Clamp the shared translation, rather than each label, to keep spacing intact.
    // 先算这组标注整体最多能左、右、上、下移动多少，再夹住请求的位移。
    const width = Math.min(physical.value.width, store.revision?.score.width ?? physical.value.width)
    const height = Math.min(physical.value.height, store.revision?.score.height ?? physical.value.height)
    const left = Math.max(...anchors.map(a => 2 - a.x)), right = Math.min(...anchors.map(a => width - a.width - 3 - a.x))
    const top = Math.max(...anchors.map(a => 2 - a.y)), bottom = Math.min(...anchors.map(a => height - a.height - 3 - a.y))
    return { dx: left > right ? 0 : Math.max(left, Math.min(right, dx)), dy: top > bottom ? 0 : Math.max(top, Math.min(bottom, dy)) }
  }
  // 松手或按方向键后，把最终位置交给 store（store 会取整、查边界并记入草稿）。
  function commitMove(anchors: DragAnchor[], dx: number, dy: number) {
    store.positionMany(anchors.map(a => ({ id: a.id, x: a.x + dx, y: a.y + dy })))
  }
  // 键盘方向键移动选中标注；不可编辑（历史版本或导出中）时忽略。
  function moveSelection(dx: number, dy: number) {
    if (!store.editable) return
    const anchors = movableAnchors(); if (!anchors.length) return
    const delta = boundedDelta(anchors, dx, dy)
    commitMove(anchors, delta.dx, delta.dy)
  }
  // 在某个数字或音符上按下鼠标：Shift 或 Ctrl 点击是加选、减选，普通点击只选中它；
  // 如果拖的是当前选中的数字，就记录起点和快照，等鼠标移动再真正开始拖。
  function start(event: PointerEvent, id: string) {
    if (event.button !== 0 || !event.isPrimary) return
    event.preventDefault()
    if (event.shiftKey || event.ctrlKey || event.metaKey) { store.toggle(id); return }
    // Focusing a member of the selection keeps the whole selected set.
    store.selectedId = id
    if (!store.editable) return
    // 只有可编辑、显示着简谱数字、且至少有一个可拖标注时才启动拖拽。
    const cursor = point(event), anchors = movableAnchors()
    if (!anchors.length || !cursor || !labels()) return
    svgEl.value?.setPointerCapture(event.pointerId)
    drag.value = { startX: cursor.x, startY: cursor.y, dx: 0, dy: 0, anchors, moved: false }
  }
  // 拖动中先算位移，超过 2 像素才算真拖动，然后套用边界限制生成预览偏移。
  function move(event: PointerEvent) {
    if (!drag.value) return
    const p = point(event); if (!p) return
    drag.value.moved ||= Math.abs(p.x - drag.value.startX) + Math.abs(p.y - drag.value.startY) > 2
    if (!drag.value.moved) return
    const delta = boundedDelta(drag.value.anchors, p.x - drag.value.startX, p.y - drag.value.startY)
    drag.value.dx = delta.dx; drag.value.dy = delta.dy
  }
  // 松开鼠标：有实际位移才提交，否则当作一次普通点选。
  function end() {
    if (drag.value?.moved && (drag.value.dx || drag.value.dy)) commitMove(drag.value.anchors, drag.value.dx, drag.value.dy)
    drag.value = null
  }
  // 点一下放置：把选中数字的中心对准鼠标点，并退出放置模式。
  function place(event: PointerEvent) {
    if (!placing.value || !selectedAnnotation.value || !store.selectedId) return
    const cursor = point(event); if (!cursor) return
    store.position(store.selectedId, cursor.x - selectedAnnotation.value.width / 2, cursor.y - selectedAnnotation.value.height / 2)
    placing.value = false
  }
  // 进入放置模式，等用户下一次点击画布；由 P 键或检查器按钮触发。
  function beginPlaceCurrent() { if (!store.editable || !selectedAnnotation.value) return; adding.value = false; addingClef.value = false; placing.value = true }
  // 进入手工补录模式：下一次点击画布空白处时记录位置，并打开音高选择。
  function beginAddNote() { if (!store.editable || !store.revision) return; placing.value = false; addingClef.value = false; adding.value = true; drag.value = null; marquee.value = null }
  // 进入新增谱号模式：下一次点击纸张空白处（或谱号标记上）时按位置添加事件，由 store 选择最近谱表。
  function beginAddClef() { if (!store.editable || !store.revision) return; placing.value = false; adding.value = false; drag.value = null; marquee.value = null; addingClef.value = true }
  // 把点击位置换算成纸张坐标并新增谱号事件；成功后退回普通选择模式。
  function addClefAt(event: PointerEvent) {
    if (!addingClef.value) return
    const cursor = point(event); if (!cursor) return
    const id = store.addClefEvent({ x: cursor.x, y: cursor.y })
    if (id) addingClef.value = false
  }
  // 点击谱号标记：新增模式下继续当作落点点击，否则选中该事件（不触发框选或音符拖动）。
  function onClefPointerDown(event: PointerEvent, id: string) {
    if (event.button !== 0 || !event.isPrimary) return
    event.preventDefault()
    if (addingClef.value) { addClefAt(event); return }
    store.selectClef(id)
  }
  // 把点击位置换算成纸张坐标，并从当前筛选内最近的音符继承小节、谱表、声部和音高。
  function addAt(event: PointerEvent) {
    const cursor = point(event); if (!cursor) return
    let nearest: Note | null = null; let best = Infinity
    for (const note of visibleNotes.value) {
      const dx = note.bounds.x + note.bounds.width / 2 - cursor.x
      const dy = note.bounds.y + note.bounds.height / 2 - cursor.y
      const distance = dx * dx + dy * dy
      if (distance < best) { best = distance; nearest = note }
    }
    emitAddNote({
      x: cursor.x, y: cursor.y,
      measure: nearest?.measure ?? 1, part: nearest?.part ?? 1, staff: nearest?.staff ?? 1,
      voice: nearest?.voice ?? 0, system: nearest?.system ?? 1,
      pitch: nearest ? { ...nearest.pitch } : { step: 'C', alter: 0, octave: 4 },
    })
    adding.value = false
  }
  // Esc 或取消按钮：同时退出放置、补录模式，取消拖拽和框选。
  function cancelInteraction() { placing.value = false; adding.value = false; addingClef.value = false; drag.value = null; marquee.value = null }
  // 在需要手动放置的标注之间循环跳转，配合 N 键快速处理排版失败的数字。
  function nextPending() {
    const pending = store.annotations?.annotations.filter(a => a.status === 'needs-manual-placement' &&
      !store.draft.removedNoteIds.includes(a.noteId) && !store.placement(a.noteId)?.hidden) ?? []
    if (!pending.length) return
    const index = pending.findIndex(a => a.noteId === store.selectedId)
    store.selectedId = pending[(index + 1) % pending.length]!.noteId
  }
  // 在没有可见简谱数字的音符之间循环跳转，逐个补标注。
  function nextUnannotated() {
    const ids = [...unannotatedIds.value]
    if (!ids.length) return
    const index = store.selectedId ? ids.indexOf(store.selectedId) : -1
    store.selectedId = ids[(index + 1) % ids.length]!
  }
  // 换文档时清掉拖拽、框选、放置和新增谱号状态（手工补录提示保持原行为）。
  function resetForSourceChange() { drag.value = null; marquee.value = null; placing.value = false; addingClef.value = false }
  // 选中变化时退出放置模式；清空选中时同时取消拖拽。
  function resetForSelectionChange(id: string | null) { placing.value = false; if (!id) drag.value = null }

  return {
    placing, adding, addingClef, marquee, drag,
    pointerDown, pointerMove, pointerUp, start, onClefPointerDown,
    beginPlaceCurrent, beginAddNote, beginAddClef, cancelInteraction, nextPending, nextUnannotated, moveSelection,
    resetForSourceChange, resetForSelectionChange,
  }
}
