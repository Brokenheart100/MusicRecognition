<script setup lang="ts">
import { pitchText, type AuxiliaryCandidate } from '~/utils/auxiliaryCandidates'
const { t } = useI18n()
const emit = defineEmits<{ pending: [] }>()
const store = useWorkspaceStore()
// 四类校对提醒：节奏无法确定、调号信息不完整、页眉区域的音高被拒绝、部分符头未能识别。
// 分别按警告文本的前缀或关键字统计数量，显示在面板底部。
const unresolvedRhythm = computed(() => store.revision?.score.warnings.filter(warning => warning.startsWith('unresolved-rhythm:')).length ?? 0)
const incompleteKeyHeads = computed(() => store.revision?.score.warnings.filter(warning => warning.startsWith('invalid-key-signature:')).length ?? 0)
const rejectedHeaderOctaves = computed(() => store.revision?.score.warnings.filter(warning => warning.includes(':header-outside-staff-region')).length ?? 0)
const unrecognizedHeads = computed(() => {
  const prefix = 'unrecognized-head:'
  return (store.revision?.score.warnings ?? []).reduce((count, warning) =>
    warning.startsWith(prefix) ? Math.max(count, Number(warning.slice(prefix.length)) || 0) : count, 0)
})
// 自动补检和 AI 谱号抽查的结果：前者可能跳过不确定段落，后者只提示、不改音高。
type ClefNotice = { measure: number; staff: number; kind: string; verdict: 'missing' | 'mismatch' | 'corrected' | 'skipped'; model?: string; grade: number; confidence: number; score: number; confirmed: boolean; skipped: number }
// 三类谱号警告都是结构化文本（clef-xxx:key=value;...），这里拆成界面能直接用的字段。
// clef-corrected 表示已按补认到的谱号重算音高；clef-missing 表示把握不足、该段已跳过标注；clef-review 表示 AI 抽查觉得原谱号可疑。
function parseClefNotice(warning: string): ClefNotice | null {
  const prefix = warning.startsWith('clef-corrected:') ? 'clef-corrected:' : warning.startsWith('clef-review:') ? 'clef-review:' : warning.startsWith('clef-missing:') ? 'clef-missing:' : null
  if (!prefix) return null
  const fields: Record<string, string> = {}
  for (const part of warning.slice(prefix.length).split(';')) {
    const [key, value] = part.split('=')
    if (key && value !== undefined) fields[key] = value
  }
  const corrected = prefix === 'clef-corrected:'
  const skipped = prefix === 'clef-missing:'
  const measure = Number(fields.measure)
  const staff = Number(fields.staff)
  const kind = fields.kind || fields.engine
  if (!Number.isInteger(measure) || !Number.isInteger(staff) || !kind) return null
  return {
    measure, staff, kind,
    verdict: corrected ? 'corrected' : skipped ? 'skipped' : fields.verdict === 'mismatch' ? 'mismatch' : 'missing',
    model: fields.model,
    grade: Number(fields.grade) || 0,
    confidence: Number(fields.confidence) || 0,
    score: Number(fields.score) || 0,
    confirmed: fields.confirmed === '1',
    skipped: Number(fields.skipped) || 0,
  }
}
// 谱号英文标识转成当前语言的名称；未知值原样显示，方便排查新谱号。
function clefName(kind: string | undefined) {
  const names: Record<string, string> = { treble: t('inspector.clefTreble'), bass: t('inspector.clefBass'), alto: t('inspector.clefAlto'), tenor: t('inspector.clefTenor'), baritone: t('inspector.clefBaritone') }
  return kind ? names[kind] ?? kind : t('inspector.clefUnknown')
}
// 把结构化提示翻成一句人话：是“根本没谱号”还是“谱号认错了”。
function clefMessage(notice: ClefNotice) {
  const values = { measure: notice.measure, staff: notice.staff + 1, kind: clefName(notice.kind), engine: clefName(notice.kind), grade: notice.grade.toFixed(2), confidence: notice.confidence.toFixed(2), score: notice.score.toFixed(2), count: notice.skipped }
  if (notice.verdict === 'corrected') return t('inspector.clefCorrected', values)
  if (notice.verdict === 'skipped') return t('inspector.clefSkipped', values)
  return notice.verdict === 'mismatch'
    ? t('inspector.clefReviewMismatch', { ...values, model: clefName(notice.model) })
    : t('inspector.clefReviewMissing', values)
}
// 选中提示对应的小节与谱表，方便整段核对。
function selectClefSpot(notice: ClefNotice) { store.selectStaffMeasure(notice.measure, notice.staff) }
const clefNotices = computed(() => (store.revision?.score.warnings ?? []).flatMap(warning => {
  const notice = parseClefNotice(warning)
  return notice ? [notice] : []
}))
// 辅助漏音扫描候选：Copisteria 检出而 Audiveris 未覆盖的音符头。
// 高置信候选已在识别阶段自动补录并排版，不再出现在这份清单；这里只展示低置信待确认项，
// 用户确认后复用现有手工补录草稿流程。
const auxiliaryCandidates = computed(() => store.auxiliaryCandidates)
// 一页候选较多时（如 Guren 第 2 页 67 个），按小节筛选能直接跳到 D 段等目标位置，不用翻完整张清单。
const candidateMeasure = ref<'all' | number>('all')
const candidateMeasures = computed(() => {
  const counts = new Map<number, number>()
  for (const candidate of auxiliaryCandidates.value) counts.set(candidate.measure, (counts.get(candidate.measure) ?? 0) + 1)
  return [...counts.entries()].sort((a, b) => a[0] - b[0]).map(([measure, count]) => ({ measure, count }))
})
const visibleAuxiliaryCandidates = computed(() => candidateMeasure.value === 'all' ? auxiliaryCandidates.value : auxiliaryCandidates.value.filter(candidate => candidate.measure === candidateMeasure.value))
watch(candidateMeasures, options => {
  if (candidateMeasure.value !== 'all' && !options.some(option => option.measure === candidateMeasure.value)) candidateMeasure.value = 'all'
})
function auxiliaryMeta(candidate: AuxiliaryCandidate) {
  const params = { measure: candidate.measure, staff: candidate.staffInPart + 1 }
  return candidate.confidence === undefined
    ? t('inspector.auxiliaryNoteMeta', params)
    : t('inspector.auxiliaryNoteMetaConfidence', { ...params, confidence: Math.round(candidate.confidence * 100) })
}
function selectAuxiliarySpot(candidate: AuxiliaryCandidate) { store.selectStaffMeasure(candidate.measure, candidate.staffInPart) }
function addAuxiliaryCandidate(candidate: AuxiliaryCandidate) {
  store.addManualNote({ x: candidate.x, y: candidate.y, measure: candidate.measure, part: candidate.part, staff: candidate.staff, voice: candidate.voice, system: candidate.system, pitch: candidate.pitch })
}
function ignoreAuxiliary(id: string) { store.ignoreAuxiliary(id) }
</script>

