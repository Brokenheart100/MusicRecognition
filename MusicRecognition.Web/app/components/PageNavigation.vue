<script setup lang="ts">
// 多页缩略导航：每页一个按钮，显示页码和该页的识别、排版状态。
const store = useWorkspaceStore()
const { t } = useI18n()
function pageStatus(page: { state: string; exportState: string | null }) {
  if (page.state === 'Failed') return t('pageStatus.failed')
  if (page.state === 'Queued' || page.state === 'Processing') return t('pageStatus.processing')
  if (page.state === 'Cancelled') return t('pageStatus.cancelled')
  if (page.exportState === 'Queued' || page.exportState === 'Processing') return t('pageStatus.layout')
  return page.state === 'Ready' && page.exportState === 'Ready' ? t('pageStatus.ready') : t('pageStatus.waiting')
}
</script>

<template>
    <nav v-if="store.multiPage" class="page-navigation glass" :aria-label="$t('score.pageNavAria')">
      <div class="page-navigation-heading"><strong>{{ $t('score.pageNavTitle') }}</strong><span>{{
        $t('score.pageNavDone', {
          done: store.pages.filter(p => p.state === 'Ready').length, total:
            store.documentJob?.pageCount
        })}}</span></div>
      <div class="page-navigation-list">
        <!-- 每页按钮的文案来自 pageStatus，点击切换到该页 -->
        <UButton v-for="page in store.pages" :key="page.id" color="neutral" variant="ghost" size="sm"
          class="page-navigation-item"
          :class="{ active: store.pageNumber === page.number, failed: page.state === 'Failed' }"
          :aria-current="store.pageNumber === page.number ? 'page' : undefined"
          :ui="{ base: 'justify-start font-normal hover:bg-transparent' }" @click="store.selectPage(page.number)">
          <span class="page-navigation-number">{{ String(page.number).padStart(2, '0') }}</span>
          <span class="page-navigation-state">{{ pageStatus(page) }}</span>
        </UButton>
      </div>
      <!-- 整份导出失败时显示错误码；否则显示导出说明 -->
      <p v-if="store.documentExport?.state === 'Failed'" class="page-export-error" role="alert">{{
        $t('score.exportFailed', { code: store.documentExport.errorCode }) }}</p>
      <p v-else class="page-export-hint">{{ $t('score.exportHint') }}</p>
    </nav>
</template>
