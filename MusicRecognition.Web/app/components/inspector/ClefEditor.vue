<script setup lang="ts">
import type { ClefIssue } from '~~/shared/types/clef'
import { clefEventStatus, clefTimelineSummary, isClefEventFlagged, type ClefValidationIssue } from '~/utils/score/clef'
// 谱号编辑器：复核状态、事件列表、选中事件编辑、校验和保存重算。
// 只读写 store，新增谱号按钮通过事件交回检查器/画布处理。
const { t, locale } = useI18n()
const props = defineProps<{ staff?: string }>()
const emit = defineEmits<{ 'add-clef': [] }>()
const store = useWorkspaceStore()
// 谱号英文标识转成当前语言的名称；未知值原样显示，方便排查新谱号。
function clefName(kind: string | undefined) {
  const names: Record<string, string> = { treble: t('inspector.clefTreble'), bass: t('inspector.clefBass'), alto: t('inspector.clefAlto'), tenor: t('inspector.clefTenor'), baritone: t('inspector.clefBaritone') }
  return kind ? names[kind] ?? kind : t('inspector.clefUnknown')
}
const clefKindOptions = computed(() => ['treble', 'bass', 'alto', 'tenor'].map(value => ({ label: clefName(value), value })))
const clefSizeOptions = computed(() => [{ label: t('clef.sizeNormal'), value: 'normal' }, { label: t('clef.sizeSmall'), value: 'small' }])
// 当前谱表筛选下的谱号事件列表；排序后方便对照原谱逐项校对。
const clefList = computed(() => (store.clefTimeline?.staves ?? [])
  .filter(entry => !props.staff || props.staff === 'all' || String(entry.staff) === props.staff)
  .flatMap(entry => (entry.events ?? []).map(event => ({
    id: event.id, kind: event.kind, x: event.x, staff: entry.staff, system: entry.system,
    status: clefEventStatus(event), flagged: isClefEventFlagged(event),
  })))
  .sort((a, b) => a.system - b.system || a.staff - b.staff || a.x - b.x || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0)))
