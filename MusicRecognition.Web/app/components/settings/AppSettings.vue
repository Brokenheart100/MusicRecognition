<script setup lang="ts">
// 识别设置区块：选择新上传乐谱使用的识别引擎，并配置谱号模型复核、漏认谱号扫描的接口、模型和密钥。
// 引擎选择保存在当前浏览器，上传时随请求提交；其余设置保存在服务端数据目录，由 API 和 Worker 共用。
// 密钥是“只写不读”的：接口只告诉界面“已保存”，不会把原文发回来。
import { getRecognitionSettings, updateRecognitionSettings } from '~~/shared/api/generated/sdk.gen'
import type { RecognitionSettingsUpdate, RecognitionSettingsView } from '~~/shared/api/generated/types.gen'
import { DEFAULT_RECOGNITION_ENGINE, RECOGNITION_ENGINES } from '~~/shared/types/recognition'
import { describeRequestError as describe } from '~/utils/workspace/requestError'

const { t } = useI18n()
const toast = useToast()
const store = useWorkspaceStore()

// 表单只在本地保存用户正在编辑的值；保存成功后再用服务端返回值覆盖一遍。
const form = reactive({ engine: DEFAULT_RECOGNITION_ENGINE, enabled: false, baseUrl: '', model: '', apiKey: '', clearApiKey: false, session: '', scanMissedClefs: false, auxiliaryNoteScan: false })
const loading = ref(false)
const saving = ref(false)
const hasKey = ref(false)
const error = ref('')

// 识别引擎选项：默认 Audiveris；Copisteria 为可选实验引擎，只影响之后上传的新乐谱。
const engineItems = computed(() => [
  { label: t('settings.engineAudiveris'), value: RECOGNITION_ENGINES[0] },
  { label: t('settings.engineCopisteria'), value: RECOGNITION_ENGINES[1] },
])

// 把服务端视图套到表单上：密钥输入框永远清空，靠 hasKey 提示“已有密钥”。
function apply(view: RecognitionSettingsView) {
  form.enabled = view.enabled
  form.baseUrl = view.baseUrl
  form.model = view.model
  form.session = view.session
  form.scanMissedClefs = view.scanMissedClefs
  form.auxiliaryNoteScan = view.auxiliaryNoteScan
  form.apiKey = ''
  form.clearApiKey = false
  hasKey.value = view.hasApiKey
}

// 进入设置页时读取最新值；读取失败也留在页面上显示错误，不静默用空表单覆盖。
async function load() {
  loading.value = true
  error.value = ''
  form.engine = store.engine
  try {
    const { data } = await getRecognitionSettings({ throwOnError: true })
    apply(data)
  } catch (reason) { error.value = t('settings.loadError', { message: describe(reason) }) }
  finally { loading.value = false }
}

// 保存：空密钥不提交，表示沿用旧密钥；只有勾选清除时才显式清空。
async function save() {
  if (saving.value) return
  saving.value = true
  error.value = ''
  try {
    const body: RecognitionSettingsUpdate = {
      enabled: form.enabled,
      baseUrl: form.baseUrl,
      model: form.model,
      apiKey: form.apiKey || undefined,
      clearApiKey: form.clearApiKey,
      session: form.session,
      scanMissedClefs: form.scanMissedClefs,
      auxiliaryNoteScan: form.auxiliaryNoteScan,
    }
    const { data } = await updateRecognitionSettings({ body, throwOnError: true })
    store.engine = form.engine
    apply(data)
    toast.add({ title: t('settings.saved'), color: 'success', icon: 'i-lucide-check' })
  } catch (reason) {
    error.value = t('settings.saveError', { message: describe(reason) })
  } finally {
    saving.value = false
  }
}

// 页面挂载时读取一次，避免多个标签页各改各的之后显示旧值。
onMounted(() => { void load() })
// 用户开始输入新密钥时自动取消“清除密钥”，防止同一份请求互相矛盾。
watch(() => form.apiKey, value => { if (value) form.clearApiKey = false })
</script>

