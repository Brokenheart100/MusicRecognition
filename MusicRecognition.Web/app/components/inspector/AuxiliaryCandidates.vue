<script setup lang="ts">
// 辅助漏音扫描候选：Copisteria 检出而 Audiveris 未覆盖的音符头。
// 高置信候选已在识别阶段自动补录并排版，不再出现在这份清单；这里只展示低置信待确认项，
// 用户确认后复用现有手工补录草稿流程。
import { pitchText, type AuxiliaryCandidate } from '~/utils/score/auxiliaryCandidates'
const { t } = useI18n()
const store = useWorkspaceStore()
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
</template>
