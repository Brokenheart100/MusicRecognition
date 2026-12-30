// 编辑器主区域的派生状态：页头文案、版本下拉、保存提示、失败分类、进度数据。
// 组件只负责布局和转发动作；这些只读投影集中在这里，模板不再堆叠状态优先级判断。
export function useScoreWorkspaceStatus() {
  const store = useWorkspaceStore()
  const { t } = useI18n()
  // 版本下拉：当前任务已经产生几个修订就列几项，最新的排最前面。
  const versionItems = computed(() => Array.from({ length: store.job?.currentRevision ?? 0 }, (_, i) => ({ label: t('score.version', { n: i + 1 }), value: i + 1 })).reverse())
  // 整份导出要求每一页都识别完成且排版完成，缺一页按钮就不可点。
  // 合并导出要求识别和排版两个阶段都结束。
  const allPagesReady = computed(() => store.multiPage && store.pages.length === store.documentJob?.pageCount && store.pages.every(p => p.state === 'Ready' && p.exportState === 'Ready'))
  // 保存按钮的悬浮提示：根据当前情况解释为什么能存或不能存。
  // 例如历史版本、导出中、没有改动，都会显示对应原因。
  const saveHint = computed(() => {
    if (!store.revision) return t('saveHint.noRevision')
    if (store.exporting) return t('saveHint.exporting')
    if (store.historical) return t('saveHint.historical')
    if (store.saving) return t('saveHint.saving')
    if (!store.editable) return t('saveHint.notEditable')
    if (store.clefSaveBlocked) return t('saveHint.invalidClef')
    if (!store.dirty) return t('saveHint.unchanged')
    return t('saveHint.ready')
  })
  // 页头状态文字：按上传、识别、合并、编辑、保存、导出的优先级取最贴切的状态。
  // 多页时优先显示页级进度，其次才是整份合并的状态。
  const stateText = computed(() => {
    if (store.uploading) return t('state.uploading')
    if (store.multiPage && store.documentJob?.state === 'Processing' && !store.revision) return t('state.recognizingPages', { ready: store.pages.filter(p => p.state === 'Ready').length, total: store.documentJob.pageCount })
    if (store.multiPage && store.documentExport?.state === 'Processing') return t('state.merging')
    if (store.job?.state === 'Queued') return t('state.queued')
    if (store.job?.state === 'Processing') return t('state.processing')
    if (store.job?.state === 'Cancelling') return t('state.cancelling')
    if (store.job?.state === 'Cancelled') return t('state.cancelled')
    if (store.job?.state === 'Failed') return t('state.failed')
    if (store.revision?.state === 'Failed') return t('state.layoutFailed')
    if (store.exporting) return t('state.exporting')
    if (store.dirty) return t('state.dirty')
    if (store.annotations) return t('state.saved')
    return t('state.opening')
  })
  // 识别任务或排版修订任一失败，都按失败状态展示。
  const failed = computed(() => store.job?.state === 'Failed' || store.revision?.state === 'Failed')
  // 这两类错误重试也没用（页数超限、PDF 加密），界面应引导用户换文件。
  const unsupportedInput = computed(() => ['unsupported-page-count', 'encrypted-pdf'].includes(store.job?.errorCode ?? ''))
  // 这几类是乐谱本身无法可靠识别的确定性失败，同样不建议原地重试。
  const deterministicFailure = computed(() => ['unsupported-notation', 'invalid-note-count', 'pitch-consistency-failed', 'clef-missing'].includes(store.job?.errorCode ?? ''))
  // 把后端错误码翻译成具体的人话说明；未知错误走通用文案。
  // 每个分支对应一种后端约定好的错误码，新增错误码时在这里补一行。
  const failureDescription = computed(() => {
    if (store.job?.errorCode === 'unsupported-page-count') return t('failure.unsupportedPageCount')
    if (store.job?.errorCode === 'encrypted-pdf') return t('failure.encryptedPdf')
    if (store.job?.errorCode === 'pitch-consistency-failed') return t('failure.pitchConsistency')
    if (store.job?.errorCode === 'clef-missing') return t('failure.clefMissing')
    if (store.job?.errorCode === 'unsupported-notation') return t('failure.unsupportedNotation')
    if (store.job?.errorCode === 'invalid-note-count') return t('failure.invalidNoteCount')
    return t('failure.generic')
  })
  // 当前页的进度条数据：多页取文档列表里的当前页快照；单页由当前任务和当前修订拼出。
  // 识别与排版分别读取各自的状态，卡片里也能看到两段进度（单页没有页码导航）。
  const activePageProgress = computed(() => {
    if (store.multiPage) return store.pages.find(page => page.number === store.pageNumber) ?? null
    return store.job ? {
      state: store.job.state,
      exportState: store.revision?.state ?? null,
      recognitionProgress: store.job.recognitionProgress,
      layoutProgress: store.job.layoutProgress,
    } : null
  })
  return { versionItems, allPagesReady, saveHint, stateText, failed, unsupportedInput, deterministicFailure, failureDescription, activePageProgress }
}
