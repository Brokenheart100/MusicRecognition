<script setup lang="ts">
import { computed, nextTick, watch } from 'vue'
import type { Annotation, Annotations, Note } from '~~/shared/types/score'
import { previewAddedAnnotation, previewAnnotation, previewNumberedLabel } from '~/utils/score/annotationPreview'
import ClefEventLayer from './ClefEventLayer.vue'
import { useClefMarkers } from '~/composables/canvas/useClefMarkers'
import { useCanvasInteractions } from '~/composables/canvas/useCanvasInteractions'
import type { AddNoteContext } from '~/composables/canvas/useCanvasInteractions'
import { useScoreCanvasRenderer } from '~/composables/canvas/useScoreCanvasRenderer'
// 乐谱画布：把 PDF 的一页渲染（render）到 canvas 上，再叠一层透明 SVG 画标注。
// 下层 canvas 是原谱图像，上层 SVG 画简谱数字、选中框、拖拽预览和框选矩形。
// 用户能在这里点选音符、拖动简谱数字调整标注位置（placement）、框选一批音符，
// 也能用点一下放一个的方式，手动摆放自动排版没放好的数字。
// 它只负责显示和收集手势，真正的数据改动都调用 workspace store。

// 父组件传入的显示选项：缩放百分比、是否显示简谱、只看哪个五线谱（staff）和声部（voice）。
const props = defineProps<{ zoom: number; labels: boolean; clefLabels: boolean; staff: string; voice: string }>()
// 手工补录时把点击位置和最近音符的上下文交给父组件，由它打开音高选择框。
const emit = defineEmits<{ 'add-note': [context: AddNoteContext] }>()
// store 是唯一的数据来源；舞台、SVG、canvas 和承载页面旋转的组由渲染层返回给模板绑定。
const store = useWorkspaceStore()
const { t } = useI18n()
const {
  stage, svgEl, canvas, group,
  renderPhase, renderError, rendered, pageLayout, physical, display, paperWidth, matrix, loadSource,
} = useScoreCanvasRenderer(() => props.zoom)

const displayDraft = computed(() => store.layoutPreview?.draft ?? store.draft)
// 当前筛选下要显示的音符：按谱表和声部过滤，画布和键盘导航共用同一份清单。
const visibleNotes = computed(() => (store.layoutPreview?.notes ?? store.notes).filter(n => (props.staff === 'all' || String(n.staff) === props.staff) && (props.voice === 'all' || String(n.voice) === props.voice)))
// 键盘无障碍（roving tabindex）：整组音符只让一个能 Tab 聚焦，优先当前选中项。
const rovingId = computed(() => visibleNotes.value.some(note => note.id === store.selectedId) ? store.selectedId : visibleNotes.value[0]?.id ?? null)
// 把服务器下发的标注和本地草稿合并成可以直接画的列表：
// 这里会算每个文字的最终字号、颜色和缩放后的几何尺寸，是画布最核心的一段计算。
const entries = computed(() => {
  const preview = store.layoutPreview
  if (!preview) return []
  const { annotations, draft, revision: { score: snapshot } } = preview
  const byNoteId = new Map(annotations.annotations.map(annotation => [annotation.noteId, annotation]))
  const addedIds = new Set(draft.addedNotes.map(note => note.id))
// factor 是像素到 PDF 点的换算比例：有页面几何信息时用 72 除以光栅 DPI，
// 否则按 A4 纸宽 595.28 点与图片宽度的比例估算。
  const factor = annotations.pdfGeometry ? 72 / annotations.pdfGeometry.rasterDpi : 595.2755905512 / annotations.width
  return visibleNotes.value.flatMap(note => {
    const saved = byNoteId.get(note.id)
    if (!saved && !addedIds.has(note.id)) return []
    const style = draft.styles[note.id] ?? draft.annotationStyle
    const savedStyle = note.style ?? snapshot.annotationStyle
    // Keep the server's per-chord fitted size after saving. Only unsaved switches
    // from a fixed size show the preferred automatic size until export lays it out.
// 最终字号有三种来源：草稿指定值、服务端保存值、按五线谱行距自动推荐。
    const pixels = style.fontSizePoints == null
      ? saved && savedStyle?.fontSizePoints == null ? saved.fontSize : preferredAnnotationPixels(snapshot.interline, factor)
      : Math.round(style.fontSizePoints / factor)
    const pitch = draft.pitches[note.id]
    const label = saved && pitch ? previewNumberedLabel(pitch, note.measure, draft.numbering) : null
    const display = saved
      ? label ? previewAnnotation(saved, label, annotations.glyphs) : saved
      : previewAddedAnnotation(note, pixels, annotations)
// 字号变化会等比例缩放标注的宽、高、基线和八度点，保证文字和图形不变形。
    const ratio = pixels / display.fontSize
    return [{ ...display, color: style.color, fontSize: pixels, width: display.width * ratio, height: display.height * ratio,
      baselineOffset: display.baselineOffset.map(value => value * ratio) as [number, number],
      dots: display.dots.map(dot => dot.map(value => value * ratio) as [number, number, number]),
      paths: glyphPaths(display.text, annotations.glyphs) }]
  })
})
// 当前选中音符对应的标注，用来画音符头到数字的引导线。
const selectedAnnotation = computed(() => entries.value.find(a => a.noteId === store.selectedId))
// Mark notes whose annotation has no visible number, whether the layout left it
// pending or a manual draft was cleared. A missing annotation entry has no
// placement flow behind it, so it is not signalled here; hidden annotations are
// intentionally silent.
// unannotatedIds 统计该有数字却没有的音符，画布会给它们画一个提示圈。
const unannotatedIds = computed(() => {
  const byId = new Map(entries.value.map(a => [a.noteId, a]))
  return new Set(visibleNotes.value.flatMap(note => {
    const annotation = byId.get(note.id)
    if (!annotation || displayDraft.value.placements[note.id]?.hidden || annotation.status === 'hidden') return []
    return location(annotation) ? [] : [note.id]
  }))
})
const unannotatedCount = computed(() => unannotatedIds.value.size)
const { clefMarkers } = useClefMarkers(() => props.staff)
const {
  placing, adding, addingClef, marquee, drag,
  pointerDown, pointerMove, pointerUp, start, onClefPointerDown,
  beginPlaceCurrent, beginAddNote, beginAddClef, cancelInteraction,
  nextPending, nextUnannotated, moveSelection,
  resetForSourceChange, resetForSelectionChange,
} = useCanvasInteractions({
  labels: () => props.labels,
  emitAddNote: context => emit('add-note', context),
  svgEl, group, physical, visibleNotes, entries, selectedAnnotation, unannotatedIds,
  location,
})

