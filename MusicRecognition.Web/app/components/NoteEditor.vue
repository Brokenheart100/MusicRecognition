<script setup lang="ts">
import type { Pitch, Step } from '~~/shared/types/score'
const { t } = useI18n()
const emit = defineEmits<{ place: [] }>()
const store = useWorkspaceStore()
// 七个音名（白键）和五种升降记号：-2 重降、-1 降、0 还原、+1 升、+2 重升。
const steps: Step[] = ['C', 'D', 'E', 'F', 'G', 'A', 'B']
const alterations = computed(() => [{ label: t('inspector.alterDoubleFlat'), value: -2 }, { label: t('inspector.alterFlat'), value: -1 }, { label: t('inspector.alterNatural'), value: 0 }, { label: t('inspector.alterSharp'), value: 1 }, { label: t('inspector.alterDoubleSharp'), value: 2 }])
// 选中音符的当前音高：草稿里修正过的优先，否则用服务器识别值。
const currentPitch = computed(() => store.selectedId ? store.pitch(store.selectedId) : null)
const hasAnnotation = computed(() => store.annotations?.annotations.some(n => n.noteId === store.selectedId)
  || store.draft.addedNotes.some(note => note.id === store.selectedId))
// 人工修正选中音符的音名、八度或升降号，写入草稿。
function pitch(field: keyof Pitch, value: string | number) {
// 没有选中音符或拿不到音高时直接忽略。
  if (!store.selectedId || !currentPitch.value) return
  store.correct(store.selectedId, { ...currentPitch.value, [field]: value })
}
</script>

<template>
      <section class="inspector-section note-editor">
        <div class="section-label">{{ $t('inspector.noteDetails') }} <span class="section-label-en">NOTE DETAILS</span></div>
        <template v-if="store.selected && currentPitch">
<!-- 手工补录的音符带标记，便于和识别结果区分 -->
          <div v-if="store.selected.manual" class="mb-2"><UBadge color="neutral" variant="soft" size="sm" :label="$t('inspector.manualBadge')" /></div>
<!-- 当前音高写法：音名 + 升降号 + 八度，旁边是它的小节和声部信息 -->
          <div class="pitch-display"><span>{{ currentPitch.step }}<small>{{ currentPitch.alter > 0 ? '♯'.repeat(currentPitch.alter) : '♭'.repeat(-currentPitch.alter) }}</small><sub>{{ currentPitch.octave }}</sub></span><span class="note-meta">{{ $t('inspector.measure', { n: store.selected.measure }) }}<br>{{ $t('inspector.staffVoice', { staff: store.selected.staff, voice: store.selected.voice || $t('inspector.unassigned') }) }}</span></div>
<!-- 音名、八度、升降号三个下拉；改动记入草稿，保存后生成新修订 -->
          <div class="pitch-fields">
            <UFormField :label="$t('inspector.step')" size="xs">
              <USelect :model-value="currentPitch.step" :items="steps" :aria-label="$t('inspector.step')" :disabled="!store.editable" class="w-full" @update:model-value="pitch('step', String($event))" />
            </UFormField>
<!-- 八度范围 0~9，和领域层音高的合法范围一致 -->
            <UFormField :label="$t('inspector.octave')" size="xs">
              <USelect :model-value="currentPitch.octave" :items="[0, 1, 2, 3, 4, 5, 6, 7, 8, 9]" :aria-label="$t('inspector.octave')" :disabled="!store.editable" class="w-full" @update:model-value="pitch('octave', Number($event))" />
            </UFormField>
          </div>
          <UFormField :label="$t('inspector.accidental')" size="xs">
            <USelect :model-value="currentPitch.alter" :items="alterations" :aria-label="$t('inspector.accidental')" :disabled="!store.editable" class="w-full" @update:model-value="pitch('alter', Number($event))" />
          </UFormField>
<!-- 提示这个音符的音高被人工改过，和识别结果不同 -->
          <p v-if="store.draft.pitches[store.selected.id]" class="field-help accent-text">{{ $t('inspector.pitchChanged') }}</p>
<!-- 三个动作：手动放置数字、隐藏或显示数字、恢复自动排版位置 -->
          <div class="note-actions">
            <UButton icon="i-lucide-move" color="neutral" variant="soft" :label="$t('inspector.place')" :disabled="!store.editable || !hasAnnotation"
              aria-keyshortcuts="P" :title="$t('inspector.placeShortcut')" @click="emit('place')" />
            <UButton :icon="store.placement(store.selected.id)?.hidden ? 'i-lucide-eye' : 'i-lucide-eye-off'" color="neutral" variant="ghost"
              :label="store.placement(store.selected.id)?.hidden ? $t('inspector.show') : $t('inspector.hide')" :disabled="!store.editable" @click="store.hide(store.selected.id)" />
            <UButton icon="i-lucide-rotate-ccw" color="neutral" variant="ghost" :label="$t('inspector.auto')" :disabled="!store.editable" @click="store.automatic(store.selected.id)" />
            <UButton v-if="store.selected.manual" icon="i-lucide-trash-2" color="error" variant="ghost" :label="$t('inspector.removeNote')"
              :disabled="!store.editable" @click="store.removeManualNote(store.selected.id)" />
          </div>
          <p class="field-help">{{ $t('inspector.dragHelp') }}</p>
        </template>
<!-- 没选中音符时的占位提示，告诉用户点画布上的音符 -->
        <UEmpty v-else variant="naked" size="sm" icon="i-lucide-mouse-pointer-2" :title="$t('inspector.emptyTitle')"
          :ui="{ root: 'gap-2 p-0 pb-2', header: 'gap-1', title: 'text-[11px] font-normal text-muted', description: 'text-[10px] leading-5' }">
          <template #description>
            <span>{{ $t('inspector.emptyLine1') }}<br>{{ $t('inspector.emptyLine2') }}</span>
          </template>
        </UEmpty>
      </section>
</template>
