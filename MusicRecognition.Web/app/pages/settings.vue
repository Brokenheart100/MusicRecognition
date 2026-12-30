<script setup lang="ts">
// 设置页：左侧导航按类别切换识别、本机引擎和外观设置。
type SectionId = 'recognition' | 'engine' | 'appearance'
type SettingsSection = {
  id: SectionId
  group: string
  label: string
  icon: string
  description: string
  keywords: string[]
}

const { t } = useI18n()
const router = useRouter()
const query = ref('')
const active = ref<SectionId>('recognition')

const sections = computed<SettingsSection[]>(() => [
  {
    id: 'recognition',
    group: t('settings.groupRecognition'),
    label: t('settings.recognitionSection'),
    icon: 'i-lucide-sliders-horizontal',
    description: t('settings.recognitionDescription'),
    keywords: ['识别', '引擎', '模型', '谱号', '漏认', '扫描', '漏音', '辅助', '音符', 'copisteria', 'recognition', 'engine', 'model', 'clef', 'scan', 'missed', 'auxiliary', 'note'],
  },
  {
    id: 'engine',
    group: t('settings.groupRecognition'),
    label: t('localEngine.title'),
    icon: 'i-lucide-cpu',
    description: t('localEngine.description'),
    keywords: ['本机', '识谱', '引擎', '下载', '安装', 'audiveris', 'engine', 'download', 'install'],
  },
  {
    id: 'appearance',
    group: t('settings.groupInterface'),
    label: t('settings.appearance'),
    icon: 'i-lucide-palette',
    description: t('settings.appearanceHint'),
    keywords: ['外观', '语言', '主题', '深色', '浅色', 'appearance', 'language', 'theme', 'dark', 'light'],
  },
])

const filteredSections = computed(() => {
  const needle = query.value.trim().toLowerCase()
  if (!needle) return sections.value
  return sections.value.filter(section => [section.label, section.group, ...section.keywords]
    .some(text => text.toLowerCase().includes(needle)))
})

const groupedSections = computed(() => {
  const groups: { label: string; items: SettingsSection[] }[] = []
  for (const section of filteredSections.value) {
    const group = groups.find(item => item.label === section.group)
    if (group) group.items.push(section)
    else groups.push({ label: section.group, items: [section] })
  }
  return groups
})

const activeSection = computed(() => filteredSections.value.find(section => section.id === active.value)
  ?? filteredSections.value[0] ?? null)

watch(filteredSections, list => {
  const first = list[0]
  if (first && !list.some(section => section.id === active.value)) active.value = first.id
})

function selectSection(id: SectionId) {
  active.value = id
}

function goBack() {
  void router.push('/')
}
</script>