const flaggedClefCount = computed(() => clefList.value.filter(item => item.flagged).length)
const selectedClefStatus = computed(() => store.selectedClef ? clefEventStatus(store.selectedClef) : null)
const selectedClefNeedsConfirm = computed(() => selectedClefStatus.value === 'pending' || selectedClefStatus.value === 'low-confidence')
function clefStatusLabel(status: string | null) {
  if (status === 'manual') return t('clef.statusManual')
  if (status === 'pending') return t('clef.statusPending')
  if (status === 'low-confidence') return t('clef.statusLowConfidence')
  if (status === 'courtesy') return t('clef.statusCourtesy')
  return t('clef.statusAccepted')
}
const clefStatusHelp = computed(() => {
  const status = selectedClefStatus.value
  if (status === 'pending') return t('clef.statusPendingHint')
  if (status === 'low-confidence') return t('clef.statusLowConfidenceHint')
  if (status === 'courtesy') return t('clef.statusCourtesyHint')
  if (status === 'manual') return t('clef.statusManualHint')
  return t('clef.statusAcceptedHint')
})
const clefReviewStatusText = computed(() => {
  const status = store.clefReview?.status
  if (status === 'needs_review') return t('clef.reviewNeedsReview')
  if (status === 'blocked') return t('clef.reviewBlocked')
  return t('clef.reviewPass')
})
const clefReviewHint = computed(() => {
  const status = store.clefReview?.status
  if (status === 'needs_review') return t('clef.reviewNeedsReviewHint')
  if (status === 'blocked') return t('clef.reviewBlockedHint')
  return t('clef.reviewPassHint')
})
const clefResolutionText = computed(() => {
  const resolution = store.clefReview?.resolution
  return resolution ? t('clef.resolution', { resolved: resolution.resolved, changed: resolution.changed, unresolved: resolution.unresolved }) : ''
})
function formatClefTime(value: string) {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  try { return date.toLocaleString(locale.value || undefined) } catch { return value }
}
const clefChangeInfo = computed(() => {
  const change = store.clefChange
  if (!change) return ''
  return t('clef.lastChange', { operator: change.operator || '—', time: formatClefTime(change.recordedAt), before: clefTimelineSummary(change.before).events, after: clefTimelineSummary(change.after).events })
})
function clefReviewIssueText(reason: ClefIssue) {
  const staff = reason.staff ?? reason.staffInPart ?? '?'
  const kind = clefName(reason.kind ?? undefined)
  if (reason.code === 'unsupported_clef') return t('clef.reasonUnsupported', { staff, kind })
  if (reason.code === 'missing_start_clef') return t('clef.reasonMissingStart', { staff })
  if (reason.code === 'clef_conflict') return t('clef.reasonConflict', { staff, kind })
  if (reason.code === 'uncertain_clef_candidate') return t('clef.reasonUncertain', { staff, kind })
  if (reason.code === 'suspicious_clef_symbol') return t('clef.reasonSuspicious', { staff, kind })
  if (reason.code === 'blocked') return t('clef.reasonBlocked', { detail: String(reason.detail ?? reason.code) })
  return t('clef.reasonGeneric', { code: reason.code })
}
function clefValidationText(issue: ClefValidationIssue) {
  if (issue.code === 'missing-id') return t('clef.issueMissingId')
  if (issue.code === 'duplicate-id') return t('clef.issueDuplicateId')
  if (issue.code === 'duplicate-x') return t('clef.issueDuplicateX', { staff: issue.staff ?? 0, x: Number(issue.x ?? 0).toFixed(1) })
  if (issue.code === 'invalid-x' || issue.code === 'invalid-confidence') return t('clef.issueInvalidX')
  if (issue.code === 'x-out-of-page') return t('clef.issueXOutOfPage', { x: Number(issue.x ?? 0).toFixed(1), limit: Number(issue.limit ?? 0).toFixed(1) })
  if (issue.code === 'unsupported-kind') return t('clef.issueUnsupportedKind', { kind: clefName(issue.kind) })
  if (issue.code === 'invalid-size') return t('clef.issueInvalidSize')
  if (issue.code === 'courtesy-active') return t('clef.issueCourtesyActive')
  if (issue.code === 'active-spacing') return t('clef.issueActiveSpacing', { staff: issue.staff ?? 0, gap: Number(issue.x ?? 0).toFixed(0), limit: Number(issue.limit ?? 0).toFixed(1) })
  return issue.code
}
function setClefKind(value: string) { if (store.selectedClef) store.updateClefEvent(store.selectedClef.id, { kind: value }) }
function setClefSize(value: string) { if (store.selectedClef) store.updateClefEvent(store.selectedClef.id, { size: value }) }
function setClefCourtesy(value: boolean) { if (store.selectedClef) store.updateClefEvent(store.selectedClef.id, { courtesy: value }) }
const xInput = ref('')
const xError = ref('')
watch([() => store.selectedClef?.id, () => store.selectedClef?.x], ([, value]) => {
  xInput.value = typeof value === 'number' ? String(Math.round(value * 100) / 100) : ''
  xError.value = ''
}, { immediate: true })
function commitClefX() {
  const event = store.selectedClef
  if (!event) return
  const value = Number(xInput.value)
  if (!xInput.value.trim() || !Number.isFinite(value)) {
    xError.value = t('clef.invalidX')
    xInput.value = String(Math.round(event.x * 100) / 100)
    return
  }
  xError.value = ''
  store.updateClefEvent(event.id, { x: value })
}
</script>

<template>
<!-- 谱号事件（C5）：复核状态、事件列表、新增/编辑、校验和保存重算 -->
      <section class="inspector-section clef-editor">
        <div class="section-label">{{ $t('clef.title') }} <span class="section-label-en">CLEF</span>
          <UBadge v-if="flaggedClefCount" color="warning" variant="soft" size="sm" class="section-count ms-auto" :label="$t('clef.pendingBadge', { count: flaggedClefCount })" />
        </div>
<!-- 门禁复核状态与原因：有 ClefReview 时显示三态结果 -->
        <div v-if="store.clefReview" class="clef-review-status" :class="`status-${store.clefReview.status}`" role="status">
          <div class="clef-review-head"><span class="clef-status-dot" /><strong>{{ clefReviewStatusText }}</strong>
            <span class="clef-review-meta">{{ $t('clef.reviewMeta', { reasons: store.clefReview.reasons.length, pending: store.clefReview.pendingCandidates.length }) }}</span>
          </div>
          <p class="field-help">{{ clefReviewHint }}</p>
          <p v-if="clefResolutionText" class="field-help">{{ clefResolutionText }}</p>
          <ul v-if="store.clefReview.reasons.length" class="clef-issue-list">
            <li v-for="(reason, index) in store.clefReview.reasons.slice(0, 4)" :key="index">{{ clefReviewIssueText(reason) }}</li>
          </ul>
        </div>
<!-- 最近一次人工修改记录（operator / 时间 / 修改前后事件数） -->
        <p v-if="clefChangeInfo" class="field-help clef-change-info">{{ clefChangeInfo }}</p>
