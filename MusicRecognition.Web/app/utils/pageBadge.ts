// 每页卡片的计数投影：右上角显示当前修订的标注总数，下面显示未标识数量。
// 标注总数取自当前修订快照的 notes 数组；尚未生成修订时为 null，界面显示占位符，不能当成 0。
export type PageAnnotationCountSource = { noteCount?: number | null }
// 未标识数量由后端从排版指标汇总（未识别/跳过的符头 + 待人工放置的标注）；尚未排版时为 null。
export type PageUnannotatedCountSource = { unannotatedCount?: number | null }

export type ActiveAnnotationPreview = {
  // 当前页是否正在显示最新修订（不是历史版本）。
  current?: boolean
  // 当前页界面上的实时标注数，包含未保存的补录/删除或已提交的排版预览。
  count?: number | null
}

export type ActiveUnannotatedPreview = {
  current?: boolean
  // 当前页界面上的实时未标识数量（与画布“处理未标注”同一口径，但不过滤谱表/声部）。
  count?: number | null
}

export function pageAnnotationCount(page: PageAnnotationCountSource, preview: ActiveAnnotationPreview = {}): number | null {
  // 当前页的最新修订已经有界面预览时，与页头“N 个音符”保持同一口径；
  // 没有预览（排版未就绪）或正在看历史版本时，仍使用当前修订保存的计数。
  if (preview.current && typeof preview.count === 'number') return preview.count
  return typeof page.noteCount === 'number' ? page.noteCount : null
}

export function pageUnannotatedCount(page: PageUnannotatedCountSource, preview: ActiveUnannotatedPreview = {}): number | null {
  // 当前页正在编辑最新修订时，草稿里补放/恢复位置会让未标识数量实时变化；此时用实时值。
  if (preview.current && typeof preview.count === 'number') return preview.count
  return typeof page.unannotatedCount === 'number' ? page.unannotatedCount : null
}

// 供界面显示：未知用占位符，已知原样显示数字（0 是有效值）。
export function annotationCountText(count: number | null): string {
  return count === null ? '—' : String(count)
}

// 实时计算当前页的未标识数量：口径与画布 unannotatedIds 一致（未定位、非隐藏），
// 但覆盖整页所有音符，不随谱表/声部筛选变化。
export type BadgeNote = { id: string }
export type BadgeAnnotation = {
  noteId: string
  status: string
  labelBounds: readonly number[] | null
}
export type BadgeDraft = {
  addedNotes: readonly { id: string }[]
  placements: Record<string, { x?: number | null; y?: number | null; hidden?: boolean } | undefined>
}

export function liveUnannotatedCount(notes: readonly BadgeNote[], annotations: readonly BadgeAnnotation[], draft: BadgeDraft): number {
  const byNoteId = new Map(annotations.map(annotation => [annotation.noteId, annotation]))
  const addedIds = new Set(draft.addedNotes.map(note => note.id))
  let count = 0
  for (const note of notes) {
    const saved = byNoteId.get(note.id)
    // 没有标注条目、也不是本地新增的音符没有放置入口，不纳入（与画布提示圈口径一致）。
    if (!saved && !addedIds.has(note.id)) continue
    const placement = draft.placements[note.id]
    // 隐藏是用户主动选择，不算未标识。
    if (placement?.hidden || saved?.status === 'hidden') continue
    const hasDraftLocation = placement?.x != null && placement?.y != null
    const hasSavedLocation = saved?.labelBounds != null && saved.labelBounds.length >= 2
    // 本地补录的音符在保存前使用临时自动位置，视为已有可见数字；保存后由服务端 labelBounds 判定。
    const hasPreviewLocation = !saved && addedIds.has(note.id)
    if (!hasDraftLocation && !hasSavedLocation && !hasPreviewLocation) count++
  }
  return count
}