// 一个标注最终画在哪里：拖动中看临时偏移，否则看草稿里手动放置的坐标，
// 再否则用服务器排版给出的位置（labelBounds 左上角）；返回 null 表示没有位置、不画。
function location(a: Annotation): readonly [number, number] | null {
  const anchor = drag.value?.anchors.find(value => value.id === a.noteId)
  if (anchor && drag.value) return [anchor.x + drag.value.dx, anchor.y + drag.value.dy]
  const p = displayDraft.value.placements[a.noteId]
  return p?.x != null && p.y != null ? [p.x, p.y] : a.labelBounds ? [a.labelBounds[0], a.labelBounds[1]] : null
}
// 生成读屏软件念给用户听的音符描述；没有可见数字的音符会额外说明。
function noteAria(note: Note) {
  const base = t('canvas.noteTargetAria', { step: note.pitch.step, octave: note.pitch.octave, measure: note.measure, staff: note.staff })
  return unannotatedIds.value.has(note.id) ? `${base} ${t('canvas.unannotatedNoteAria')}` : base
}
// 服务器把简谱数字转成了矢量字形（glyph）路径，这里按字符顺序排好路径和横向偏移；
// 草稿可能用到旧修订未提供的字形，遇到这种情况就用 SVG 文字显示。
function glyphPaths(text: string, font?: Annotations['glyphs']) {
  if (!font) return null
  const paths: { path: string; x: number }[] = []
  let x = 0
  for (const char of text) {
    const glyph = font.characters[char]
    if (!glyph?.path) return null
    paths.push({ path: glyph.path, x })
    x += glyph.advance
  }
  return paths
}
// 切换乐谱或页面时先清掉拖拽、框选、放置和新增谱号状态，再加载新的原稿文件；
// 触发点留在画布里，是因为重置交互状态和 PDF 生命周期分属两层。
watch(() => store.source, async (source, previousSource) => {
  resetForSourceChange()
  await loadSource(source, previousSource)
}, { immediate: true })
// 选中音符变化时把它滚动到可视区域；如果焦点原来在某个音符上，就把焦点跟过去。
watch(() => store.selectedId, async (id) => {
  resetForSelectionChange(id)
  const restoreFocus = !!document.activeElement?.closest('.note-target')
  await nextTick()
  const target = id ? stage.value?.querySelector<HTMLElement>(`.note-target[data-note-id="${id}"]`) : null
  target?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
  if (restoreFocus && target) target.focus({ preventScroll: true })
})
// 暴露给父组件（ScoreWorkspace 和页面）调用的方法，用于快捷键和按钮控制画布。
defineExpose({ beginPlaceCurrent, beginAddNote, beginAddClef, cancelInteraction, nextPending, nextUnannotated, unannotatedCount, moveSelection })
</script>

