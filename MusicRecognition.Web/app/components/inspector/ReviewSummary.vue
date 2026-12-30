<script setup lang="ts">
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
// 辅助漏音候选清单已拆到 AuxiliaryCandidates.vue（候选筛选、选中定位、确认补录、忽略）。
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
        <AuxiliaryCandidates />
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
