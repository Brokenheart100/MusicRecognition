<script setup lang="ts">
// 本机引擎面板：首次使用的三路径向导（自动下载/已有安装/修复）、状态和依赖检查。
// 所有动作都只发给本机 API；远端部署没有这些接口，组件不会显示。
import type { LocalEngineOperation, LocalEngineStatus, LocalEngineStorage } from '~~/shared/types/local-engine'

const open = defineModel<boolean>({ default: false })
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

function describe(reason: unknown) {
  const failure = reason as { data?: { detail?: string, title?: string }, statusMessage?: string, message?: string }
  return failure.data?.detail || failure.data?.title || failure.statusMessage || failure.message || String(reason)
}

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
function operationTone(value: LocalEngineOperation) {
  if (value.state === 'succeeded') return 'success'
  if (value.state === 'failed') return 'error'
  return 'neutral'
}

watch(open, value => {
  if (!value) { clearPoll(); deleteOpen.value = false; return }
  void load()
  if (operation.value?.state === 'running') schedulePoll()
}, { immediate: true })
onBeforeUnmount(clearPoll)
</script>

<template>
  <UModal v-model:open="open" :title="$t('localEngine.title')" :description="$t('localEngine.description')"
    :ui="{ content: 'local-engine-modal' }">
    <template #body>
      <div class="local-engine-panel">
        <div v-if="loading" class="engine-loading" role="status">
          <UIcon name="i-lucide-loader-circle" class="animate-spin" />
          {{ $t('localEngine.loading') }}
        </div>

        <UAlert v-if="error" color="error" variant="soft" icon="i-lucide-circle-alert" :description="error" />

        <template v-if="status">
          <div class="engine-status-card" :data-state="status.state">
            <div class="engine-status-main">
              <span class="status-dot" :class="{ pulse: operationsRunning }" />
              <div>
                <strong>{{ stateLabel }}</strong>
                <p>{{ stateDescription }}</p>
              </div>
            </div>
            <UBadge :color="status.state === 'ready' ? 'success' : 'warning'" variant="soft" :label="stateLabel" />
          </div>

          <div v-if="versions.length" class="engine-versions">
            <div v-for="item in versions" :key="item.key" class="engine-version-row">
              <span>{{ item.label }}</span><strong>{{ item.value }}</strong>
            </div>
          </div>

          <div class="engine-checks">
            <h3>{{ $t('localEngine.checks') }}</h3>
            <ul>
              <li v-for="check in status.checks" :key="check.id">
                <span>{{ checkLabel(check.id) }}</span>
                <span class="engine-check-state" :data-state="check.status">{{ checkState(check.status) }}</span>
              </li>
            </ul>
          </div>

          <div v-if="operation" class="engine-operation" :data-state="operation.state">
            <div class="engine-operation-head">
              <span>{{ $t('localEngine.operation.' + operation.state) }}</span>
              <span v-if="operationsRunning">{{ operation.progress }}%</span>
            </div>
            <UProgress :model-value="operation.progress" :color="operationTone(operation)" size="sm" />
            <p>{{ operation.message }}</p>
            <p v-if="operation.errorCode" class="engine-error-code">{{ operation.errorCode }}</p>
            <UButton v-if="operationsRunning" icon="i-lucide-square" color="neutral" variant="outline" size="sm"
              :loading="busy" :label="$t('localEngine.cancelOperation')" @click="cancel" />
          </div>

          <div v-if="!operationsRunning" class="engine-actions">
            <UButton icon="i-lucide-download" :label="$t('localEngine.auto')" :loading="busy"
              @click="start('auto')" />
            <UButton icon="i-lucide-wrench" color="neutral" variant="outline" :label="$t('localEngine.repair')"
              :loading="busy" @click="start('repair')" />
            <UButton icon="i-lucide-folder-open" color="neutral" variant="ghost" :label="$t('localEngine.existing')"
              @click="existingOpen = !existingOpen" />
            <UButton icon="i-lucide-trash-2" color="error" variant="outline" :label="$t('localEngine.delete')"
              :disabled="status.state === 'missing' || status.state === 'unsupported'" @click="deleteOpen = true" />
          </div>

          <div v-if="deleteOpen && !operationsRunning" class="engine-danger" role="alert">
            <p>{{ $t('localEngine.deleteHint') }}</p>
            <div class="engine-danger-actions">
              <UButton color="neutral" variant="ghost" :label="$t('common.cancel')" @click="deleteOpen = false" />
              <UButton color="error" :loading="deleting" :label="$t('localEngine.deleteConfirm')" @click="deleteEngine" />
            </div>
          </div>

          <div v-if="existingOpen && !operationsRunning" class="engine-existing">
            <p>{{ $t('localEngine.existingHint') }}</p>
            <div class="engine-existing-row">
              <UInput v-model="existingRoot" :placeholder="$t('localEngine.existingPlaceholder')"
                :aria-label="$t('localEngine.existing')" autocomplete="off" spellcheck="false" />
              <UButton :label="$t('localEngine.existingAction')" :loading="busy" @click="start('existing')" />
            </div>
          </div>

          <UButton v-if="!operationsRunning" icon="i-lucide-settings-2" color="neutral" variant="ghost" size="sm"
            :label="$t('localEngine.advanced')" @click="advancedOpen = !advancedOpen" />
          <div v-if="advancedOpen && !operationsRunning" class="engine-advanced">
            <label class="engine-label" for="local-engine-proxy">{{ $t('localEngine.proxy') }}</label>
            <UInput id="local-engine-proxy" v-model="proxy" :placeholder="$t('localEngine.proxyPlaceholder')" />
            <p class="engine-hint">{{ $t('localEngine.proxyHint') }}</p>
            <div v-if="storage" class="engine-storage">
              <div><span>{{ $t('localEngine.cache') }}</span><strong>{{ formatBytes(storage.cacheBytes) }} · {{ storage.cacheFiles }}</strong></div>
              <div><span>{{ $t('localEngine.logs') }}</span><strong>{{ formatBytes(storage.logBytes) }} · {{ storage.logFiles }}</strong></div>
              <p class="engine-hint">{{ $t('localEngine.cacheCleanupHint') }}</p>
              <div class="engine-storage-actions">
                <UButton icon="i-lucide-sparkles" color="neutral" variant="outline" size="sm" :loading="cleanupBusy"
                  :label="$t('localEngine.cacheCleanup')" @click="cleanup('cache')" />
                <UButton icon="i-lucide-file-x" color="neutral" variant="ghost" size="sm" :loading="cleanupBusy"
                  :label="$t('localEngine.logsCleanup')" @click="cleanup('logs')" />
              </div>
            </div>
          </div>

          <p class="engine-privacy">{{ $t('localEngine.privacy') }}</p>
        </template>
      </div>
    </template>
    <template #footer>
      <div class="engine-footer">
        <UButton color="neutral" variant="ghost" :label="$t('common.close')" @click="open = false" />
        <UButton icon="i-lucide-refresh-cw" color="neutral" variant="outline" :loading="loading || busy"
          :label="$t('localEngine.recheck')" @click="recheck" />
      </div>
    </template>
  </UModal>