<!-- 当前谱表筛选下的事件列表：点击选中后在上方编辑 -->
        <div class="clef-event-list" role="group" :aria-label="$t('clef.listAria')">
          <button v-for="item in clefList" :key="item.id" type="button" class="clef-event-item"
            :class="[`is-${item.status}`, { 'is-selected': store.selectedClefId === item.id, 'is-flagged': item.flagged }]"
            :aria-pressed="store.selectedClefId === item.id" @click="store.selectClef(item.id)">
            <span class="clef-event-kind">{{ clefName(item.kind) }}</span>
            <span class="clef-event-meta">{{ $t('clef.eventMeta', { staff: item.staff, x: Math.round(item.x) }) }}</span>
            <span class="clef-event-status">{{ clefStatusLabel(item.status) }}</span>
            <span v-if="item.flagged" class="clef-event-flag" aria-hidden="true">!</span>
          </button>
          <p v-if="!clefList.length" class="field-help">{{ $t('clef.empty') }}</p>
        </div>
<!-- 新增谱号：进入画布点击模式，点击原谱位置后自动按最近谱表添加 -->
        <UButton icon="i-lucide-plus" size="xs" color="neutral" variant="soft" :label="$t('clef.addButton')" :disabled="!store.editable" @click="emit('add-clef')" />
<!-- 选中事件编辑：种类、大小、courtesy、x、确认与删除 -->
        <div v-if="store.selectedClef" class="clef-selected">
          <div class="clef-selected-head"><span>{{ $t('clef.selected') }}</span>
            <UBadge color="neutral" variant="soft" size="sm" :label="clefStatusLabel(selectedClefStatus)" />
          </div>
          <UFormField :label="$t('clef.kind')" size="xs" class="mt-3">
            <USelect :model-value="store.selectedClef.kind" :items="clefKindOptions" :aria-label="$t('clef.kindAria')" :disabled="!store.editable" class="w-full" @update:model-value="setClefKind(String($event))" />
          </UFormField>
          <div class="clef-fields">
            <UFormField :label="$t('clef.size')" size="xs">
              <USelect :model-value="store.selectedClef.size" :items="clefSizeOptions" :aria-label="$t('clef.sizeAria')" :disabled="!store.editable" class="w-full" @update:model-value="setClefSize(String($event))" />
            </UFormField>
            <UFormField :label="$t('clef.x')" size="xs" :error="xError || false">
              <UInput v-model="xInput" type="number" :aria-label="$t('clef.xAria')" :disabled="!store.editable" class="w-full" @change="commitClefX" />
            </UFormField>
          </div>
          <UCheckbox :model-value="store.selectedClef.courtesy" :label="$t('clef.courtesy')" :disabled="!store.editable" @update:model-value="setClefCourtesy(Boolean($event))" />
          <p class="field-help">{{ clefStatusHelp }}</p>
          <div class="clef-actions">
            <UButton v-if="selectedClefNeedsConfirm" icon="i-lucide-check" size="xs" color="primary" variant="soft" :label="$t('clef.confirm')" :disabled="!store.editable" @click="store.confirmClef(store.selectedClef.id)" />
            <UButton icon="i-lucide-trash-2" size="xs" color="error" variant="ghost" :label="$t('clef.remove')" :disabled="!store.editable" @click="store.removeClef(store.selectedClef.id)" />
          </div>
        </div>
        <p v-else class="field-help">{{ $t('clef.selectHint') }}</p>
<!-- 校验问题：有错误时列出全部原因，保存按钮禁用 -->
        <ul v-if="store.clefValidation.issues.length" class="clef-validation" role="alert">
          <li v-for="(issue, index) in store.clefValidation.issues" :key="index">{{ clefValidationText(issue) }}</li>
        </ul>
        <p v-else-if="store.clefDirty" class="field-help accent-text">{{ $t('clef.validationOk') }}</p>
<!-- 保存并重算：有谱号改动时突出显示，等待后端重算新修订 -->
        <UButton icon="i-lucide-refresh-cw" color="primary" variant="solid" class="clef-save" :label="$t('clef.saveAndRecompute')"
          :loading="store.saving" :disabled="!store.editable || !store.clefDirty || store.clefSaveBlocked || store.recomputing"
          :ui="{ base: 'w-full justify-center' }" @click="store.save()" />
        <p v-if="store.saving || store.recomputing" class="field-help" role="status">{{ store.saving ? $t('clef.saving') : $t('clef.recomputing') }}</p>
        <p v-else class="field-help">{{ $t('clef.saveHint') }}</p>
      </section>
</template>
