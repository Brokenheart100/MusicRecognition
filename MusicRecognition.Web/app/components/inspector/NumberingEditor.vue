<script setup lang="ts">
import type { Numbering } from '~~/shared/types/score'
import { alterationOptions, PITCH_STEPS } from '~/utils/score/pitchOptions'
const { t } = useI18n()
const store = useWorkspaceStore()
// 七个音名（白键）和五种升降记号：-2 重降、-1 降、0 还原、+1 升、+2 重升。
const steps = PITCH_STEPS
const alterations = computed(() => alterationOptions(t))
// 简谱换算的两种模式：固定 C 调（FixedC）和首调（MovableDo）。
const modes = computed(() => [{ label: t('inspector.modeFixedC'), value: 'FixedC' }, { label: t('inspector.modeMovableDo'), value: 'MovableDo' }])
// 音阶种类：大调（Major）和自然小调（NaturalMinor）。
const scales = computed(() => [{ label: t('inspector.major'), value: 'Major' }, { label: t('inspector.naturalMinor'), value: 'NaturalMinor' }])
// 切换简谱换算模式。第一次切到首调时，默认补一条从第 1 小节起 C 大调的记录。
function mode(value: string) {
  store.numbering({ mode: value as Numbering['mode'], keys: value === 'MovableDo' ? (store.draft.numbering.keys.length ? store.draft.numbering.keys : [{ startMeasure: 1, tonic: { step: 'C', alter: 0, octave: 4 }, scale: 'Major' }]) : [] })
}
// 修改第 index 条调号记录：起始小节、主音音名、升降、八度或大小调。
// 用不可变更新生成新的编号设置；整个草稿的深拷贝交给 store.numbering → applyDraftEdit，避免这里再克隆两次。
function key(index: number, field: 'startMeasure' | 'scale' | 'step' | 'alter' | 'octave', value: string | number) {
  const current = store.draft.numbering
  // 找不到这一条记录就忽略，避免数组越界改错数据。
  const change = current.keys[index]; if (!change) return
  const next = { ...change }
  if (field === 'startMeasure') next.startMeasure = Number(value)
  else if (field === 'scale') next.scale = value as 'Major' | 'NaturalMinor'
  else if (field === 'step') next.tonic = { ...change.tonic, step: value as typeof change.tonic.step }
  else if (field === 'alter') next.tonic = { ...change.tonic, alter: Number(value) }
  else next.tonic = { ...change.tonic, octave: Number(value) }
  store.numbering({ ...current, keys: current.keys.map((item, i) => i === index ? next : item) })
}
// 追加一条转调记录：默认从上一段的下一小节开始，主音是 G 大调；克隆统一由 store 处理。
function addKey() {
  const current = store.draft.numbering
  // 新记录的起始小节取上一条的下一个小节，避免两段调号重叠。
  store.numbering({ ...current, keys: [...current.keys, { startMeasure: (current.keys.at(-1)?.startMeasure ?? 1) + 1, tonic: { step: 'G', alter: 0, octave: 4 }, scale: 'Major' }] })
}
// 删除第 index 条转调记录，其余记录保持原顺序。
function removeKey(index: number) { store.numbering({ ...store.draft.numbering, keys: store.draft.numbering.keys.filter((_, i) => i !== index) }) }
</script>

<template>
  <section class="inspector-section">
    <div class="section-label">{{ $t('inspector.numbering') }} <span class="section-label-en">NUMBERING</span></div>
    <!-- 两种换算模式；切换后整页数字立即按新规则重算 -->
    <USelect :model-value="store.draft.numbering.mode" :items="modes" :aria-label="$t('inspector.modeAria')"
      :disabled="!store.editable" @update:model-value="mode(String($event))" />
    <p class="field-help">{{ store.draft.numbering.mode === 'FixedC' ? $t('inspector.fixedHelp') :
      $t('inspector.movableHelp') }}</p>
    <!-- 首调模式下可以列出多条转调记录：从第几小节起换成什么调 -->
    <div v-for="(change, index) in store.draft.numbering.keys" :key="index" class="key-change">
      <div class="key-title"><span>{{ index ? $t('inspector.keyChange') : $t('inspector.startKey') }}</span>
        <UButton v-if="index" icon="i-lucide-x" color="neutral" variant="ghost" size="xs"
          :aria-label="$t('inspector.removeKeyChange')" @click="removeKey(index)" />
      </div>
      <!-- 转调从第几小节开始；第 1 小节那条不需要填 -->
      <UFormField v-if="index" :label="$t('inspector.keyStartMeasure')" size="xs">
        <UInput type="number" :min="2" :model-value="change.startMeasure"
          :aria-label="$t('inspector.keyStartMeasureAria')" :disabled="!store.editable" class="w-full"
          @update:model-value="key(index, 'startMeasure', Number($event))" />
      </UFormField>
      <!-- 每条调号记录：主音音名、升降、八度，以及大调或自然小调 -->
      <div class="tonic-row">
        <USelect :model-value="change.tonic.step" :items="steps" :aria-label="$t('inspector.tonic')"
          :disabled="!store.editable" @update:model-value="key(index, 'step', String($event))" />
        <USelect :model-value="change.tonic.alter" :items="alterations" :aria-label="$t('inspector.tonicAlter')"
          :disabled="!store.editable" @update:model-value="key(index, 'alter', Number($event))" />
        <USelect :model-value="change.tonic.octave" :items="[2, 3, 4, 5, 6]" :aria-label="$t('inspector.tonicOctave')"
          :disabled="!store.editable" @update:model-value="key(index, 'octave', Number($event))" />
      </div>
      <USelect :model-value="change.scale" :items="scales" :aria-label="$t('inspector.scaleAria')"
        :disabled="!store.editable" @update:model-value="key(index, 'scale', String($event))" />
    </div>
    <!-- 增加一段转调 -->
    <UButton v-if="store.draft.numbering.mode === 'MovableDo'" icon="i-lucide-plus" size="xs" color="neutral"
      variant="ghost" :label="$t('inspector.addKeyChange')" :disabled="!store.editable" @click="addKey" />
  </section>
</template>