</template>

<style scoped>
.local-engine-panel { display: flex; flex-direction: column; gap: 1rem; }
.engine-loading { display: flex; align-items: center; gap: .5rem; color: #6b7388; font-size: .875rem; }
.engine-status-card { display: flex; align-items: flex-start; justify-content: space-between; gap: 1rem; padding: .9rem 1rem; border: 1px solid #e5e7ef; border-radius: .75rem; background: #fafbff; }
.engine-status-card[data-state="ready"] { border-color: #c9ead4; background: #f4fbf6; }
.engine-status-main { display: flex; gap: .65rem; align-items: flex-start; }
.engine-status-main strong { font-size: .95rem; }
.engine-status-main p { margin: .2rem 0 0; color: #6b7388; font-size: .8rem; line-height: 1.45; }
.engine-versions { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: .45rem .9rem; }
.engine-version-row { display: flex; justify-content: space-between; gap: .75rem; font-size: .8rem; color: #6b7388; }
.engine-version-row strong { color: #252a3a; font-weight: 600; }
.engine-checks h3 { margin: 0 0 .45rem; font-size: .8rem; color: #6b7388; font-weight: 600; }
.engine-checks ul { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: .25rem .9rem; margin: 0; padding: 0; list-style: none; }
.engine-checks li { display: flex; justify-content: space-between; gap: .5rem; font-size: .8rem; }
.engine-check-state { color: #6b7388; }
.engine-check-state[data-state="ok"] { color: #23824a; }
.engine-check-state[data-state="missing"], .engine-check-state[data-state="invalid"] { color: #b42318; }
.engine-check-state[data-state="warning"] { color: #a15c00; }
.engine-actions { display: flex; flex-wrap: wrap; gap: .5rem; }
.engine-existing { display: flex; flex-direction: column; gap: .5rem; padding: .8rem; border: 1px dashed #d7dae5; border-radius: .7rem; }
.engine-existing p { margin: 0; color: #6b7388; font-size: .78rem; }
.engine-existing-row { display: flex; gap: .5rem; }
.engine-existing-row > :first-child { flex: 1; }
.engine-operation { display: flex; flex-direction: column; gap: .45rem; padding: .8rem; border-radius: .7rem; background: #f7f8fc; }
.engine-operation-head { display: flex; justify-content: space-between; font-size: .8rem; font-weight: 600; }
.engine-operation p { margin: 0; font-size: .78rem; color: #6b7388; }
.engine-error-code { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; color: #b42318 !important; }
.engine-advanced { display: flex; flex-direction: column; gap: .45rem; padding: .8rem; border: 1px solid #e5e7ef; border-radius: .7rem; }
.engine-label { font-size: .78rem; color: #6b7388; font-weight: 600; }
.engine-hint { margin: 0; color: #8a90a3; font-size: .72rem; }
.engine-storage { display: flex; flex-direction: column; gap: .35rem; margin-top: .25rem; }
.engine-storage div { display: flex; justify-content: space-between; gap: .5rem; font-size: .78rem; color: #6b7388; }
.engine-storage strong { color: #252a3a; font-weight: 600; }
.engine-storage-actions { display: flex; flex-wrap: wrap; gap: .4rem; justify-content: flex-start; }
.engine-danger { display: flex; flex-direction: column; gap: .6rem; padding: .8rem; border: 1px solid #f3c6c1; border-radius: .7rem; background: #fff7f6; }
.engine-danger p { margin: 0; color: #7a271a; font-size: .8rem; line-height: 1.45; }
.engine-danger-actions { display: flex; justify-content: flex-end; gap: .5rem; }
.engine-privacy { margin: 0; color: #8a90a3; font-size: .72rem; }
.engine-footer { display: flex; justify-content: space-between; gap: .5rem; width: 100%; }
@media (max-width: 640px) { .engine-versions, .engine-checks ul { grid-template-columns: 1fr; } }
</style>
