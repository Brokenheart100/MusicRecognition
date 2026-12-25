<script setup lang="ts">
// 单页的两段进度条：识别和排版。只展示页面状态能证明的里程碑；
// 进行中用流动光条表示“还在跑”，不猜测百分比。
import { pageProgress, type PageProgressSnapshot } from '~/utils/pageProgress'

const props = withDefaults(defineProps<{
  page: PageProgressSnapshot
  // 放在整页按钮里时只作视觉补充，避免按钮内部出现额外的进度条无障碍节点。
  decorative?: boolean
}>(), { decorative: false })
const { t } = useI18n()
const phases = computed(() => {
  const progress = pageProgress(props.page)
  return [
    { key: 'recognition', label: t('pageProgress.recognition'), phase: progress.recognition },
    { key: 'layout', label: t('pageProgress.layout'), phase: progress.layout },
  ]
})
function phaseText(key: string) { return t(`pageStatus.${key}`) }
</script>

<template>
  <div class="page-phase-bars" :aria-hidden="decorative ? 'true' : undefined">
    <template v-for="row in phases" :key="row.key">
      <span class="page-phase-label" :class="`is-${row.phase.state}`" aria-hidden="true">{{ row.label }}</span>
      <span class="page-phase-track" :class="`is-${row.phase.state}`" :role="decorative ? undefined : 'progressbar'"
        :aria-label="decorative ? undefined : row.label" :aria-valuemin="decorative ? undefined : 0"
        :aria-valuemax="decorative ? undefined : 100"
        :aria-valuenow="decorative || row.phase.value === null || row.phase.state === 'failed' ? undefined : row.phase.value"
        :aria-valuetext="decorative ? undefined : phaseText(row.phase.ariaKey)">
        <span class="page-phase-fill" :class="{ 'is-indeterminate': row.phase.value === null }"
          :style="row.phase.value === null ? undefined : { width: `${row.phase.value}%` }" />
      </span>
    </template>
  </div>
</template>
