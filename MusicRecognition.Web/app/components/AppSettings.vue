<script setup lang="ts">
// 谱号模型设置弹窗：把原先要靠环境变量配置的开关、接口地址、模型和密钥搬到界面里。
// 设置保存在服务端数据目录，API 和 Worker 共用；浏览器只能通过本机代理读写。
// 密钥是“只写不读”的：接口只告诉界面“已保存”，不会把原文发回来。
const open = defineModel<boolean>({ default: false })
const { t } = useI18n()
const toast = useToast()

// 服务端返回的设置视图；没有 settings 文件时各项为空、enabled=false。
type SettingsView = {
  enabled: boolean
  baseUrl: string
  model: string
  hasApiKey: boolean
  session: string
  localOnly: boolean
}
// 表单只在本地保存用户正在编辑的值；保存成功后再用服务端返回值覆盖一遍。
const form = reactive({ enabled: false, baseUrl: '', model: '', apiKey: '', clearApiKey: false, session: '' })
const loading = ref(false)
const saving = ref(false)
const hasKey = ref(false)
const error = ref('')

// 从服务端错误里取出人话；统一错误格式把说明放在 data.detail。
function describe(reason: unknown) {
  const failure = reason as { data?: { detail?: string; title?: string }, statusMessage?: string, message?: string }
  return failure.data?.detail || failure.data?.title || failure.statusMessage || failure.message || String(reason)
}

// 把服务端视图套到表单上：密钥输入框永远清空，靠 hasKey 提示“已有密钥”。
function apply(view: SettingsView) {
  form.enabled = view.enabled
  form.baseUrl = view.baseUrl
  form.model = view.model
  form.session = view.session
  form.apiKey = ''
  form.clearApiKey = false
  hasKey.value = view.hasApiKey
}

// 打开弹窗时读取最新值；读取失败也留在弹窗里显示错误，不静默用空表单覆盖。
async function load() {
  loading.value = true
  error.value = ''
  try { apply(await $fetch<SettingsView>('/api/settings/recognition')) }
  catch (reason) { error.value = t('settings.loadError', { message: describe(reason) }) }
  finally { loading.value = false }
}

// 保存：空密钥不提交，表示沿用旧密钥；只有勾选清除时才显式清空。
async function save() {
  if (saving.value) return
  saving.value = true
  error.value = ''
  try {
    const view = await $fetch<SettingsView>('/api/settings/recognition', {
      method: 'PUT',
      body: {
        enabled: form.enabled,
        baseUrl: form.baseUrl,
        model: form.model,
        apiKey: form.apiKey || undefined,
        clearApiKey: form.clearApiKey,
        session: form.session,
      },
    })
    apply(view)
    toast.add({ title: t('settings.saved'), color: 'success', icon: 'i-lucide-check' })
  } catch (reason) {
    error.value = t('settings.saveError', { message: describe(reason) })
  } finally {
    saving.value = false
  }
}

// 每次打开都重新读，避免多个标签页各改各的之后显示旧值。
watch(open, value => { if (value) void load() }, { immediate: true })
// 用户开始输入新密钥时自动取消“清除密钥”，防止同一份请求互相矛盾。
watch(() => form.apiKey, value => { if (value) form.clearApiKey = false })
</script>

<template>
  <UModal v-model:open="open" :title="$t('settings.title')" :description="$t('settings.description')"
    :ui="{ content: 'settings-modal' }">
    <template #body>
      <form class="settings-form" @submit.prevent="save">
        <!-- 总开关：关闭时 Worker 不读取模型接口，漏认谱号只靠本地 OpenCV 补检。 -->
        <div class="settings-switch-row">
          <div>
            <p class="settings-label">{{ $t('settings.enabled') }}</p>
            <p class="settings-hint">{{ $t('settings.enabledHint') }}</p>
          </div>
          <USwitch v-model="form.enabled" :aria-label="$t('settings.enabled')" />
        </div>

        <!-- 接口地址必须是 http/https；除本机外只接受 https，避免密钥明文走网络。 -->
        <label class="settings-field">
          <span>{{ $t('settings.baseUrl') }}</span>
          <UInput v-model="form.baseUrl" type="url" autocomplete="off" :placeholder="$t('settings.baseUrlPlaceholder')" />
          <small>{{ $t('settings.baseUrlHint') }}</small>
        </label>

        <label class="settings-field">
          <span>{{ $t('settings.model') }}</span>
          <UInput v-model="form.model" autocomplete="off" :placeholder="$t('settings.modelPlaceholder')" />
        </label>

        <label class="settings-field">
          <span>{{ $t('settings.apiKey') }}</span>
          <UInput v-model="form.apiKey" type="password" autocomplete="new-password"
            :placeholder="$t('settings.apiKeyPlaceholder')" />
          <small v-if="hasKey" class="settings-key-state">{{ $t('settings.apiKeySaved') }}</small>
          <small v-else>{{ $t('settings.apiKeyHint') }}</small>
        </label>

        <!-- 只有已经保存过密钥时才显示清除选项；勾选后本次保存会删掉旧密钥。 -->
        <UCheckbox v-if="hasKey" v-model="form.clearApiKey" :label="$t('settings.clearKey')" />

        <label class="settings-field">
          <span>{{ $t('settings.session') }}</span>
          <UInput v-model="form.session" autocomplete="off" :placeholder="$t('settings.sessionPlaceholder')" />
          <small>{{ $t('settings.sessionHint') }}</small>
        </label>

        <!-- 错误统一显示在表单底部，保留用户已填的内容方便改正。 -->
        <UAlert v-if="error" color="error" variant="soft" icon="i-lucide-circle-alert" :description="error" />
        <p class="settings-local">{{ $t('settings.localOnly') }}</p>

        <div class="settings-actions">
          <UButton type="button" color="neutral" variant="ghost" :disabled="saving" @click="open = false">
            {{ $t('common.cancel') }}
          </UButton>
          <UButton type="submit" :loading="saving" :disabled="loading">
            {{ saving ? $t('settings.saving') : $t('settings.save') }}
          </UButton>
        </div>
      </form>
    </template>
  </UModal>
</template>