<template>
  <form class="flex flex-col gap-4" @submit.prevent="save">
    <UCard variant="subtle" class="rounded-xl" :ui="{ body: 'p-0 sm:p-0' }">
      <div class="flex flex-col gap-3 px-5 py-4 sm:flex-row sm:items-center sm:justify-between">
        <div class="min-w-0">
          <h3 class="text-[13px] font-semibold text-highlighted">{{ $t('settings.engine') }}</h3>
          <p class="mt-1 text-xs leading-relaxed text-muted">{{ $t('settings.engineHint') }}</p>
        </div>
        <USelect v-model="form.engine" :items="engineItems" :aria-label="$t('settings.engine')"
          class="w-full sm:w-59 sm:flex-none" />
      </div>
    </UCard>

    <UCard variant="subtle" class="rounded-xl" :ui="{ body: 'p-0 sm:p-0' }">
      <div class="flex flex-col gap-3 px-5 py-4 sm:flex-row sm:items-center sm:justify-between">
        <div class="min-w-0">
          <h3 class="text-[13px] font-semibold text-highlighted">{{ $t('settings.auxiliaryNoteScan') }}</h3>
          <p class="mt-1 text-xs leading-relaxed text-muted">{{ $t('settings.auxiliaryNoteScanHint') }}</p>
        </div>
        <USwitch v-model="form.auxiliaryNoteScan" :aria-label="$t('settings.auxiliaryNoteScan')" />
      </div>
    </UCard>

    <UCard variant="subtle" class="rounded-xl" :ui="{ body: 'p-0 sm:p-0' }">
      <div class="flex flex-col gap-3 px-5 py-4 sm:flex-row sm:items-center sm:justify-between">
        <div class="min-w-0">
          <h3 class="text-[13px] font-semibold text-highlighted">{{ $t('settings.enabled') }}</h3>
          <p class="mt-1 text-xs leading-relaxed text-muted">{{ $t('settings.enabledHint') }}</p>
        </div>
        <USwitch v-model="form.enabled" :aria-label="$t('settings.enabled')" />
      </div>

      <div class="flex flex-col gap-3 border-t border-default px-5 py-4 sm:flex-row sm:items-center sm:justify-between">
        <div class="min-w-0">
          <h3 class="text-[13px] font-semibold" :class="form.enabled ? 'text-highlighted' : 'text-muted'">
            {{ $t('settings.scanMissedClefs') }}</h3>
          <p class="mt-1 text-xs leading-relaxed text-muted">{{ $t('settings.scanMissedClefsHint') }}</p>
        </div>
        <USwitch v-model="form.scanMissedClefs" :disabled="!form.enabled"
          :aria-label="$t('settings.scanMissedClefs')" />
      </div>

      <UFormField :label="$t('settings.baseUrl')" :help="$t('settings.baseUrlHint')" size="sm"
        class="border-t border-default px-5 py-4"
        :ui="{ label: 'text-[13px] font-semibold text-highlighted', help: 'mt-1 text-xs leading-relaxed text-muted' }">
        <UInput v-model="form.baseUrl" type="url" autocomplete="off" :placeholder="$t('settings.baseUrlPlaceholder')" />
      </UFormField>

      <UFormField :label="$t('settings.model')" size="sm" class="border-t border-default px-5 py-4"
        :ui="{ label: 'text-[13px] font-semibold text-highlighted' }">
        <UInput v-model="form.model" autocomplete="off" :placeholder="$t('settings.modelPlaceholder')" />
      </UFormField>

      <UFormField :label="$t('settings.apiKey')" :help="hasKey ? $t('settings.apiKeySaved') : $t('settings.apiKeyHint')"
        size="sm" class="border-t border-default px-5 py-4"
        :ui="{ label: 'text-[13px] font-semibold text-highlighted', help: hasKey ? 'mt-1 text-xs leading-relaxed text-primary' : 'mt-1 text-xs leading-relaxed text-muted' }">
        <UInput v-model="form.apiKey" type="password" autocomplete="new-password"
          :placeholder="$t('settings.apiKeyPlaceholder')" />
      </UFormField>

      <div v-if="hasKey" class="border-t border-default px-5 py-4">
        <UCheckbox v-model="form.clearApiKey" :label="$t('settings.clearKey')" />
      </div>

      <UFormField :label="$t('settings.session')" :help="$t('settings.sessionHint')" size="sm"
        class="border-t border-default px-5 py-4"
        :ui="{ label: 'text-[13px] font-semibold text-highlighted', help: 'mt-1 text-xs leading-relaxed text-muted' }">
        <UInput v-model="form.session" autocomplete="off" :placeholder="$t('settings.sessionPlaceholder')" />
      </UFormField>
    </UCard>

    <UAlert v-if="error" color="error" variant="soft" icon="i-lucide-circle-alert" :description="error" />
    <p class="text-xs leading-relaxed text-muted">{{ $t('settings.localOnly') }}</p>

    <div class="flex justify-end">
      <UButton type="submit" :loading="saving" :disabled="loading">
        {{ saving ? $t('settings.saving') : $t('settings.save') }}
      </UButton>
    </div>
  </form>
</template>
