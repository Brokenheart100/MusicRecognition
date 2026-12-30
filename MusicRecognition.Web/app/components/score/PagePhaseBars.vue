<script setup lang="ts">
// 单页的两段进度条：识别和排版。运行中显示后端实际上报的阶段百分比；
// 进度条使用 Nuxt UI 的 UProgress（内部为 Reka UI），不确定状态复用它的 swing 动画。
import { pageProgress, percentDisplay, type PagePhaseProgress, type PageProgressSnapshot } from '~/utils/pageProgress'

const props = withDefaults(defineProps<{
  page: PageProgressSnapshot
  // 放在整页按钮里时只作视觉补充，避免按钮内部出现额外的进度条无障碍节点。
  decorative?: boolean
}>(), { decorative: false })
const { t } = useI18n()

type ProgressColor = 'primary' | 'success' | 'error' | 'neutral'

function percentText(phase: PagePhaseProgress) {
  const display = percentDisplay(phase)
  if (display.kind === 'percent') return display.text
  if (display.kind === 'failed') return t('pageProgress.failed')
  if (display.kind === 'cancelled') return t('pageProgress.cancelled')
  return t('pageProgress.pending')
}
function phaseText(key: string) { return t(`pageStatus.${key}`) }
// 阶段色沿用 UProgress 的主题色：进行中主色、完成成功色、失败错误色；未开始/取消不显示填充。
function progressColor(phase: PagePhaseProgress): ProgressColor {
  if (phase.state === 'done') return 'success'
  if (phase.state === 'failed') return 'error'
  if (phase.state === 'processing') return 'primary'
  return 'neutral'
}
// 读屏时把阶段状态和真实百分比一起读出；失败/取消/未知只读状态，避免把 100% 当成成功。
function valueText(phase: PagePhaseProgress) {
  const status = phaseText(phase.ariaKey)
  return phase.value === null || phase.state === 'failed' || phase.state === 'cancelled' ? status : `${status} ${phase.value}%`
}
const phases = computed(() => {
  const progress = pageProgress(props.page)
  return [
    { key: 'recognition', label: t('pageProgress.recognition'), phase: progress.recognition, percent: percentText(progress.recognition), color: progressColor(progress.recognition) },
    { key: 'layout', label: t('pageProgress.layout'), phase: progress.layout, percent: percentText(progress.layout), color: progressColor(progress.layout) },
  ]
})
</script>

<template>
  <div class="page-phase-bars" :aria-hidden="decorative ? 'true' : undefined">
    <template v-for="row in phases" :key="row.key">
      <span class="page-phase-label" :class="`is-${row.phase.state}`" aria-hidden="true">{{ row.label }}</span>
      <!-- 真实进度按数量映射成 0–100；null 时 UProgress 自动进入不确定状态。
           用 getValueLabel/getValueText 提供阶段名与文案，替代外层手写的 aria 属性。 -->
      <UProgress class="page-phase-progress" :model-value="row.phase.value" :max="100" :color="row.color"
        size="sm" animation="swing"
        :get-value-label="decorative ? undefined : () => row.label"
        :get-value-text="decorative ? undefined : () => valueText(row.phase)" />
      <span class="page-phase-percent" :class="`is-${row.phase.state}`" aria-hidden="true">{{ row.percent }}</span>
    </template>
  </div>
</template>
