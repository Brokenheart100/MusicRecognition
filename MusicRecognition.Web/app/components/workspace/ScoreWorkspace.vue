<script setup lang="ts">
// 编辑器主区域：页头（状态、保存、导出）、识别进度卡、多页导航，以及画布加检查器的布局。
// 它自己不保存乐谱数据，只从 store 读状态、把用户操作转给 store；
// 画布和检查器的快捷操作通过 ref 暴露的句柄互相调用。
// 可以把它看成编辑器外壳：把各零件摆好位置，并决定什么时候显示哪一块。

import type { Pitch } from '~~/shared/types/score'
import type { ScoreView } from '~/composables/useScoreViewOptions'
import { scrollToAuxiliaryCandidates } from '~/utils/auxiliaryCandidates'

// 画布点击漏音位置后回传的上下文；父组件用它打开音高选择框。
type AddNoteContext = { x: number; y: number; measure: number; part: number; staff: number; voice: number; system: number; pitch: Pitch }
// 画布暴露给本组件的方法清单：放置、取消、跳到下一个待处理或未标注音符、微调位置。
type CanvasHandle = {
  beginPlaceCurrent: () => void
  beginAddNote: () => void
  beginAddClef: () => void
  cancelInteraction: () => void
  nextPending: () => void
  nextUnannotated: () => void
  readonly unannotatedCount: number
  moveSelection: (dx: number, dy: number) => void
}

// 需要父页面帮忙做的事：打开文件选择框。
const emit = defineEmits<{ pick: [] }>()
// store 提供全部业务状态；下面六个 v-model 让父页面和本组件共享显示选项。
const store = useWorkspaceStore()
const { t } = useI18n()
const inspector = defineModel<boolean>('inspector', { required: true })
const zoom = defineModel<number>('zoom', { required: true })
const labels = defineModel<boolean>('labels', { required: true })
const clefLabels = defineModel<boolean>('clefLabels', { required: true })
const staff = defineModel<string>('staff', { required: true })
const voice = defineModel<string>('voice', { required: true })
const scoreView = defineModel<ScoreView>('scoreView', { required: true })
// 从组合式函数拿到下拉选项和字符串模型，复用父页面的同一份视图状态。
const { zoomOptions, labelItems, scoreViewItems, scoreViewMode, staffOptions, voiceOptions } = useScoreViewOptions({ zoom, labels, clefLabels, staff, voice, scoreView })
// canvas 句柄用来调用画布内部方法；未标注数量由画布统计后回传给页头徽标。
const canvas = ref<CanvasHandle>()
// 画布尚未挂载时按 0 处理，避免页头出现 undefined。
const unannotatedCount = computed(() => canvas.value?.unannotatedCount ?? 0)
// 手工补录：画布进入点击模式，选中位置后打开音高选择框。
const addOpen = ref(false)
// 分组导出弹窗的开关；导出动作本身由 store 负责，组件只负责收集页数设置。
const groupOpen = ref(false)
const addContext = ref<AddNoteContext | null>(null)
const addPosition = computed(() => addContext.value
  ? t('score.addNotePosition', { measure: addContext.value.measure, staff: addContext.value.staff })
  : '')
function beginAddNote() { addContext.value = null; canvas.value?.beginAddNote() }
function beginAddClef() { canvas.value?.beginAddClef() }
// 页头上方的“疑似漏音”入口：打开检查器并直接滚到候选清单，避免用户以为没有识别结果。
function showAuxiliaryCandidates() {
  inspector.value = true
  if (scoreView.value !== 'original') scoreView.value = 'original'
  scrollToAuxiliaryCandidates()
}
function onAddNote(context: AddNoteContext) { addContext.value = context; addOpen.value = true }
function confirmAdd(pitch: Pitch) {
  const context = addContext.value
  if (!context) return
  if (store.addManualNote({ ...context, pitch })) { addOpen.value = false; addContext.value = null }
}

// 页面级的键盘快捷键通过这些方法操作画布（页面持有本组件的 ref）。
// 本组件不直接操作画布内部状态，只转交这些命令。
defineExpose({
  beginPlaceCurrent: () => canvas.value?.beginPlaceCurrent(),
  beginAddNote: () => canvas.value?.beginAddNote(),
  beginAddClef: () => canvas.value?.beginAddClef(),
  cancelInteraction: () => canvas.value?.cancelInteraction(),
  nextPending: () => canvas.value?.nextPending(),
  nextUnannotated: () => canvas.value?.nextUnannotated(),
  moveSelection: (dx: number, dy: number) => canvas.value?.moveSelection(dx, dy),
})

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
</script>