<template>
      <section class="review-summary">
        <div><UIcon name="i-lucide-scan-eye" /><span>{{ $t('inspector.reviewTitle') }}</span></div>
        <p>{{ $t('inspector.reviewText') }}</p>
        <p v-if="unresolvedRhythm" role="status">{{ $t('inspector.unresolvedRhythm', { count: unresolvedRhythm }) }}</p>
        <p v-if="unrecognizedHeads" role="status">{{ $t('inspector.unrecognizedHeads', { count: unrecognizedHeads }) }}</p>
        <p v-if="incompleteKeyHeads" role="status">{{ $t('inspector.incompleteKey', { count: incompleteKeyHeads }) }}</p>
        <p v-if="rejectedHeaderOctaves" role="status">{{ $t('inspector.rejectedHeader', { count: rejectedHeaderOctaves }) }}</p>
<!-- AI 谱号抽查：只提示可疑谱号，不自动改音高 -->
        <details v-if="clefNotices.length" class="clef-review">
          <summary>{{ $t('inspector.clefReview', { count: clefNotices.length }) }}</summary>
          <p class="clef-review-hint">{{ $t('inspector.clefReviewHint') }}</p>
          <ul>
            <li v-for="(notice, index) in clefNotices" :key="index">
              <span>{{ clefMessage(notice) }}</span>
              <UButton size="xs" color="neutral" variant="soft" :label="$t('inspector.selectSegment')" :disabled="!store.editable" @click="selectClefSpot(notice)" />
            </li>
          </ul>
        </details>
