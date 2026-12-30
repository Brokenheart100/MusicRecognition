<script setup lang="ts">
// 本机引擎面板：首次使用的三路径向导（自动下载/已有安装/修复）、状态和依赖检查。
// 所有动作都只发给本机 API；远端部署没有这些接口，设置页会显示接口错误而不能安装。
import type { LocalEngineOperation, LocalEngineStatus, LocalEngineStorage } from '~~/shared/types/local-engine'
import { describeRequestError as describe } from '~/utils/workspace/requestError'

const { t } = useI18n()
const toast = useToast()
const status = ref<LocalEngineStatus | null>(null)
const storage = ref<LocalEngineStorage | null>(null)
const operation = ref<LocalEngineOperation | null>(null)
const loading = ref(false)
const busy = ref(false)
const error = ref('')
const existingOpen = ref(false)
const existingRoot = ref('')
const advancedOpen = ref(false)
const proxy = ref('')
const cleanupBusy = ref(false)
const deleteOpen = ref(false)
const deleting = ref(false)
let timer: ReturnType<typeof setTimeout> | null = null

function clearPoll() {
  if (timer) { clearTimeout(timer); timer = null }
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    status.value = await $fetch<LocalEngineStatus>('/api/local/engine')
    void loadStorage()
  }
  catch (reason) { error.value = describe(reason) }
  finally { loading.value = false }
}

async function loadStorage() {
  try { storage.value = await $fetch<LocalEngineStorage>('/api/local/engine/storage') }
  catch { storage.value = null }
}

async function cleanup(kind: 'cache' | 'logs') {
  if (cleanupBusy.value) return
  cleanupBusy.value = true
  error.value = ''
  try {
    storage.value = await $fetch<LocalEngineStorage>('/api/local/engine/storage/cleanup', {
      method: 'POST',
      body: { cache: kind === 'cache', logs: kind === 'logs' },
    })
    toast.add({ title: t(kind === 'cache' ? 'localEngine.cacheCleanupSucceeded' : 'localEngine.logsCleanupSucceeded'), color: 'success' })
  }
  catch (reason) { error.value = describe(reason) }
  finally { cleanupBusy.value = false }
}

async function deleteEngine() {
  if (deleting.value) return
  deleting.value = true
  error.value = ''
  try {
    status.value = await $fetch<LocalEngineStatus>('/api/local/engine', { method: 'DELETE' })
    operation.value = null
    deleteOpen.value = false
    await loadStorage()
    toast.add({ title: t('localEngine.deleteSucceeded'), color: 'success' })
  }
  catch (reason) { error.value = describe(reason) }
  finally { deleting.value = false }
}

function formatBytes(value: number) {
  if (!value) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB']
  const index = Math.min(units.length - 1, Math.floor(Math.log(value) / Math.log(1024)))
  return (value / 1024 ** index).toFixed(index ? 1 : 0) + ' ' + units[index]
}

async function recheck() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    status.value = await $fetch<LocalEngineStatus>('/api/local/engine/recheck', { method: 'POST' })
  }
  catch (reason) { error.value = describe(reason) }
  finally { busy.value = false }
}

async function start(mode: 'auto' | 'repair' | 'existing') {
  if (busy.value || operation.value?.state === 'running') return
  deleteOpen.value = false
  if (mode === 'existing' && !existingRoot.value.trim()) {
    error.value = t('localEngine.existingRequired')
    return
  }
  busy.value = true
  error.value = ''
  try {
    operation.value = await $fetch<LocalEngineOperation>('/api/local/engine/provision', {
      method: 'POST',
      body: { mode, existingRoot: mode === 'existing' ? existingRoot.value.trim() : null, proxy: proxy.value.trim() || null },
    })
    if (operation.value.state === 'running') schedulePoll()
    else await load()
  }
  catch (reason) { error.value = describe(reason) }
  finally { busy.value = false }
}

async function cancel() {
  const id = operation.value?.id
  if (!id) return
  busy.value = true
  try {
    operation.value = await $fetch<LocalEngineOperation>('/api/local/engine/provision/' + id + '/cancel', { method: 'POST' })
    schedulePoll()
  }
  catch (reason) { error.value = describe(reason) }
  finally { busy.value = false }
}

function schedulePoll() {
  clearPoll()
  timer = setTimeout(() => { void poll() }, 1000)
}

async function poll() {
  const id = operation.value?.id
  if (!id) return
  try {
    operation.value = await $fetch<LocalEngineOperation>('/api/local/engine/provision/' + id)
    if (operation.value.state === 'running' || operation.value.state === 'cancelling') schedulePoll()
    else await load()
  }
  catch (reason) {
    error.value = describe(reason)
  }
}

