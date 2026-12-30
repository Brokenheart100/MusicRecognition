<script setup lang="ts">
import type { ScoreView } from '~/composables/workspace/useScoreViewOptions'

// 识别操作条：重新识别当前页/选区、跳到未标注音符、手工补录和保存谱号改动。
const store = useWorkspaceStore()
defineProps<{ scoreView: ScoreView; unannotatedCount: number }>()
const emit = defineEmits<{ 'next-unannotated': []; 'add-note': [] }>()
</script>

<template>
    <div v-if="store.job" class="recognition-actions" role="group" :aria-label="$t('score.recognitionActionsAria')">
      <!-- 重新识别当前页：任务完成或存在未保存改动时会先弹确认 -->
      <UButton icon="i-lucide-refresh-cw" size="sm" color="neutral" variant="soft" :label="$t('score.rerecognizePage')"
        :loading="store.processing" :disabled="!store.currentJobId || store.processing || store.exporting"
        @click="store.rerecognizePage()" />
      <!-- 选中音符后出现：只重识别这些音符所在区域，区域外保持不变 -->
      <UButton v-if="store.selection.length" icon="i-lucide-scan-search" size="sm" color="warning" variant="soft"
        :label="$t('score.rerecognizeSelection', { count: store.selection.length })"
        :disabled="store.processing || store.exporting || store.revision?.state !== 'Ready'"
        @click="store.rerecognizeSelection()" />
      <!-- 有音符缺少简谱数字时出现，点击逐个跳转补标注 -->
      <UButton v-if="unannotatedCount" icon="i-lucide-list-checks" size="sm" color="warning" variant="soft"
        :label="$t('score.unannotatedAction', { count: unannotatedCount })"
        :disabled="store.processing || store.exporting" @click="emit('next-unannotated')" />
      <!-- 手工补录漏掉的音符：只在原文视图可用，点击后在画布上选位置 -->
      <UButton v-if="scoreView === 'original' && store.revision" icon="i-lucide-plus" size="sm" color="neutral"
        variant="soft" :label="$t('score.addNote')" :disabled="!store.editable" @click="emit('add-note')" />
      <!-- 有未保存的谱号改动时，在工作区也提供一键保存并重算 -->
      <UButton v-if="store.clefDirty" icon="i-lucide-refresh-cw" size="sm" color="primary" variant="soft"
        :label="$t('clef.saveAndRecompute')" :loading="store.saving" :disabled="!store.editable || store.clefSaveBlocked"
        @click="store.save()" />
    </div>
</template>