<template>
<!-- 画布舞台：负责加载或错误提示、纸张容器、原谱层和标注层 -->
  <div ref="stage" class="score-stage" :class="{ 'is-placing': placing, 'is-adding': adding, 'is-adding-clef': addingClef }">
<!-- 手工补录提示条：提醒点击漏掉的音符位置，并提供取消按钮 -->
    <div v-if="adding" class="placement-hint" role="status">
      <UIcon name="i-lucide-plus" /> {{ $t('canvas.addNoteHint') }}
      <UButton size="xs" color="neutral" variant="ghost" :label="$t('canvas.cancelAddNote')" @click="adding = false" />
    </div>
<!-- 新增谱号提示条：提醒点击原谱位置，并提供取消按钮 -->
    <div v-if="addingClef" class="placement-hint" role="status">
      <UIcon name="i-lucide-plus" /> {{ $t('canvas.addClefHint') }}
      <UButton size="xs" color="neutral" variant="ghost" :label="$t('canvas.cancelAddClef')" @click="addingClef = false" />
    </div>
<!-- 放置模式提示条：提醒点一下放数字，并提供取消按钮 -->
    <div v-if="placing" class="placement-hint" role="status">
      <UIcon name="i-lucide-mouse-pointer-2" /> {{ $t('canvas.placeHint') }}
      <UButton size="xs" color="neutral" variant="ghost" :label="$t('canvas.cancelPlacement')" @click="placing = false" />
    </div>
<!-- PDF 渲染失败时显示错误文字，不再显示加载动画 -->
    <div v-if="renderError" class="preview-error" role="alert">{{ renderError }}</div>
<!-- 原稿还没下载完时的加载提示 -->
    <div v-else-if="!store.source" class="preview-loading">
      <UIcon name="i-lucide-loader-circle" class="spin" />
      <p>{{ $t('canvas.opening') }}</p>
    </div>
<!-- 纸张容器：宽高比按页面真实宽高，缩放只改宽度，高度自动跟着变 -->
    <div v-else class="score-paper"
      :style="{ width: `${paperWidth}px`, aspectRatio: `${display.width} / ${display.height}` }"
      :data-rendered="rendered" data-testid="score-paper">
<!-- 原谱层：PDF 页画在 canvas 上；扫描图片没有 PDF 时用 img 显示 -->
      <canvas v-if="store.source.pdf" v-show="rendered" ref="canvas" class="pdf-canvas" :aria-label="$t('canvas.pdfAria')" />
<!-- 扫描照片不是 PDF，直接显示图片；图片加载完再显示标注层，避免先画出错位 -->
      <img v-else :src="store.source.url" :alt="$t('canvas.pdfAria')" class="scan-image" @load="rendered = true">
<!-- 读取 PDF 或渲染中的遮罩和进度条 -->
      <div v-if="store.source.pdf && !rendered && renderPhase !== 'idle'" class="paper-loading" role="status" aria-live="polite">
        <span><UIcon name="i-lucide-loader-circle" class="spin" /> {{ renderPhase === 'loading' ? $t('canvas.reading') : $t('canvas.rendering') }}</span>
        <div class="paper-progress">
          <UProgress :model-value="null" color="primary" size="sm" animation="swing"
            :ui="{ base: 'h-[3px]' }" :get-value-label="() => t('canvas.renderProgressAria')"
            :get-value-text="() => t('canvas.processing')" />
        </div>
      </div>
<!-- 标注层：透明 SVG 铺在纸上，viewBox 与页面像素一一对应；
     所有点选、拖拽、框选手势都从这一层进入 -->
      <svg v-if="pageLayout" v-show="rendered" ref="svgEl" class="annotation-overlay"
        :viewBox="`0 0 ${display.width} ${display.height}`" :aria-label="$t('canvas.notationLayerAria')"
        :class="{ 'is-selecting': marquee }" @pointerdown="pointerDown"
        @pointermove="pointerMove" @pointerup="pointerUp" @pointercancel="drag = null; marquee = null">
<!-- 承载页面旋转的组：里面的坐标都是旋转前的纸张坐标 -->
        <g ref="group" :transform="matrix">
<!-- 谱号事件层：放在简谱数字和音符热区下方，不遮挡音符拖动、框选与点选 -->
          <ClefEventLayer :markers="clefMarkers" :selected-id="store.selectedClefId" :show-labels="clefLabels"
            @select="store.selectClef" @press="onClefPointerDown" />