<template>
  <div class="flex min-h-screen flex-col bg-default text-default lg:flex-row">
    <aside
      class="flex w-full flex-none items-center gap-2.5 overflow-x-auto border-b border-default bg-elevated px-3 py-2.5 lg:sticky lg:top-0 lg:h-screen lg:w-[236px] lg:flex-col lg:items-stretch lg:gap-0 lg:overflow-y-auto lg:border-r lg:border-b-0 lg:px-3 lg:pb-3.5 lg:pt-5">
      <div class="flex flex-none items-center gap-2.5 px-2 lg:pb-[18px] lg:pt-0.5">
        <span class="inline-flex size-8 flex-none items-center justify-center rounded-lg bg-primary text-inverted">
          <UIcon name="i-lucide-settings" class="size-4" />
        </span>
        <div class="hidden lg:block">
          <strong class="block text-sm font-bold leading-tight text-default">{{ $t('settings.brand') }}</strong>
          <small class="mt-0.5 block text-[11px] text-muted">{{ $t('settings.title') }}</small>
        </div>
      </div>

      <nav
        class="flex min-w-0 flex-1 flex-row items-center gap-1 overflow-x-auto lg:flex-col lg:items-stretch lg:gap-0.5"
        :aria-label="$t('settings.navigation')">
        <template v-for="group in groupedSections" :key="group.label">
          <p class="mx-2.5 mb-1.5 mt-3.5 hidden text-[11px] font-semibold tracking-wide text-dimmed lg:block">
            {{ group.label }}</p>
          <button v-for="section in group.items" :key="section.id" type="button"
            class="flex w-auto flex-none items-center gap-2.5 whitespace-nowrap rounded-lg px-2.5 py-1.5 text-left text-[13px] leading-tight transition-colors lg:w-full lg:px-2.5 lg:py-2"
            :class="activeSection?.id === section.id ? 'bg-primary/10 font-semibold text-primary' : 'text-muted hover:bg-accented hover:text-default'"
            @click="selectSection(section.id)">
            <UIcon :name="section.icon" class="size-4 flex-none" />
            <span>{{ section.label }}</span>
          </button>
        </template>
        <p v-if="!filteredSections.length" class="mx-2.5 text-xs text-muted">{{ $t('settings.noMatches') }}</p>
      </nav>

      <div class="mt-auto hidden border-t border-default pt-3 lg:block">
        <UButton icon="i-lucide-arrow-left" color="neutral" variant="ghost" class="w-full justify-start"
          :label="$t('settings.back')" @click="goBack" />
      </div>
    </aside>

    <div class="flex min-w-0 flex-1 flex-col lg:h-screen lg:overflow-hidden">
      <header
        class="flex flex-none flex-wrap items-center justify-between gap-4 border-b border-default bg-default px-3.5 py-3 lg:px-7 lg:py-3.5">
        <div class="flex min-w-0 items-center gap-2 text-xs text-muted">
          <UButton class="lg:hidden" icon="i-lucide-arrow-left" color="neutral" variant="ghost"
            :aria-label="$t('settings.back')" @click="goBack" />
          <UIcon name="i-lucide-settings" class="size-4" />
          <span>{{ $t('settings.title') }}</span>
          <template v-if="activeSection">
            <span class="text-dimmed">/</span>
            <strong class="truncate font-semibold text-default">{{ activeSection.label }}</strong>
          </template>
        </div>
        <UInput v-model="query" leading-icon="i-lucide-search" size="sm" class="w-full lg:w-[250px] lg:flex-none"
          :placeholder="$t('settings.searchPlaceholder')" :aria-label="$t('settings.searchPlaceholder')" />
      </header>

      <div class="flex-1 px-3.5 pb-10 pt-[18px] lg:overflow-y-auto lg:px-7 lg:pb-14 lg:pt-6">
        <div v-if="activeSection" class="mx-auto flex max-w-[980px] flex-col gap-5">
          <header class="flex items-start gap-3">
            <span
              class="inline-flex size-[34px] flex-none items-center justify-center rounded-[10px] bg-primary/10 text-primary">
              <UIcon :name="activeSection.icon" class="size-4" />
            </span>
            <div>
              <h1 class="text-xl font-semibold leading-tight text-highlighted">{{ activeSection.label }}</h1>
              <p class="mt-1 text-xs leading-relaxed text-muted">{{ activeSection.description }}</p>
            </div>
          </header>

          <AppSettings v-if="activeSection?.id === 'recognition'" />
          <AppLocalEngine v-else-if="activeSection?.id === 'engine'" />
          <UCard v-else-if="activeSection?.id === 'appearance'" variant="subtle" class="rounded-xl"
            :ui="{ body: 'flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between' }">
            <div>
              <h3 class="text-[13px] font-semibold text-highlighted">{{ $t('settings.appearance') }}</h3>
              <p class="mt-1 text-xs leading-relaxed text-muted">{{ $t('settings.appearanceHint') }}</p>
            </div>
            <AppPreferences />
          </UCard>
        </div>
        <div v-else class="flex flex-col items-center gap-2 px-5 py-20 text-[13px] text-muted">
          <UIcon name="i-lucide-search-x" class="size-7 text-dimmed" />
          <p>{{ $t('settings.noMatches') }}</p>
        </div>
      </div>
    </div>
  </div>
</template>