const stateLabel = computed(() => status.value ? t('localEngine.state.' + status.value.state) : '')
const stateDescription = computed(() => status.value ? t('localEngine.stateHint.' + status.value.state) : '')
const versions = computed(() => {
  const value = status.value
  if (!value) return []
  return [
    { key: 'engine', label: t('localEngine.version'), value: value.engineVersion },
    { key: 'adapter', label: t('localEngine.adapter'), value: value.adapterVersion },
    { key: 'python', label: t('localEngine.python'), value: value.pythonVersion },
    { key: 'poppler', label: t('localEngine.poppler'), value: value.popplerVersion },
  ].filter(item => item.value)
})
const operationsRunning = computed(() => operation.value?.state === 'running' || operation.value?.state === 'cancelling')
watch(operationsRunning, value => { if (value) deleteOpen.value = false })
const checkKeys: Record<string, string> = { runtime: 'runtime', engine: 'engine', java: 'java', adapter: 'adapter', python: 'python', poppler: 'poppler', font: 'font', opencv: 'opencv', disk: 'disk', version: 'version', platform: 'platform' }
function checkLabel(id: string) { return t('localEngine.check.' + (checkKeys[id] ?? id)) }
function checkState(value: string) { return t('localEngine.checkState.' + value) }
function checkTone(value: string) {
  if (value === 'ok') return 'text-success'
  if (value === 'missing' || value === 'invalid') return 'text-error'
  if (value === 'warning') return 'text-warning'
  return 'text-muted'
}
function operationTone(value: LocalEngineOperation) {
  if (value.state === 'succeeded') return 'success'
  if (value.state === 'failed') return 'error'
  return 'neutral'
}

onMounted(() => {
  void load()
  if (operation.value?.state === 'running') schedulePoll()
})
onBeforeUnmount(clearPoll)
</script>