<!-- 辅助漏音扫描候选：只提示并等待确认，点击补录才写入当前草稿 -->
        <details v-if="auxiliaryCandidates.length" open class="clef-review auxiliary-notes">
          <summary>
            <span class="auxiliary-heading-icon" aria-hidden="true"><UIcon name="i-lucide-scan-search" /></span>
            <span class="auxiliary-heading-text">
              <span class="auxiliary-heading-title">
                {{ $t('inspector.auxiliaryNotesTitle') }}
                <span class="auxiliary-count">{{ auxiliaryCandidates.length }}</span>
              </span>
              <span class="auxiliary-heading-sub">{{ $t('inspector.auxiliaryScanSource') }}</span>
            </span>
            <UIcon name="i-lucide-chevron-down" class="auxiliary-chevron" aria-hidden="true" />
          </summary>
          <p class="auxiliary-hint">{{ $t('inspector.auxiliaryNotesHint') }}</p>
<!-- 候选较多时用两列小节筛选（如 Guren 第 2 页 67 条）；选中小节后只显示该小节候选 -->
          <div v-if="candidateMeasures.length > 1" class="auxiliary-filter">
            <div class="auxiliary-filter-head">
              <span>{{ $t('inspector.auxiliaryMeasureFilterShort') }}</span>
              <span>{{ $t('inspector.auxiliaryMeasureCount', { count: candidateMeasures.length }) }}</span>
            </div>
            <div class="auxiliary-measures" role="group" :aria-label="$t('inspector.auxiliaryMeasureFilter')">
              <button type="button" class="auxiliary-measure-chip" :class="{ 'is-active': candidateMeasure === 'all' }" :aria-pressed="candidateMeasure === 'all'" :aria-label="$t('inspector.auxiliaryAllMeasures', { count: auxiliaryCandidates.length })" @click="candidateMeasure = 'all'">
                <span class="auxiliary-measure-label">{{ $t('inspector.auxiliaryAllLabel') }}</span>
                <span class="auxiliary-measure-count">{{ auxiliaryCandidates.length }}</span>
              </button>
              <button v-for="option in candidateMeasures" :key="option.measure" type="button" class="auxiliary-measure-chip" :class="{ 'is-active': candidateMeasure === option.measure }" :aria-pressed="candidateMeasure === option.measure" :aria-label="$t('inspector.auxiliaryMeasureChip', { measure: option.measure, count: option.count })" @click="candidateMeasure = option.measure">
                <span class="auxiliary-measure-label">{{ $t('inspector.auxiliaryMeasureLabel', { measure: option.measure }) }}</span>
                <span class="auxiliary-measure-count">{{ option.count }}</span>
              </button>
            </div>
          </div>
<!-- 候选行放进有最大高度的 UScrollArea：标题、说明、筛选和小节按钮固定，只有候选行滚动；切换小节时回到顶部。 -->
          <div class="auxiliary-candidate-scroll">
            <UScrollArea :key="candidateMeasure" :shadow="{ size: 14 }" class="auxiliary-candidate-scroll-area" role="region" tabindex="0" :aria-label="$t('inspector.auxiliaryNotes', { count: visibleAuxiliaryCandidates.length })">
              <ul class="auxiliary-note-list">
                <li v-for="candidate in visibleAuxiliaryCandidates" :key="candidate.id" class="auxiliary-note-row">
                  <div class="auxiliary-note-head">
                    <span class="auxiliary-note-meta">{{ auxiliaryMeta(candidate) }}</span>
                    <span class="auxiliary-note-pitch">{{ pitchText(candidate.pitch) }}</span>
                  </div>
                  <div class="auxiliary-note-actions">
                    <button type="button" class="auxiliary-btn auxiliary-btn-select" :disabled="!store.editable" :title="$t('inspector.selectSegment')" :aria-label="$t('inspector.selectSegment')" @click="selectAuxiliarySpot(candidate)">{{ $t('inspector.auxiliarySelectShort') }}</button>
                    <button type="button" class="auxiliary-btn auxiliary-btn-primary" :disabled="!store.editable" :title="$t('inspector.auxiliaryConfirm')" :aria-label="$t('inspector.auxiliaryConfirm')" @click="addAuxiliaryCandidate(candidate)"><UIcon name="i-lucide-plus" class="size-3" aria-hidden="true" /><span>{{ $t('inspector.auxiliaryConfirmShort') }}</span></button>
                    <button type="button" class="auxiliary-btn auxiliary-btn-quiet" :title="$t('inspector.auxiliaryIgnore')" @click="ignoreAuxiliary(candidate.id)">{{ $t('inspector.auxiliaryIgnore') }}</button>
                  </div>
                </li>
              </ul>
            </UScrollArea>
          </div>
        </details>
