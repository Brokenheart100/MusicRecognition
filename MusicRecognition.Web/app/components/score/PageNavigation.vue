<script setup lang="ts">
// 多页缩略导航：每页一个卡片，显示页码、标注总数角标、整体阶段、未标识数量，以及识别和排版进度条。
import type { PageJob } from '~~/shared/types/score'
import { annotationCountText, liveUnannotatedCount, pageAnnotationCount, pageUnannotatedCount } from '~/utils/pageBadge'
import { pageProgress, percentDisplay, type PagePhaseProgress } from '~/utils/pageProgress'

const store = useWorkspaceStore()
const { t } = useI18n()
// 顶部汇总分别统计两段完成的页数：识别完成不等于排版完成。
const recognizedCount = computed(() => store.pages.filter(page => page.state === 'Ready').length)
const laidOutCount = computed(() => store.pages.filter(page => page.state === 'Ready' && page.exportState === 'Ready').length)
const totalCount = computed(() => store.documentJob?.pageCount ?? store.pages.length)

function pageStatus(page: PageJob) {
  return t(`pageStatus.${pageProgress(page).statusKey}`)
}
// 百分比短文案与卡片右侧的视觉数字保持一致；失败/取消/未知用状态文案，不能把红色满条读成 100%。
function percentLabel(phase: PagePhaseProgress) {
  const display = percentDisplay(phase)
  if (display.kind === 'percent') return display.text
  if (display.kind === 'failed') return t('pageProgress.failed')
  if (display.kind === 'cancelled') return t('pageProgress.cancelled')
  return t('pageProgress.pending')
}
// 角标计数：默认取该页当前修订保存的标注总数；当前页正在看最新修订且已有界面预览时，
// 跟随页头的实时数量（包含未保存的补录/删除），避免同一页出现两个不同的数字。
function pageCount(page: PageJob) {
  return pageAnnotationCount(page, {
    current: page.number === store.pageNumber && !store.historical,
    count: store.layoutPreview?.notes.length ?? null,
  })
}
// 未标识数量：后端按当前修订的排版指标给出（未识别/跳过的符头 + 待人工放置的标注）；
// 当前页正在编辑最新修订时，用与画布一致的实时计算（补放位置/补录/隐藏后立即变化）。
function pageUnannotated(page: PageJob) {
  const preview = page.number === store.pageNumber && !store.historical ? store.layoutPreview : null
  return pageUnannotatedCount(page, {
    current: !!preview,
    count: preview ? liveUnannotatedCount(preview.notes, preview.annotations.annotations, preview.draft) : null,
  })
}
// 每张卡片一次算好文案和状态，避免模板里重复遍历音符。
const cards = computed(() => store.pages.map(page => {
  const status = pageStatus(page)
  const progress = pageProgress(page)
  const count = pageCount(page)
  const unannotated = pageUnannotated(page)
  const baseAria = count === null
    ? t('score.pageAriaPending', { page: page.number, status })
    : unannotated === null
      ? t('score.pageAriaUnannotatedPending', { page: page.number, count, status })
      : t('score.pageAria', { page: page.number, count, unannotated, status })
  const progressAria = t('score.pageAriaProgress', {
    recognition: percentLabel(progress.recognition),
    layout: percentLabel(progress.layout),
  })
  return {
    page,
    status,
    countText: annotationCountText(count),
    countPending: count === null,
    countTitle: count === null ? t('score.pageNoteCountPending') : t('score.pageNoteCount', { count }),
    unannotatedText: unannotated === null ? t('score.pageUnannotatedPending') : t('score.pageUnannotated', { count: unannotated }),
    unannotatedTone: unannotated === null ? 'is-pending' : unannotated > 0 ? 'is-warning' : 'is-zero',
    unannotatedTitle: unannotated === null
      ? t('score.pageUnannotatedPendingTitle')
      : unannotated > 0 ? t('score.pageUnannotatedTitle', { count: unannotated }) : t('score.pageUnannotatedZeroTitle'),
    // 整页按钮的无障碍名称：页码、标注数、未标识数量、整体阶段和两段百分比，一次读清。
    ariaLabel: `${baseAria}${progressAria}`,
    failed: page.state === 'Failed' || page.exportState === 'Failed',
  }
}))
</script>

<template>
    <nav v-if="store.multiPage" class="page-navigation glass" :aria-label="$t('score.pageNavAria')">
      <div class="page-navigation-heading"><strong>{{ $t('score.pageNavTitle') }}</strong><span class="page-navigation-summary">{{
        $t('score.pageNavDone', {
          recognized: recognizedCount, laidOut: laidOutCount, total: totalCount
        })}}</span></div>
      <div class="page-navigation-list">
        <!-- 每页卡片：页码 + 标注总数角标 + 整体阶段 + 未标识数量 + 两条阶段进度条；点击切换到该页 -->
        <button v-for="card in cards" :key="card.page.id" type="button" class="page-navigation-item"
          :class="{ active: store.pageNumber === card.page.number, failed: card.failed }"
          :aria-current="store.pageNumber === card.page.number ? 'page' : undefined" :aria-label="card.ariaLabel"
          @click="store.selectPage(card.page.number)">
          <span class="page-navigation-head">
            <span class="page-navigation-number">{{ String(card.page.number).padStart(2, '0') }}</span>
            <!-- 角标只是计数，整页按钮的无障碍名称已包含标注数 -->
            <span class="page-navigation-count" :class="{ 'is-pending': card.countPending }" aria-hidden="true"
              :title="card.countTitle">{{ card.countText }}</span>
          </span>
          <span class="page-navigation-state">{{ card.status }}</span>
          <!-- 未标识数量：0 为中性，>0 用琥珀色提醒；尚未排版时为虚线占位 -->
          <span class="page-navigation-unannotated" :class="card.unannotatedTone" aria-hidden="true"
            :title="card.unannotatedTitle">{{ card.unannotatedText }}</span>
          <!-- 进度条是卡片的视觉补充；按钮的无障碍名称仍由页码、标注数、未标识数和整体阶段组成 -->
          <PagePhaseBars :page="card.page" decorative />
        </button>
      </div>
      <!-- 整份导出失败时显示错误码；否则显示导出说明 -->
      <p v-if="store.documentExport?.state === 'Failed'" class="page-export-error" role="alert">{{
        $t('score.exportFailed', { code: store.documentExport.errorCode }) }}</p>
      <p v-else class="page-export-hint">{{ $t('score.exportHint') }}</p>
    </nav>
</template>