<template>
  <div class="flex flex-col gap-4">
    <div v-if="loading" class="flex items-center gap-2 text-[13px] text-muted" role="status">
      <UIcon name="i-lucide-loader-circle" class="size-4 animate-spin" />
      {{ $t('localEngine.loading') }}
    </div>

    <UAlert v-if="error" color="error" variant="soft" icon="i-lucide-circle-alert" :description="error" />

    <template v-if="status">
      <UCard variant="subtle" class="rounded-xl" :ui="{ body: 'flex items-start justify-between gap-4 p-4' }">
        <div class="flex min-w-0 items-start gap-2.5">
          <span class="status-dot" :class="{ pulse: operationsRunning }" />
          <div>
            <strong class="text-[15px] text-highlighted">{{ stateLabel }}</strong>
            <p class="mt-1 text-xs leading-relaxed text-muted">{{ stateDescription }}</p>
          </div>
        </div>
        <UBadge :color="status.state === 'ready' ? 'success' : 'warning'" variant="soft" :label="stateLabel" />
      </UCard>

      <UCard v-if="versions.length" variant="subtle" class="rounded-xl"
        :ui="{ body: 'grid grid-cols-1 gap-x-3.5 gap-y-2 p-4 sm:grid-cols-2' }">
        <div v-for="item in versions" :key="item.key" class="flex justify-between gap-3 text-xs text-muted">
          <span>{{ item.label }}</span><strong class="font-semibold text-default">{{ item.value }}</strong>
        </div>
      </UCard>

      <UCard variant="subtle" class="rounded-xl" :ui="{ body: 'p-4' }">
        <h3 class="mb-2 text-xs font-semibold text-muted">{{ $t('localEngine.checks') }}</h3>
        <ul class="grid grid-cols-1 gap-x-3.5 gap-y-1 sm:grid-cols-2">
          <li v-for="check in status.checks" :key="check.id" class="flex justify-between gap-2 text-xs">
            <span>{{ checkLabel(check.id) }}</span>
            <span :class="checkTone(check.status)">{{ checkState(check.status) }}</span>
          </li>
        </ul>
      </UCard>

      <UCard v-if="operation" variant="subtle" class="rounded-xl" :ui="{ body: 'flex flex-col gap-2 p-4' }">
        <div class="flex justify-between text-xs font-semibold text-default">
          <span>{{ $t('localEngine.operation.' + operation.state) }}</span>
          <span v-if="operationsRunning" class="font-normal text-muted">{{ operation.progress }}%</span>
        </div>
        <UProgress :model-value="operation.progress" :color="operationTone(operation)" size="sm" />
        <p class="text-xs leading-relaxed text-muted">{{ operation.message }}</p>
        <p v-if="operation.errorCode" class="font-mono text-xs text-error">{{ operation.errorCode }}</p>
        <UButton v-if="operationsRunning" icon="i-lucide-square" color="neutral" variant="outline" size="sm"
          class="self-start" :loading="busy" :label="$t('localEngine.cancelOperation')" @click="cancel" />
      </UCard>

      <div v-if="!operationsRunning" class="flex flex-wrap gap-2">
        <UButton icon="i-lucide-download" :label="$t('localEngine.auto')" :loading="busy" @click="start('auto')" />
        <UButton icon="i-lucide-wrench" color="neutral" variant="outline" :label="$t('localEngine.repair')"
          :loading="busy" @click="start('repair')" />
        <UButton icon="i-lucide-folder-open" color="neutral" variant="ghost" :label="$t('localEngine.existing')"
          @click="existingOpen = !existingOpen" />
        <UButton icon="i-lucide-trash-2" color="error" variant="outline" :label="$t('localEngine.delete')"
          :disabled="status.state === 'missing' || status.state === 'unsupported'" @click="deleteOpen = true" />
      </div>

      <UCard v-if="deleteOpen && !operationsRunning" variant="subtle" class="rounded-xl"
        :ui="{ body: 'flex flex-col gap-2.5 p-4' }">
        <p class="text-xs leading-relaxed text-error">{{ $t('localEngine.deleteHint') }}</p>
        <div class="flex justify-end gap-2">
          <UButton color="neutral" variant="ghost" :label="$t('common.cancel')" @click="deleteOpen = false" />
          <UButton color="error" :loading="deleting" :label="$t('localEngine.deleteConfirm')" @click="deleteEngine" />
        </div>
      </UCard>

      <UCard v-if="existingOpen && !operationsRunning" variant="subtle" class="rounded-xl"
        :ui="{ body: 'flex flex-col gap-2 p-4' }">
        <p class="text-xs leading-relaxed text-muted">{{ $t('localEngine.existingHint') }}</p>
        <div class="flex gap-2">
          <UInput v-model="existingRoot" class="flex-1" :placeholder="$t('localEngine.existingPlaceholder')"
            :aria-label="$t('localEngine.existing')" autocomplete="off" spellcheck="false" />
          <UButton :label="$t('localEngine.existingAction')" :loading="busy" @click="start('existing')" />
        </div>
      </UCard>

      <UButton v-if="!operationsRunning" icon="i-lucide-settings-2" color="neutral" variant="ghost" size="sm"
        class="self-start" :label="$t('localEngine.advanced')" @click="advancedOpen = !advancedOpen" />
      <UCard v-if="advancedOpen && !operationsRunning" variant="subtle" class="rounded-xl"
        :ui="{ body: 'flex flex-col gap-2 p-4' }">
        <label class="text-xs font-semibold text-muted" for="local-engine-proxy">{{ $t('localEngine.proxy') }}</label>
        <UInput id="local-engine-proxy" v-model="proxy" :placeholder="$t('localEngine.proxyPlaceholder')" />
        <p class="text-[11px] text-muted">{{ $t('localEngine.proxyHint') }}</p>
        <div v-if="storage" class="mt-1 flex flex-col gap-1.5">
          <div class="flex justify-between gap-2 text-xs text-muted">
            <span>{{ $t('localEngine.cache') }}</span><strong class="font-semibold text-default">{{
              formatBytes(storage.cacheBytes) }} · {{ storage.cacheFiles }}</strong>
          </div>
          <div class="flex justify-between gap-2 text-xs text-muted">
            <span>{{ $t('localEngine.logs') }}</span><strong class="font-semibold text-default">{{
              formatBytes(storage.logBytes) }} · {{ storage.logFiles }}</strong>
          </div>
          <p class="text-[11px] text-muted">{{ $t('localEngine.cacheCleanupHint') }}</p>
          <div class="flex flex-wrap gap-1.5">
            <UButton icon="i-lucide-sparkles" color="neutral" variant="outline" size="sm" :loading="cleanupBusy"
              :label="$t('localEngine.cacheCleanup')" @click="cleanup('cache')" />
            <UButton icon="i-lucide-file-x" color="neutral" variant="ghost" size="sm" :loading="cleanupBusy"
              :label="$t('localEngine.logsCleanup')" @click="cleanup('logs')" />
          </div>
        </div>
      </UCard>

      <p class="text-[11px] leading-relaxed text-muted">{{ $t('localEngine.privacy') }}</p>
    </template>

    <div class="flex justify-end gap-2">
      <UButton icon="i-lucide-refresh-cw" color="neutral" variant="outline" :loading="loading || busy"
        :label="$t('localEngine.recheck')" @click="recheck" />
    </div>
  </div>
</template>