<!-- 待手动放置的数字还有几个；点击跳到画布逐个处理 -->
        <UButton v-if="store.pending" color="warning" variant="soft" size="xs" class="mt-3"
          :ui="{ base: 'w-full justify-start py-2.5' }" @click="emit('pending')">
          <span class="status-dot amber" /> {{ $t('inspector.pendingButton', { count: store.pending }) }}
          <UIcon name="i-lucide-arrow-up-right" class="ms-auto size-3.5" />
        </UButton>
<!-- 被隐藏的数字数量 -->
        <UBadge v-if="store.hiddenCount" color="neutral" variant="soft" size="sm" class="mt-3"
          :label="$t('inspector.hidden', { count: store.hiddenCount })" />
      </section>
</template>

<style scoped>
/* 疑似漏音校对卡片。浅色主题的局部颜色变量都在这里；暗色由 clef-workbench.css 覆盖同一组变量。 */
.review-summary > details.auxiliary-notes {
  --aux-panel-bg: linear-gradient(180deg, #fffdf8 0%, #ffffff 46%, #fbfcfe 100%);
  --aux-panel-border: #ece6da;
  --aux-panel-shadow: 0 1px 2px #3038540a, 0 10px 24px -18px #3038542b;
  --aux-title: #262b3a;
  --aux-text: #586379;
  --aux-muted: #6d778c;
  --aux-amber: #a8640c;
  --aux-amber-soft: #fff3dd;
  --aux-amber-border: #efd19a;
  --aux-amber-solid: #b6700e;
  --aux-amber-on-solid: #fffaf2;
  --aux-chip-bg: #ffffff;
  --aux-chip-border: #e7eaf1;
  --aux-chip-text: #556076;
  --aux-chip-count-bg: #eef1f6;
  --aux-chip-count-text: #5f6a81;
  --aux-chip-hover-border: #cfd6e4;
  --aux-scroll-bg: #f5f6fa;
  --aux-scroll-border: #e6e9f1;
  --aux-card-bg: #ffffff;
  --aux-card-border: #e9ecf3;
  --aux-card-shadow: 0 1px 2px #26304d0a;
  --aux-card-hover-border: #d4dbea;
  --aux-pitch-bg: #f0f2f7;
  --aux-pitch-text: #2c3348;
  --aux-pitch-border: #e3e7f0;
  --aux-btn-bg: #ffffff;
  --aux-btn-border: #e0e5ee;
  --aux-btn-text: #4b566e;
  --aux-btn-hover-bg: #f5f7fb;
  --aux-primary-bg: #eef0ff;
  --aux-primary-border: #cfd4ff;
  --aux-primary-text: #4b53c4;
  --aux-primary-hover-bg: #e3e7ff;
  --aux-quiet-text: #677288;
  --aux-quiet-hover-bg: #eef1f6;
  --aux-quiet-hover-text: #414b62;
  --aux-scrollbar: #c5cad7;
  --aux-focus: #5961ce;
  margin-top: 14px;
  padding: 10px;
  border: 1px solid var(--aux-panel-border);
  border-radius: 14px;
  background: var(--aux-panel-bg);
  box-shadow: var(--aux-panel-shadow);
}
/* 标题行：琥珀色扫描图标 + 标题/数量 + 素材来源；右侧自绘折叠箭头，不用浏览器默认三角。 */
.review-summary > details.auxiliary-notes > summary {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 0;
  list-style: none;
  cursor: pointer;
  user-select: none;
  color: var(--aux-title);
  border-radius: 9px;
}
.review-summary > details.auxiliary-notes > summary::-webkit-details-marker { display: none; }
.review-summary > details.auxiliary-notes > summary:focus-visible {
  outline: 2px solid var(--aux-focus);
  outline-offset: 3px;
}
.review-summary > details.auxiliary-notes .auxiliary-heading-icon {
  flex: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border: 1px solid var(--aux-amber-border);
  border-radius: 9px;
  background: var(--aux-amber-soft);
  color: var(--aux-amber);
  font-size: 15px;
}
.review-summary > details.auxiliary-notes .auxiliary-heading-text {
  flex: 1 1 auto;
  display: flex;
  flex-direction: column;
  gap: 1px;
  min-width: 0;
}
.review-summary > details.auxiliary-notes .auxiliary-heading-title {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  color: var(--aux-title);
  font-size: 12px;
  font-weight: 600;
  line-height: 1.35;
  letter-spacing: .01em;
}
.review-summary > details.auxiliary-notes .auxiliary-count {
  flex: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 21px;
  height: 17px;
  padding: 0 6px;
  border: 1px solid var(--aux-amber-border);
  border-radius: 999px;
  background: var(--aux-amber-soft);
  color: var(--aux-amber);
  font-size: 10px;
  font-weight: 600;
  line-height: 1;
  letter-spacing: 0;
  font-variant-numeric: tabular-nums;
}
.review-summary > details.auxiliary-notes .auxiliary-heading-sub {
  overflow: hidden;
  color: var(--aux-muted);
  font-size: 9.5px;
  line-height: 1.35;
  letter-spacing: .025em;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.review-summary > details.auxiliary-notes .auxiliary-chevron {
  flex: none;
  color: var(--aux-muted);
  font-size: 14px;
  transition: transform .18s ease;
}
.review-summary > details.auxiliary-notes:not([open]) .auxiliary-chevron { transform: rotate(-90deg); }
.review-summary > details.auxiliary-notes .auxiliary-hint {
  margin: 7px 0 9px;
  color: var(--aux-text);
  font-size: 10.5px;
  line-height: 1.65;
}
/* 按小节筛选：小标题 + 两列等宽胶囊；选中项用琥珀色，数量做成小徽标。 */
.review-summary > details.auxiliary-notes .auxiliary-filter { margin: 0 0 8px; }
.review-summary > details.auxiliary-notes .auxiliary-filter-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 4px;
  padding: 0 1px;
  color: var(--aux-muted);
  font-size: 9.5px;
  line-height: 1.35;
  letter-spacing: .03em;
}
.review-summary > details.auxiliary-notes .auxiliary-measures {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 4px;
}
.review-summary > details.auxiliary-notes .auxiliary-measure-chip {
  appearance: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 4px;
  min-width: 0;
  height: 24px;
  margin: 0;
  padding: 0 5px 0 8px;
  border: 1px solid var(--aux-chip-border);
  border-radius: 7px;
  background: var(--aux-chip-bg);
  color: var(--aux-chip-text);
  font: inherit;
  font-size: 10px;
  line-height: 1;
  text-align: left;
  cursor: pointer;
  transition: background-color .15s ease, border-color .15s ease, color .15s ease;
}
.review-summary > details.auxiliary-notes .auxiliary-measure-chip:hover {
  border-color: var(--aux-chip-hover-border);
  color: var(--aux-title);
}
.review-summary > details.auxiliary-notes .auxiliary-measure-chip:focus-visible {
  outline: 2px solid var(--aux-focus);
  outline-offset: 1px;
}
.review-summary > details.auxiliary-notes .auxiliary-measure-label {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.review-summary > details.auxiliary-notes .auxiliary-measure-count {
  flex: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 17px;
  height: 15px;
  padding: 0 4px;
  border-radius: 5px;
  background: var(--aux-chip-count-bg);
  color: var(--aux-chip-count-text);
  font-size: 9.5px;
  font-weight: 600;
  line-height: 1;
  font-variant-numeric: tabular-nums;
}
.review-summary > details.auxiliary-notes .auxiliary-measure-chip.is-active {
  border-color: var(--aux-amber-border);
  background: var(--aux-amber-soft);
  color: var(--aux-amber);
  font-weight: 600;
}
.review-summary > details.auxiliary-notes .auxiliary-measure-chip.is-active .auxiliary-measure-count {
  background: var(--aux-amber-solid);
  color: var(--aux-amber-on-solid);
}
/* 候选滚动区：内凹的浅槽 + 一张张独立小卡片；滚动条、上下渐隐遮罩都收在槽内。 */
.review-summary > details.auxiliary-notes .auxiliary-candidate-scroll {
  border: 1px solid var(--aux-scroll-border);
  border-radius: 12px;
  background: var(--aux-scroll-bg);
}
.review-summary > details.auxiliary-notes .auxiliary-candidate-scroll-area {
  max-height: min(21rem, 46dvh);
  border-radius: inherit;
  scrollbar-width: thin;
  scrollbar-color: var(--aux-scrollbar) transparent;
}
.review-summary > details.auxiliary-notes .auxiliary-candidate-scroll-area:focus-visible {
  outline: 2px solid var(--aux-focus);
  outline-offset: 1px;
}
.review-summary > details.auxiliary-notes .auxiliary-note-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin: 0;
  padding: 5px 6px;
}
.review-summary > details.auxiliary-notes .auxiliary-note-row {
  display: flex;
  flex-direction: column;
  align-items: stretch;
  justify-content: flex-start;
  gap: 4px;
  margin: 0;
  padding: 6px 8px;
  border: 1px solid var(--aux-card-border);
  border-radius: 9px;
  background: var(--aux-card-bg);
  box-shadow: var(--aux-card-shadow);
  color: var(--aux-text);
  transition: border-color .15s ease;
}
.review-summary > details.auxiliary-notes .auxiliary-note-row:hover { border-color: var(--aux-card-hover-border); }
.review-summary > details.auxiliary-notes .auxiliary-note-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  min-width: 0;
}
.review-summary > details.auxiliary-notes .auxiliary-note-meta {
  flex: 0 1 auto;
  min-width: 0;
  overflow: hidden;
  color: var(--aux-muted);
  font-size: 10px;
  line-height: 1.4;
  letter-spacing: .01em;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.review-summary > details.auxiliary-notes .auxiliary-note-pitch {
  flex: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 30px;
  height: 18px;
  padding: 0 6px;
  border: 1px solid var(--aux-pitch-border);
  border-radius: 6px;
  background: var(--aux-pitch-bg);
  color: var(--aux-pitch-text);
  font-size: 10px;
  font-weight: 600;
  line-height: 1;
  letter-spacing: .01em;
  font-variant-numeric: tabular-nums;
}
/* 每张卡片一行操作：选中/忽略按内容宽度，确认补录占满剩余宽度，窄面板和英文也不会截断。 */
.review-summary > details.auxiliary-notes .auxiliary-note-actions {
  display: flex;
  align-items: center;
  gap: 4px;
}
.review-summary > details.auxiliary-notes .auxiliary-btn {
  appearance: none;
  flex: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 3px;
  height: 25px;
  margin: 0;
  padding: 0 8px;
  border: 1px solid var(--aux-btn-border);
  border-radius: 8px;
  background: var(--aux-btn-bg);
  color: var(--aux-btn-text);
  font: inherit;
  font-size: 10.5px;
  font-weight: 500;
  line-height: 1;
  white-space: nowrap;
  cursor: pointer;
  transition: background-color .15s ease, border-color .15s ease, color .15s ease;
}
.review-summary > details.auxiliary-notes .auxiliary-btn > span { flex: none; }
.review-summary > details.auxiliary-notes .auxiliary-btn:hover:not(:disabled) {
  border-color: var(--aux-chip-hover-border);
  background: var(--aux-btn-hover-bg);
  color: var(--aux-title);
}
.review-summary > details.auxiliary-notes .auxiliary-btn:focus-visible {
  outline: 2px solid var(--aux-focus);
  outline-offset: 1px;
}
.review-summary > details.auxiliary-notes .auxiliary-btn:disabled {
  opacity: .45;
  cursor: not-allowed;
}
.review-summary > details.auxiliary-notes .auxiliary-btn-primary {
  flex: 1 1 auto;
  min-width: 0;
  border-color: var(--aux-primary-border);
  background: var(--aux-primary-bg);
  color: var(--aux-primary-text);
  font-weight: 600;
}
.review-summary > details.auxiliary-notes .auxiliary-btn-primary:hover:not(:disabled) {
  border-color: var(--aux-primary-border);
  background: var(--aux-primary-hover-bg);
  color: var(--aux-primary-text);
}
.review-summary > details.auxiliary-notes .auxiliary-btn-quiet {
  border-color: transparent;
  background: transparent;
  color: var(--aux-quiet-text);
}
.review-summary > details.auxiliary-notes .auxiliary-btn-quiet:hover:not(:disabled) {
  border-color: transparent;
  background: var(--aux-quiet-hover-bg);
  color: var(--aux-quiet-hover-text);
}
@media (prefers-reduced-motion: reduce) {
  .review-summary > details.auxiliary-notes .auxiliary-chevron,
  .review-summary > details.auxiliary-notes .auxiliary-measure-chip,
  .review-summary > details.auxiliary-notes .auxiliary-note-row,
  .review-summary > details.auxiliary-notes .auxiliary-btn { transition: none; }
}
</style>