<template>
  <!-- 工作区根节点：页头、识别状态、分页导航、编辑区依次纵向排列 -->
  <main class="score-workspace">
    <!-- 页头：文件名、整体状态、音符和页数统计，以及保存和导出按钮 -->
    <div class="document-header">
      <div>
        <p class="eyebrow">YOUR SCORE, A LITTLE CLEARER.</p>
        <!-- 文件名去掉扩展名，作为这份乐谱的标题 -->
        <h1>{{ store.active?.name.replace(/\.[^.]+$/, '') }}</h1>
        <!-- 状态文字；旁边是音符总数和多页时的第几页、共几页 -->
        <p class="document-status" role="status"><span class="status-dot"
            :class="{ amber: store.dirty || failed, pulse: store.processing || store.exporting }" />{{ stateText
            }}<span v-if="store.layoutPreview" class="note-count">{{ $t('score.noteCount', {
            count:
              store.layoutPreview.notes.length
          }) }}</span><span v-if="store.multiPage" class="note-count">{{
              $t('score.pageOf', { page: store.pageNumber, total: store.documentJob?.pageCount }) }}</span></p>
        <!-- 识别时用了图像增强（Adaptive），额外标注一句 -->
        <p v-if="store.job?.preprocessing === 'Adaptive'" class="enhancement-status">{{
          $t('score.enhancementUsed') }}</p>
      </div>
      <!-- 右侧操作区：保存、导出当前页或整份 PDF、打开或关闭检查器 -->
      <div class="document-actions">
        <!-- 保存：只有存在未保存改动且当前可编辑时才可点，快捷键 Ctrl/⌘+S -->
        <UButton v-if="store.revision" icon="i-lucide-check" :label="$t('score.save')" :loading="store.saving"
          :disabled="!store.dirty || !store.editable || store.clefSaveBlocked" :title="saveHint" aria-keyshortcuts="Control+S Meta+S"
          class="save-button" @click="store.save()" />
        <!-- 导出当前页标注 PDF；修订没就绪或有未保存改动时禁用 -->
        <UButton icon="i-lucide-download" :label="store.multiPage ? $t('score.exportPage') : $t('score.exportPdf')"
          color="neutral" variant="outline" :disabled="store.revision?.state !== 'Ready' || store.dirty"
          @click="store.download()" />
        <!-- 导出当前页标注图片：把同一版标注 PDF 渲染成 300 DPI PNG -->
        <UButton icon="i-lucide-image-down" :label="$t('score.exportImage')" color="neutral" variant="outline"
          :title="$t('score.exportImageHint')" :loading="store.imageExporting"
          :disabled="store.revision?.state !== 'Ready' || store.dirty || store.imageExporting"
          @click="store.exportImage()" />
        <!-- 多页时提供按页分组导出，每页仍生成独立 PNG -->
        <UButton v-if="store.multiPage" icon="i-lucide-images" :label="$t('score.groupExport')" color="neutral"
          variant="outline" :disabled="store.dirty || store.groupExporting" @click="groupOpen = true" />
        <!-- 多页时才有导出整份按钮：所有页就绪才能合并，已就绪则变成下载 -->
        <UButton v-if="store.multiPage" icon="i-lucide-files"
          :label="store.documentExport?.state === 'Ready' ? $t('score.downloadDocument') : store.documentExport?.state === 'Failed' ? $t('score.retryDocumentExport') : $t('score.exportDocument')"
          color="primary"
          :loading="store.documentExport?.state === 'Queued' || store.documentExport?.state === 'Processing'"
          :disabled="!allPagesReady || store.dirty || store.documentExport?.state === 'Queued' || store.documentExport?.state === 'Processing'"
          @click="store.documentExport?.state === 'Ready' ? store.downloadDocument() : store.exportDocument()" />
        <!-- 显示或隐藏右侧检查器 -->
        <UButton icon="i-lucide-sliders-horizontal" color="neutral" :variant="inspector ? 'soft' : 'ghost'"
          :aria-label="$t('score.toggleInspector')" @click="inspector = !inspector" />
      </div>
    </div>

    <!-- 识别操作条：重新识别当前页/选区、跳到未标注音符、手工补录和保存谱号改动 -->
    <RecognitionActions :score-view="scoreView" :unannotated-count="unannotatedCount" @next-unannotated="canvas?.nextUnannotated()" @add-note="beginAddNote" />

    <!-- 多页缩略导航：每页一个按钮，显示页码和该页的识别、排版状态 -->
    <PageNavigation />

    <!-- 任务运行、失败或取消时出现的状态卡：说明、取消、重试或换文件 -->
    <div v-if="store.processing || store.exporting || failed || store.job?.state === 'Cancelled'"
      class="processing-card glass" aria-live="polite">
      <div class="processing-symbol">
        <UIcon
          :name="failed ? 'i-lucide-circle-alert' : store.job?.state === 'Cancelled' ? 'i-lucide-pause' : 'i-lucide-loader-circle'"
          :class="{ spin: store.processing || store.exporting }" />
      </div>
      <div><strong>{{ stateText }}</strong>
        <p>{{ failed ? failureDescription : store.job?.state === 'Cancelled' ? $t('score.cancelledNote') :
          $t('score.processingNote')
          }}</p>
        <!-- 当前页的识别、排版两段进度；多页时与页码卡片同步，单页时补上逐页视图 -->
        <PagePhaseBars v-if="activePageProgress" class="processing-phases" :page="activePageProgress" />
      </div>
      <!-- 只有任务还在排队或处理中才给取消按钮 -->
      <UButton v-if="['Queued', 'Processing'].includes(store.job?.state ?? '')" :label="$t('score.cancelRecognition')"
        color="neutral" variant="ghost" @click="store.command('cancel')" />
      <!-- 可重试的失败或取消状态下给重试；不可恢复的错误不显示 -->
      <UButton
        v-if="!unsupportedInput && !deterministicFailure && ['Failed', 'Cancelled'].includes(store.job?.state ?? '')"
        :label="$t('score.retryRecognition')" color="neutral" variant="soft" @click="store.command('retry')" />
      <!-- 页数超限、加密这类问题，直接引导用户重新选文件 -->
      <UButton v-if="unsupportedInput" :label="$t('score.chooseAnother')" color="neutral" variant="soft"
        @click="emit('pick')" />
    </div>

    <!-- 编辑区两栏：左边纸张画布，右边检查器（窄屏时检查器变成抽屉） -->
    <div class="editor-layout" :class="{ 'show-inspector': inspector && scoreView === 'original' }">
      <!-- 左侧纸张面板：工具栏、页签、筛选器和画布 -->
      <section class="sheet-panel" :aria-label="$t('score.sheetAria')">
        <!-- 纸张工具栏：当前视图名称、页码、修订版本号、历史版本提示 -->
        <div class="sheet-toolbar glass">
          <!-- 左侧显示当前查看的是原文标注还是 MusicXML，以及修订版本号 -->
          <div class="sheet-toolbar-left"><span class="paper-icon">
              <UIcon name="i-lucide-file-music" />
            </span><span class="page-label">{{ scoreView ===
              'musicxml' ? 'MusicXML' : $t('score.overlay') }} <small>{{
                String(store.pageNumber).padStart(2, '0') }} / {{
                  String(store.documentJob?.pageCount ?? 1).padStart(2, '0') }}</small></span><span v-if="store.revision"
              class="version-tag">v{{ store.revision.version }}</span>
            <!-- 正在看历史版本时，给一个回到最新的快捷按钮 -->
            <UButton v-if="store.historical" size="xs" color="neutral" variant="soft" :label="$t('score.backToLatest')"
              @click="store.showVersion(store.job?.currentRevision ?? 1)" />
          </div>
          <!-- 撤销、重做和版本下拉：撤销只针对本地草稿，版本下拉用于查看已保存修订 -->
          <div class="sheet-toolbar-right">
            <!-- 撤销和重做按钮：能不能点由本地草稿历史决定 -->
            <UTooltip :text="$t('score.undoTitle')">
              <UButton icon="i-lucide-undo-2" color="neutral" variant="ghost" size="sm" :aria-label="$t('score.undo')"
                :disabled="!store.canUndo || !store.editable" @click="store.undo()" />
            </UTooltip>
            <UTooltip :text="$t('score.redoTitle')">
              <UButton icon="i-lucide-redo-2" color="neutral" variant="ghost" size="sm" :aria-label="$t('score.redo')"
                :disabled="!store.canRedo || !store.editable" @click="store.redo()" />
            </UTooltip><span class="toolbar-divider" />
            <!-- 版本下拉：选中旧版本会进入只读的历史查看模式 -->
            <USelect v-if="store.job?.currentRevision" :model-value="store.revision?.version" :items="versionItems"
              size="sm" :aria-label="$t('score.versionAria')" class="version-select"
              @update:model-value="store.showVersion(Number($event))" />
          </div>
        </div>
        <!-- 历史版本提示条：说明当前看到的是旧版本，不能编辑 -->
        <div v-if="store.historical" class="history-notice">
          <UIcon name="i-lucide-history" /> {{ $t('score.historyNotice') }}
        </div>
        <!-- 原文和 MusicXML 预览切换页签 -->
        <div v-if="store.revision" class="flex flex-wrap gap-2 px-4 py-3" role="group"
          :aria-label="$t('score.viewsAria')">
          <UTabs v-model="scoreViewMode" :items="scoreViewItems" :content="false" size="xs" class="shrink-0"
            :ui="{ trigger: 'text-[11px] px-3' }" />
        </div>
        <!-- 谱表、声部筛选，以及待手动放置数量按钮 -->
        <div v-if="store.revision && scoreView === 'original'" class="score-filters">
          <USelect v-model="staff" :items="staffOptions" size="sm" :aria-label="$t('score.selectStaff')" />
          <USelect v-model="voice" :items="voiceOptions" size="sm" :aria-label="$t('score.selectVoice')" />
          <!-- 辅助漏音候选与待手动放置的数字：放在画布上方，候选入口不能藏在检查器底部 -->
          <div v-if="store.pending || store.auxiliaryCandidates.length" class="ms-auto flex shrink-0 flex-wrap items-center justify-end gap-2">
            <UButton v-if="store.auxiliaryCandidates.length" color="warning" variant="soft" size="xs"
              class="shrink-0 whitespace-nowrap" :ui="{ base: 'text-[11px]' }" icon="i-lucide-search"
              :title="$t('score.auxiliaryChipHint')" @click="showAuxiliaryCandidates">
              {{ $t('score.auxiliaryChip', { count: store.auxiliaryCandidates.length }) }}
            </UButton>
            <UButton v-if="store.pending" color="warning" variant="soft" size="xs"
              class="shrink-0 whitespace-nowrap" :ui="{ base: 'text-[10px]' }" @click="canvas?.nextPending()">
              <span class="status-dot amber" /> {{ $t('score.pendingChip', { count: store.pending }) }}
            </UButton>
          </div>
        </div>
        <!-- 画布依赖浏览器 API（PDF.js、DOM 测量），所以只在客户端渲染 -->
        <ClientOnly>
          <!-- 服务端渲染阶段显示 fallback 里的加载文案 -->
          <!-- MusicXML 预览：用重新排版后的谱面展示，和原文画布互斥 -->
          <MusicXmlPreview v-if="scoreView === 'musicxml' && store.revision" :key="`${store.currentJobId}-${store.revision.version}`" :zoom="zoom" />
          <!-- 原谱画布；传入缩放、是否显示简谱、谱表与声部筛选 -->
          <ScoreCanvas v-else ref="canvas" :zoom="zoom" :labels="labels" :staff="staff" :voice="voice"
            :clef-labels="clefLabels" @add-note="onAddNote" /><template #fallback>
            <div class="preview-loading">{{ $t('score.loading') }}</div>
          </template>
        </ClientOnly>
        <!-- 底部视图工具条：简谱和原文切换、谱号标注开关、缩放按钮、整页适配 -->
        <ScoreViewDock v-model:zoom="zoom" v-model:labels="labels" v-model:clef-labels="clefLabels"
          :score-view="scoreView" :zoom-options="zoomOptions" :label-items="labelItems" />
      </section>
      <!-- 右侧检查器：改标注样式、换算简谱、修正音高、查看校对提醒 -->
      <ScoreInspector v-if="store.revision && scoreView === 'original'" :staff="staff" @place="canvas?.beginPlaceCurrent()"
        @pending="canvas?.nextPending()" @add-clef="beginAddClef" @close="inspector = false" />
    </div>
    <!-- 分组导出设置；页面状态不齐时由弹窗说明原因并禁用开始按钮 -->
    <GroupExportDialog v-model:open="groupOpen" :pages="store.pages" :exporting="store.groupExporting"
      :progress="store.groupExportProgress" @export="store.exportPageGroups" />
    <!-- 补录音高写入当前页草稿 -->
    <AddNoteDialog v-model:open="addOpen" :initial-pitch="addContext?.pitch ?? null" :position="addPosition"
      @confirm="confirmAdd" />
  </main>
</template>
