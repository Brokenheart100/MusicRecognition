<script setup lang="ts">
import type { ScoreView } from '~/composables/useScoreViewOptions'

// 底部视图工具条：简谱和原文切换、谱号文字标注开关、缩放按钮和整页适配。
const zoom = defineModel<number>('zoom', { required: true })
const labels = defineModel<boolean>('labels', { required: true })
const clefLabels = defineModel<boolean>('clefLabels', { required: true })
defineProps<{
  scoreView: ScoreView
  zoomOptions: { label: string; value: number }[]
  labelItems: { label: string; value: string }[]
}>()
// 把布尔值 labels 包装成下拉框用的字符串模型，set 时再转回布尔。
const labelMode = computed({
  get: () => labels.value ? 'numbered' : 'original',
  set: (value: string | number) => { labels.value = value === 'numbered' },
})
</script>

<template>
        <!-- 底部视图工具条：简谱和原文切换、缩放按钮、整页适配 -->
        <div class="view-dock glass">
          <UTabs v-if="scoreView === 'original'" v-model="labelMode" :items="labelItems" :content="false" size="xs"
            class="shrink-0" :ui="{ trigger: 'text-[10px]' }" />
          <!-- 谱号文字/状态标注默认关闭，谱号框和点选仍保留；打开后显示框内标记 -->
          <div v-if="scoreView === 'original'" class="clef-label-toggle" :title="$t('score.clefLabelsHint')">
            <USwitch v-model="clefLabels" size="sm" :aria-label="$t('score.clefLabels')" />
            <span @click="clefLabels = !clefLabels">{{ $t('score.clefLabels') }}</span>
          </div>
          <span class="toolbar-divider" />
          <!-- 缩放只影响画布显示比例，不改动标注坐标 -->
          <!-- 缩小、放大每次 25%，整页适配恢复 100% -->
          <UButton icon="i-lucide-minus" color="neutral" variant="ghost" size="sm" :aria-label="$t('score.zoomOut')"
            :disabled="zoom <= 50" @click="zoom = Math.max(50, zoom - 25)" />
          <USelect v-model.number="zoom" :items="zoomOptions" size="sm" variant="ghost" class="zoom-select"
            :aria-label="$t('score.zoomAria')"
            :ui="{ base: 'w-[78px] justify-center ps-1.5 pe-6 text-[10px]/4 text-[var(--ink-soft)] hover:bg-transparent focus:bg-transparent max-[700px]:text-[9px]', value: 'text-center text-[10px] text-[var(--ink-soft)]', trailing: 'pe-1.5' }" />
          <UButton icon="i-lucide-plus" color="neutral" variant="ghost" size="sm" :aria-label="$t('score.zoomIn')"
            :disabled="zoom >= 200" @click="zoom = Math.min(200, zoom + 25)" />
          <UButton icon="i-lucide-maximize" color="neutral" variant="ghost" size="sm" :aria-label="$t('score.fitPage')"
            @click="zoom = 100" />
        </div>
</template>