<!-- 每个音符的简谱数字：可拖动、可点选；没位置或被隐藏的就不画 -->
          <g v-for="a in entries" :key="`label-${a.noteId}`">
            <g v-if="labels && location(a) && !displayDraft.placements[a.noteId]?.hidden"
              :transform="`translate(${location(a)![0]} ${location(a)![1]})`" class="annotation-label"
              :data-note-id="a.noteId" @pointerdown.stop="start($event, a.noteId)">
<!-- 透明命中矩形：扩大点击范围，同时显示选中和手动放置状态 -->
              <rect x="0" y="0" :width="a.width" :height="a.height" class="label-hit"
                :class="{ 'is-selected': store.selectedId === a.noteId, 'is-in-selection': store.selection.includes(a.noteId), 'is-manual': displayDraft.placements[a.noteId] }" />
<!-- 用服务器给的矢量字形画数字；字号变化时通过 scale 缩放，字形不会模糊 -->
              <g v-if="a.paths" :transform="`translate(${a.baselineOffset[0]} ${a.baselineOffset[1]}) scale(${a.fontSize / pageLayout.glyphs.unitsPerEm} ${-a.fontSize / pageLayout.glyphs.unitsPerEm})`"
                :fill="a.color">
                <path v-for="(glyph, index) in a.paths" :key="index" :d="glyph.path"
                  :transform="`translate(${glyph.x} 0)`" />
              </g>
<!-- 旧修订缺少草稿所需的字形时，用浏览器字体预览完整标注 -->
              <text v-else :x="a.baselineOffset[0]" :y="a.baselineOffset[1]"
                :font-size="a.fontSize" :fill="a.color">{{ a.text }}</text>
<!-- 八度点：数字上方或下方的小圆点，表示高八度或低八度 -->
              <circle v-for="(dot, index) in a.dots" :key="index" :cx="dot[0]" :cy="dot[1]" :r="dot[2]" :fill="a.color" />
            </g>
          </g>
<!-- 音符热区：每个音符头周围一块透明区域，负责点选、聚焦和无障碍角色 -->
          <g v-for="note in visibleNotes" :key="note.id" role="button" :tabindex="note.id === rovingId ? 0 : -1"
            :aria-label="noteAria(note)"
            class="note-target" :data-note-id="note.id" @pointerdown.stop="start($event, note.id)"
            @keydown.enter.prevent="store.selectedId = note.id" @keydown.space.prevent="store.selectedId = note.id"
            @focus="store.selectedId = note.id">
<!-- 该有简谱数字却缺失时的提醒圈（只提示，不拦截点击） -->
            <circle v-if="unannotatedIds.has(note.id)" class="note-attention"
              :cx="note.bounds.x + note.bounds.width / 2" :cy="note.bounds.y + note.bounds.height / 2"
              :r="Math.max(note.bounds.width, note.bounds.height) / 2 + 7"
              vector-effect="non-scaling-stroke" aria-hidden="true" />
<!-- 键盘焦点环：用非缩放描边，缩放时线条粗细保持不变 -->
            <rect class="note-focus-ring" :x="note.bounds.x - 9" :y="note.bounds.y - 9"
              :width="note.bounds.width + 18" :height="note.bounds.height + 18" rx="7"
              vector-effect="non-scaling-stroke" aria-hidden="true" />
            <rect :x="note.bounds.x - 5" :y="note.bounds.y - 5" :width="note.bounds.width + 10"
              :height="note.bounds.height + 10" rx="5" class="head-hit"
              :class="{ 'is-selected': store.selectedId === note.id, 'is-in-selection': store.selection.includes(note.id) }" />
          </g>
<!-- 选中标注时，从音符头到数字中心画一条细引导线，帮助确认对应关系 -->
          <line v-if="store.selected && selectedAnnotation && location(selectedAnnotation)"
            :x1="store.selected.bounds.x + store.selected.bounds.width / 2"
            :y1="store.selected.bounds.y + store.selected.bounds.height / 2"
            :x2="location(selectedAnnotation)![0] + selectedAnnotation.width / 2"
            :y2="location(selectedAnnotation)![1] + selectedAnnotation.height / 2" class="selection-link" />
        </g>
<!-- 框选矩形：只在真正拖动后显示 -->
        <rect v-if="marquee && marquee.moved" class="marquee"
          :x="Math.min(marquee.startX, marquee.x)" :y="Math.min(marquee.startY, marquee.y)"
          :width="Math.abs(marquee.x - marquee.startX)" :height="Math.abs(marquee.y - marquee.startY)" />
      </svg>
    </div>
<!-- 纸张下方的小字说明，提示数字可以拖动校正 -->
    <p v-if="pageLayout" class="paper-caption">{{ $t('canvas.caption') }}</p>
  </div>
</template>
