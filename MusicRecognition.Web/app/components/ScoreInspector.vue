<script setup lang="ts">
import type { Numbering, Pitch, Step } from '~~/shared/types/score'
import type { ClefIssue } from '~~/shared/types/clef'
import { clefEventStatus, clefTimelineSummary, isClefEventFlagged, type ClefValidationIssue } from '~/utils/clef'
// 右侧检查器（inspector）：校对时最常用的面板，显示并修改当前选中音符的相关信息。
// 它能改标注字号和颜色、设置简谱换算方式（固定 C 调或首调），并汇总校对提醒。
// 所有修改都写进 store 的草稿，点保存后才提交成新修订。
// 检查器只读 store，通过事件把放置、待处理、关闭等画布操作交给父组件。

const { t, locale } = useI18n()
const props = defineProps<{ staff?: string }>()
const emit = defineEmits<{ place: []; pending: []; close: []; 'add-clef': [] }>()
const store = useWorkspaceStore()
// 七个音名（白键）和五种升降记号：-2 重降、-1 降、0 还原、+1 升、+2 重升。
const steps: Step[] = ['C', 'D', 'E', 'F', 'G', 'A', 'B']
const alterations = computed(() => [{ label: t('inspector.alterDoubleFlat'), value: -2 }, { label: t('inspector.alterFlat'), value: -1 }, { label: t('inspector.alterNatural'), value: 0 }, { label: t('inspector.alterSharp'), value: 1 }, { label: t('inspector.alterDoubleSharp'), value: 2 }])
// 简谱换算的两种模式：固定 C 调（FixedC）和首调（MovableDo）。
const modes = computed(() => [{ label: t('inspector.modeFixedC'), value: 'FixedC' }, { label: t('inspector.modeMovableDo'), value: 'MovableDo' }])
// 音阶种类：大调（Major）和自然小调（NaturalMinor）。
const scales = computed(() => [{ label: t('inspector.major'), value: 'Major' }, { label: t('inspector.naturalMinor'), value: 'NaturalMinor' }])
// 字号选项：0 表示自动（按五线谱行距推荐），其余是具体点数（pt）。
const fontSizes = computed(() => [{ label: t('inspector.fontAuto'), value: 0 }, ...[3, 4, 5, 6, 7, 8, 10, 12, 16].map(value => ({ label: value + ' pt', value }))])
// 预设五种常用颜色，方便快速统一一份谱子的标注风格。
const colors = computed(() => [{ name: t('inspector.colorBlack'), value: '#000000' }, { name: t('inspector.colorGray'), value: '#475569' }, { name: t('inspector.colorBlue'), value: '#2563EB' }, { name: t('inspector.colorRed'), value: '#DC2626' }, { name: t('inspector.colorGreen'), value: '#15803D' }])
// 手动输入颜色的文本内容，以及校验失败时的错误提示。
const colorError = ref('')
const colorInput = ref('')
// Style controls edit the marquee selection when there is one, otherwise the whole page.
const targets = computed(() => store.styleTargets)
// 面板当前显示的样式：多选时取第一个目标的样式，否则取整页默认值。
const scope = computed(() => targets.value.length ? store.styleOf(targets.value[0]!) : store.draft.annotationStyle)
// 样式切换时同步十六进制输入框，并清掉上一次的报错。
watch(scope, value => { colorInput.value = value.color; colorError.value = '' }, { immediate: true })
// 修改字号：0 存成 null 表示自动；有选中目标就逐个覆盖，否则改整页默认。
function fontSize(value: number) {
  if (targets.value.length) store.setStyle({ fontSizePoints: value || null })
  else store.annotationStyle({ ...store.draft.annotationStyle, fontSizePoints: value || null })
}
// 校验并应用颜色：必须是 7 位 #RRGGBB，非法值直接忽略。
function color(value: string | undefined) {
  if (value?.length !== 7 || !/^#[0-9a-f]{6}$/i.test(value)) return
  if (targets.value.length) store.setStyle({ color: value.toUpperCase() })
  else store.annotationStyle({ ...store.draft.annotationStyle, color: value.toUpperCase() })
}
// 提交手动输入的色值：格式不对就在输入框下方提示错误。
function commitColor() {
  const value = colorInput.value
// 长度或字符不符合就报错；合法值再交给上面的 color 应用。
  if (value.length !== 7 || !/^#[0-9a-f]{6}$/i.test(value)) { colorError.value = t('inspector.colorError'); return }
  colorError.value = ''; color(value)
}
// 选中音符的当前音高：草稿里修正过的优先，否则用服务器识别值。
const currentPitch = computed(() => store.selectedId ? store.pitch(store.selectedId) : null)
const hasAnnotation = computed(() => store.annotations?.annotations.some(n => n.noteId === store.selectedId)
  || store.draft.addedNotes.some(note => note.id === store.selectedId))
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
const clefNotices = computed(() => (store.revision?.score.warnings ?? []).flatMap(warning => {
  const notice = parseClefNotice(warning)
  return notice ? [notice] : []
}))
// 人工修正选中音符的音名、八度或升降号，写入草稿。
function pitch(field: keyof Pitch, value: string | number) {
// 没有选中音符或拿不到音高时直接忽略。
  if (!store.selectedId || !currentPitch.value) return
  store.correct(store.selectedId, { ...currentPitch.value, [field]: value })
}
// 切换简谱换算模式。第一次切到首调时，默认补一条从第 1 小节起 C 大调的记录。
function mode(value: string) {
  store.numbering({ mode: value as Numbering['mode'], keys: value === 'MovableDo' ? (store.draft.numbering.keys.length ? store.draft.numbering.keys : [{ startMeasure: 1, tonic: { step: 'C', alter: 0, octave: 4 }, scale: 'Major' }]) : [] })
}
// 修改第 index 条调号记录：起始小节、主音音名、升降、八度或大小调。
// 先深拷贝一份再改，保证撤销历史拿到的是完整的新草稿。
function key(index: number, field: string, value: string | number) {
  const numbering = JSON.parse(JSON.stringify(store.draft.numbering)) as Numbering
// 找不到这一条记录就忽略，避免数组越界改错数据。
  const change = numbering.keys[index]; if (!change) return
  if (field === 'startMeasure') change.startMeasure = Number(value)
  else if (field === 'scale') change.scale = value as 'Major' | 'NaturalMinor'
  else change.tonic = { ...change.tonic, [field]: value }
  store.numbering(numbering)
}
// 追加一条转调记录：默认从上一段的下一小节开始，主音是 G 大调。
function addKey() {
  const numbering = JSON.parse(JSON.stringify(store.draft.numbering)) as Numbering
// 新记录的起始小节取上一条的下一个小节，避免两段调号重叠。
  numbering.keys.push({ startMeasure: (numbering.keys.at(-1)?.startMeasure ?? 1) + 1, tonic: { step: 'G', alter: 0, octave: 4 }, scale: 'Major' })
  store.numbering(numbering)
}
// 删除第 index 条转调记录，其余记录保持原顺序。
function removeKey(index: number) { store.numbering({ ...store.draft.numbering, keys: store.draft.numbering.keys.filter((_, i) => i !== index) }) }
</script>

<template>
<!-- 检查器面板：从上到下是标注外观、简谱换算、音符详情、校对摘要 -->
  <aside class="inspector glass" :aria-label="$t('inspector.aria')">
    <div class="inspector-title"><span><UIcon name="i-lucide-sliders-horizontal" /> {{ $t('inspector.title') }}</span><UButton class="inspector-close" icon="i-lucide-x" color="neutral" variant="ghost" :aria-label="$t('inspector.close')" @click="emit('close')" /></div>
    <div class="inspector-content">
<!-- 标注外观：字号和颜色；有选中音符时只改选中的，否则改整页默认 -->
      <section class="inspector-section annotation-appearance">
        <div class="section-label">{{ $t('inspector.appearance') }} <span class="section-label-en">APPEARANCE</span>
          <UBadge v-if="targets.length" color="neutral" variant="soft" size="sm" class="section-count ms-auto" :label="$t('inspector.selected', { count: targets.length })" />
        </div>
<!-- 字号选择：自动或 3~16 pt；谱面密集时用小字号 -->
        <UFormField :label="$t('inspector.size')" name="annotationFontSize" size="xs">
          <USelect :model-value="scope.fontSizePoints ?? 0" :items="fontSizes" :aria-label="$t('inspector.sizeAria')" :disabled="!store.editable" class="w-full" @update:model-value="fontSize(Number($event))" />
        </UFormField>
<!-- 颜色：预设色板、自定义取色器和手动输入十六进制 -->
        <UFormField :label="$t('inspector.color')" name="annotationColor" :error="colorError || false" class="mt-3" size="xs">
          <div class="flex items-center gap-2">
            <button v-for="swatch in colors" :key="swatch.value" type="button" class="color-swatch size-7 rounded-full border-2 border-default disabled:opacity-40" :style="{ backgroundColor: swatch.value, boxShadow: scope.color === swatch.value ? '0 0 0 2px var(--ui-bg-elevated), 0 0 0 4px var(--ui-primary)' : 'none' }" :aria-label="$t('inspector.swatchAria', { name: swatch.name })" :aria-pressed="scope.color === swatch.value" :disabled="!store.editable" @click="color(swatch.value)" />
            <UPopover>
              <UButton icon="i-lucide-palette" color="neutral" variant="soft" :aria-label="$t('inspector.customColor')" :disabled="!store.editable" />
              <template #content><UColorPicker :model-value="scope.color" format="hex" class="p-3" :disabled="!store.editable" @update:model-value="color" /></template>
            </UPopover>
          </div>
<!-- 手动输入 #RRGGBB；格式错误时显示校验提示 -->
          <UInput v-model="colorInput" :aria-label="$t('inspector.hexAria')" class="mt-3 w-full" :maxlength="7" :disabled="!store.editable" @change="commitColor" />
        </UFormField>
<!-- 选中的音符单独改过样式时，可以一键恢复成整页默认 -->
        <UButton v-if="targets.length && targets.some(id => store.styleOverridden(id))" icon="i-lucide-undo-2" size="xs" color="neutral" variant="ghost" :label="$t('inspector.resetStyle')" class="mt-2" :disabled="!store.editable" @click="store.resetStyle()" />
        <p class="field-help">{{ targets.length ? $t('inspector.scopeSelected') : $t('inspector.scopePage') }}{{ $t('inspector.sizeHelp') }}</p>
<!-- 自动字号下请求服务端重新排版，重新计算每个数字的大小和位置 -->
        <UButton v-if="!targets.length && scope.fontSizePoints === null" class="mt-2" icon="i-lucide-refresh-cw" size="xs" color="neutral" variant="soft"
          :label="$t('inspector.recalc')" :loading="store.saving" :disabled="!store.editable || store.dirty" @click="store.save(true)" />
        <p v-if="!targets.length && scope.fontSizePoints === null" class="field-help">{{ $t('inspector.recalcHint') }}</p>
      </section>
<!-- 简谱换算（numbering）：决定 do 固定为 C 还是跟着调号移动 -->
      <section class="inspector-section">
        <div class="section-label">{{ $t('inspector.numbering') }} <span class="section-label-en">NUMBERING</span></div>
<!-- 两种换算模式；切换后整页数字立即按新规则重算 -->
        <USelect :model-value="store.draft.numbering.mode" :items="modes" :aria-label="$t('inspector.modeAria')" :disabled="!store.editable" @update:model-value="mode(String($event))" />
        <p class="field-help">{{ store.draft.numbering.mode === 'FixedC' ? $t('inspector.fixedHelp') : $t('inspector.movableHelp') }}</p>
<!-- 首调模式下可以列出多条转调记录：从第几小节起换成什么调 -->
        <div v-for="(change, index) in store.draft.numbering.keys" :key="index" class="key-change">
          <div class="key-title"><span>{{ index ? $t('inspector.keyChange') : $t('inspector.startKey') }}</span><UButton v-if="index" icon="i-lucide-x" color="neutral" variant="ghost" size="xs" :aria-label="$t('inspector.removeKeyChange')" @click="removeKey(index)" /></div>
<!-- 转调从第几小节开始；第 1 小节那条不需要填 -->
          <UFormField v-if="index" :label="$t('inspector.keyStartMeasure')" size="xs">
            <UInput type="number" :min="2" :model-value="change.startMeasure" :aria-label="$t('inspector.keyStartMeasureAria')" :disabled="!store.editable" class="w-full" @update:model-value="key(index, 'startMeasure', Number($event))" />
          </UFormField>
<!-- 每条调号记录：主音音名、升降、八度，以及大调或自然小调 -->
          <div class="tonic-row"><USelect :model-value="change.tonic.step" :items="steps" :aria-label="$t('inspector.tonic')" :disabled="!store.editable" @update:model-value="key(index, 'step', String($event))" /><USelect :model-value="change.tonic.alter" :items="alterations" :aria-label="$t('inspector.tonicAlter')" :disabled="!store.editable" @update:model-value="key(index, 'alter', Number($event))" /><USelect :model-value="change.tonic.octave" :items="[2, 3, 4, 5, 6]" :aria-label="$t('inspector.tonicOctave')" :disabled="!store.editable" @update:model-value="key(index, 'octave', Number($event))" /></div>
          <USelect :model-value="change.scale" :items="scales" :aria-label="$t('inspector.scaleAria')" :disabled="!store.editable" @update:model-value="key(index, 'scale', String($event))" />
        </div>
<!-- 增加一段转调 -->
        <UButton v-if="store.draft.numbering.mode === 'MovableDo'" icon="i-lucide-plus" size="xs" color="neutral" variant="ghost" :label="$t('inspector.addKeyChange')" :disabled="!store.editable" @click="addKey" />
      </section>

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
<!-- 选中音符详情：显示音高和所在小节、谱表、声部，允许人工修正 -->
      <section class="inspector-section note-editor">
        <div class="section-label">{{ $t('inspector.noteDetails') }} <span class="section-label-en">NOTE DETAILS</span></div>
        <template v-if="store.selected && currentPitch">
<!-- 手工补录的音符带标记，便于和识别结果区分 -->
          <div v-if="store.selected.manual" class="mb-2"><UBadge color="neutral" variant="soft" size="sm" :label="$t('inspector.manualBadge')" /></div>
<!-- 当前音高写法：音名 + 升降号 + 八度，旁边是它的小节和声部信息 -->
          <div class="pitch-display"><span>{{ currentPitch.step }}<small>{{ currentPitch.alter > 0 ? '♯'.repeat(currentPitch.alter) : '♭'.repeat(-currentPitch.alter) }}</small><sub>{{ currentPitch.octave }}</sub></span><span class="note-meta">{{ $t('inspector.measure', { n: store.selected.measure }) }}<br>{{ $t('inspector.staffVoice', { staff: store.selected.staff, voice: store.selected.voice || $t('inspector.unassigned') }) }}</span></div>
<!-- 音名、八度、升降号三个下拉；改动记入草稿，保存后生成新修订 -->
          <div class="pitch-fields">
            <UFormField :label="$t('inspector.step')" size="xs">
              <USelect :model-value="currentPitch.step" :items="steps" :aria-label="$t('inspector.step')" :disabled="!store.editable" class="w-full" @update:model-value="pitch('step', String($event))" />
            </UFormField>
<!-- 八度范围 0~9，和领域层音高的合法范围一致 -->
            <UFormField :label="$t('inspector.octave')" size="xs">
              <USelect :model-value="currentPitch.octave" :items="[0, 1, 2, 3, 4, 5, 6, 7, 8, 9]" :aria-label="$t('inspector.octave')" :disabled="!store.editable" class="w-full" @update:model-value="pitch('octave', Number($event))" />
            </UFormField>
          </div>
          <UFormField :label="$t('inspector.accidental')" size="xs">
            <USelect :model-value="currentPitch.alter" :items="alterations" :aria-label="$t('inspector.accidental')" :disabled="!store.editable" class="w-full" @update:model-value="pitch('alter', Number($event))" />
          </UFormField>
<!-- 提示这个音符的音高被人工改过，和识别结果不同 -->
          <p v-if="store.draft.pitches[store.selected.id]" class="field-help accent-text">{{ $t('inspector.pitchChanged') }}</p>
<!-- 三个动作：手动放置数字、隐藏或显示数字、恢复自动排版位置 -->
          <div class="note-actions">
            <UButton icon="i-lucide-move" color="neutral" variant="soft" :label="$t('inspector.place')" :disabled="!store.editable || !hasAnnotation"
              aria-keyshortcuts="P" :title="$t('inspector.placeShortcut')" @click="emit('place')" />
            <UButton :icon="store.placement(store.selected.id)?.hidden ? 'i-lucide-eye' : 'i-lucide-eye-off'" color="neutral" variant="ghost"
              :label="store.placement(store.selected.id)?.hidden ? $t('inspector.show') : $t('inspector.hide')" :disabled="!store.editable" @click="store.hide(store.selected.id)" />
            <UButton icon="i-lucide-rotate-ccw" color="neutral" variant="ghost" :label="$t('inspector.auto')" :disabled="!store.editable" @click="store.automatic(store.selected.id)" />
            <UButton v-if="store.selected.manual" icon="i-lucide-trash-2" color="error" variant="ghost" :label="$t('inspector.removeNote')"
              :disabled="!store.editable" @click="store.removeManualNote(store.selected.id)" />
          </div>
          <p class="field-help">{{ $t('inspector.dragHelp') }}</p>
        </template>
<!-- 没选中音符时的占位提示，告诉用户点画布上的音符 -->
        <UEmpty v-else variant="naked" size="sm" icon="i-lucide-mouse-pointer-2" :title="$t('inspector.emptyTitle')"
          :ui="{ root: 'gap-2 p-0 pb-2', header: 'gap-1', title: 'text-[11px] font-normal text-muted', description: 'text-[10px] leading-5' }">
          <template #description>
            <span>{{ $t('inspector.emptyLine1') }}<br>{{ $t('inspector.emptyLine2') }}</span>
          </template>
        </UEmpty>
      </section>

<!-- 校对摘要：汇总三类警告数量，以及待手动放置和已隐藏的数量 -->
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
    </div>
  </aside>
</template>
