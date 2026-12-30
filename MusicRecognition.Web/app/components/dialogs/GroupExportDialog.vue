<script setup lang="ts">
// 分组导出：把多页按固定页数拆组，逐页生成 PNG；页面状态不齐时只显示原因，不发起下载。
import type { PageJob } from '~~/shared/types/score'
import { groupPageNumbers } from '~/utils/workspace/pageGroups'

const open = defineModel<boolean>('open', { required: true })
const props = defineProps<{
  pages: PageJob[]
  exporting: boolean
  progress: { done: number; total: number }
}>()
const emit = defineEmits<{ export: [groups: number[][]] }>()
const { t } = useI18n()
const groupSize = ref(4)
const sortedPages = computed(() => [...props.pages].sort((a, b) => a.number - b.number))
const sizes = computed(() => {
  const maximum = Math.max(1, sortedPages.value.length)
  return [1, 2, 3, 4, 5, 6, 8, 10].filter(value => value <= maximum)
})
const groups = computed(() => {
  const value = sizes.value.includes(groupSize.value) ? groupSize.value : (sizes.value[sizes.value.length - 1] ?? 1)
  return groupPageNumbers(sortedPages.value.map(page => page.number), value)
})
const pageByNumber = computed(() => new Map(sortedPages.value.map(page => [page.number, page])))
const allReady = computed(() => groups.value.length > 0 && groups.value.every(groupReady))
const totalPages = computed(() => groups.value.reduce((sum, group) => sum + group.length, 0))

watch(open, value => {
  if (value && !sizes.value.includes(groupSize.value)) groupSize.value = Math.min(4, sortedPages.value.length || 1)
})

function groupReady(group: number[]) {
  return group.every(number => {
    const page = pageByNumber.value.get(number)
    return page?.state === 'Ready' && page.exportState === 'Ready'
  })
}
function rangeLabel(group: number[]) {
  const from = group[0] ?? 1
  const to = group[group.length - 1] ?? from
  return from === to ? t('score.groupPage', { page: from }) : t('score.groupRange', { from, to })
}
function start() {
  if (!props.exporting && allReady.value) emit('export', groups.value)
}
</script>

<template>
  <UModal v-model:open="open" :title="$t('score.groupExportTitle')" :description="$t('score.groupExportDescription')"
    :ui="{ footer: 'justify-end' }">
    <template #body>
      <UFormField :label="$t('score.groupSizeLabel')" size="xs">
        <USelect v-model="groupSize" :items="sizes.map(value => ({ label: $t('score.groupSize', { count: value }), value }))"
          :aria-label="$t('score.groupSizeLabel')" class="w-full" />
      </UFormField>
      <p class="field-help mt-3">{{ $t('score.groupSummary', { pages: totalPages, groups: groups.length }) }}</p>
      <div v-if="groups.length" class="group-export-list" role="list">
        <div v-for="(group, index) in groups" :key="index" class="group-export-row" role="listitem">
          <div>
            <strong>{{ $t('score.groupLabel', { group: index + 1 }) }}</strong>
            <span>{{ rangeLabel(group) }}</span>
          </div>
          <span v-if="!groupReady(group)" class="not-ready">{{ $t('score.groupNotReady') }}</span>
        </div>
      </div>
      <p v-else class="field-help mt-4">{{ $t('score.groupEmpty') }}</p>
      <p v-if="exporting" class="field-help mt-4">{{ $t('score.groupExportProgress', { done: progress.done, total: progress.total }) }}</p>
      <p class="field-help mt-3">{{ $t('score.groupExportHint') }}</p>
    </template>
    <template #footer>
      <UButton color="neutral" variant="ghost" :label="$t('common.cancel')" :disabled="exporting" @click="open = false" />
      <UButton icon="i-lucide-download" :label="$t('score.groupExportAction')" :loading="exporting"
        :disabled="!allReady || exporting" @click="start" />
    </template>
  </UModal>
</template>

<style scoped>
.group-export-list {
  display: grid;
  gap: 8px;
  max-height: 260px;
  margin-top: 16px;
  overflow: auto;
}

.group-export-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 9px 12px;
  border: 1px solid var(--line);
  border-radius: 9px;
  font-size: var(--fs-sm);
}

.group-export-row strong {
  color: var(--ink);
  font-weight: 600;
}

.group-export-row span {
  margin-left: 8px;
  color: var(--ink-soft);
}

.group-export-row .not-ready {
  margin-left: 0;
  color: var(--warning);
}
</style>
