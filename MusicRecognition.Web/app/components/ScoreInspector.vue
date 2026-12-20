<script setup lang="ts">
// 右侧检查器（inspector）：校对时最常用的面板，协调标注外观、简谱换算、谱号、音符详情和校对摘要。
// 所有修改都写进 store 的草稿，点保存后才提交成新修订。
// 检查器只读 store，通过事件把放置、待处理、关闭等画布操作交给父组件。

const { t } = useI18n()
const props = defineProps<{ staff?: string }>()
const emit = defineEmits<{ place: []; pending: []; close: []; 'add-clef': [] }>()
const store = useWorkspaceStore()
// 字号选项：0 表示自动（按五线谱行距推荐），其余是具体点数（pt）。
const fontSizes = computed(() => [{ label: t('inspector.fontAuto'), value: 0 }, ...[3, 4, 5, 6, 7, 8, 10, 12, 16].map(value => ({ label: value + ' pt', value }))])
// 预设五种常用颜色，方便快速统一一份谱子的标注风格。
const colors = computed(() => [{ name: t('inspector.colorBlack'), value: '#000000' }, { name: t('inspector.colorGray'), value: '#475569' }, { name: t('inspector.colorBlue'), value: '#2563EB' }, { name: t('inspector.colorRed'), value: '#DC2626' }, { name: t('inspector.colorGreen'), value: '#15803D' }])
// 手动输入颜色的文本内容，以及校验失败时的错误提示。
const colorError = ref('')
const colorInput = ref('')
// Style controls edit the marquee selection when there is one, otherwise the whole page.
const targets = computed(() => store.styleTargets)
// 面板当前显示的样式：多选时取第一个目标的样式，否则取整页默认值。
const scope = computed(() => targets.value.length ? store.styleOf(targets.value[0]!) : store.draft.annotationStyle)
// 样式切换时同步十六进制输入框，并清掉上一次的报错。
watch(scope, value => { colorInput.value = value.color; colorError.value = '' }, { immediate: true })
// 修改字号：0 存成 null 表示自动；有选中目标就逐个覆盖，否则改整页默认。
function fontSize(value: number) {
  if (targets.value.length) store.setStyle({ fontSizePoints: value || null })
  else store.annotationStyle({ ...store.draft.annotationStyle, fontSizePoints: value || null })
}
// 校验并应用颜色：必须是 7 位 #RRGGBB，非法值直接忽略。
function color(value: string | undefined) {
  if (value?.length !== 7 || !/^#[0-9a-f]{6}$/i.test(value)) return
  if (targets.value.length) store.setStyle({ color: value.toUpperCase() })
  else store.annotationStyle({ ...store.draft.annotationStyle, color: value.toUpperCase() })
}
// 提交手动输入的色值：格式不对就在输入框下方提示错误。
function commitColor() {
  const value = colorInput.value
// 长度或字符不符合就报错；合法值再交给上面的 color 应用。
  if (value.length !== 7 || !/^#[0-9a-f]{6}$/i.test(value)) { colorError.value = t('inspector.colorError'); return }
  colorError.value = ''; color(value)
}
</script>

<template>
<!-- 检查器面板：从上到下是标注外观、简谱换算、音符详情、校对摘要 -->
  <aside class="inspector glass" :aria-label="$t('inspector.aria')">
    <div class="inspector-title"><span><UIcon name="i-lucide-sliders-horizontal" /> {{ $t('inspector.title') }}</span><UButton class="inspector-close" icon="i-lucide-x" color="neutral" variant="ghost" :aria-label="$t('inspector.close')" @click="emit('close')" /></div>
    <div class="inspector-content">
<!-- 标注外观：字号和颜色；有选中音符时只改选中的，否则改整页默认 -->
      <section class="inspector-section annotation-appearance">
        <div class="section-label">{{ $t('inspector.appearance') }} <span class="section-label-en">APPEARANCE</span>
          <UBadge v-if="targets.length" color="neutral" variant="soft" size="sm" class="section-count ms-auto" :label="$t('inspector.selected', { count: targets.length })" />
        </div>
<!-- 字号选择：自动或 3~16 pt；谱面密集时用小字号 -->
        <UFormField :label="$t('inspector.size')" name="annotationFontSize" size="xs">
          <USelect :model-value="scope.fontSizePoints ?? 0" :items="fontSizes" :aria-label="$t('inspector.sizeAria')" :disabled="!store.editable" class="w-full" @update:model-value="fontSize(Number($event))" />
        </UFormField>
<!-- 颜色：预设色板、自定义取色器和手动输入十六进制 -->
        <UFormField :label="$t('inspector.color')" name="annotationColor" :error="colorError || false" class="mt-3" size="xs">
          <div class="flex items-center gap-2">
            <button v-for="swatch in colors" :key="swatch.value" type="button" class="color-swatch size-7 rounded-full border-2 border-default disabled:opacity-40" :style="{ backgroundColor: swatch.value, boxShadow: scope.color === swatch.value ? '0 0 0 2px var(--ui-bg-elevated), 0 0 0 4px var(--ui-primary)' : 'none' }" :aria-label="$t('inspector.swatchAria', { name: swatch.name })" :aria-pressed="scope.color === swatch.value" :disabled="!store.editable" @click="color(swatch.value)" />
            <UPopover>
              <UButton icon="i-lucide-palette" color="neutral" variant="soft" :aria-label="$t('inspector.customColor')" :disabled="!store.editable" />
              <template #content><UColorPicker :model-value="scope.color" format="hex" class="p-3" :disabled="!store.editable" @update:model-value="color" /></template>
            </UPopover>
          </div>
<!-- 手动输入 #RRGGBB；格式错误时显示校验提示 -->
          <UInput v-model="colorInput" :aria-label="$t('inspector.hexAria')" class="mt-3 w-full" :maxlength="7" :disabled="!store.editable" @change="commitColor" />
        </UFormField>
<!-- 选中的音符单独改过样式时，可以一键恢复成整页默认 -->
        <UButton v-if="targets.length && targets.some(id => store.styleOverridden(id))" icon="i-lucide-undo-2" size="xs" color="neutral" variant="ghost" :label="$t('inspector.resetStyle')" class="mt-2" :disabled="!store.editable" @click="store.resetStyle()" />
        <p class="field-help">{{ targets.length ? $t('inspector.scopeSelected') : $t('inspector.scopePage') }}{{ $t('inspector.sizeHelp') }}</p>
<!-- 自动字号下请求服务端重新排版，重新计算每个数字的大小和位置 -->
        <UButton v-if="!targets.length && scope.fontSizePoints === null" class="mt-2" icon="i-lucide-refresh-cw" size="xs" color="neutral" variant="soft"
          :label="$t('inspector.recalc')" :loading="store.saving" :disabled="!store.editable || store.dirty" @click="store.save(true)" />
        <p v-if="!targets.length && scope.fontSizePoints === null" class="field-help">{{ $t('inspector.recalcHint') }}</p>
      </section>

      <NumberingEditor />
      <ClefEditor :staff="props.staff" @add-clef="emit('add-clef')" />
      <NoteEditor @place="emit('place')" />
      <ReviewSummary @pending="emit('pending')" />
    </div>
  </aside>
</template>
