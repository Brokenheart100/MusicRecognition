<script setup lang="ts">
import type { ClefMarker } from '~/composables/canvas/useClefMarkers'

// 谱号事件覆盖层：只负责谱号框、选中环和可选的框内文字标注，不处理 PDF 或音符。
// 框始终保留并响应点选；showLabels 默认由页面关闭。
const props = defineProps<{ markers: ClefMarker[]; selectedId: string | null; showLabels: boolean }>()
const emit = defineEmits<{ select: [id: string]; press: [event: PointerEvent, id: string] }>()
</script>

<template>
  <g class="clef-event-layer">
    <g v-for="marker in props.markers" :key="marker.id" class="clef-event"
      :class="['is-' + marker.status, { 'is-flagged': marker.flagged, 'is-selected': props.selectedId === marker.id }]"
      :data-clef-id="marker.id" :data-clef-status="marker.status" role="button" tabindex="0"
      :aria-label="marker.ariaLabel" @pointerdown.stop="emit('press', $event, marker.id)"
      @keydown.enter.prevent="emit('select', marker.id)" @keydown.space.prevent="emit('select', marker.id)">
      <title>{{ marker.ariaLabel }}</title>
      <rect class="clef-box" :x="marker.left" :y="marker.top" :width="marker.width" :height="marker.height"
        :rx="Math.min(8, marker.width * 0.18)" vector-effect="non-scaling-stroke" />
      <rect v-if="props.selectedId === marker.id" class="clef-ring" :x="marker.left - marker.ringPad"
        :y="marker.top - marker.ringPad" :width="marker.width + marker.ringPad * 2"
        :height="marker.height + marker.ringPad * 2" :rx="Math.min(10, marker.width * 0.22)"
        vector-effect="non-scaling-stroke" aria-hidden="true" />
      <!-- 谱号框始终保留；只有打开“谱号标注”开关时才写框内文字和待确认标记。 -->
      <text v-if="props.showLabels" class="clef-label" :x="marker.centerX" :y="marker.centerY"
        :font-size="marker.fontSize" text-anchor="middle" dominant-baseline="central"
        aria-hidden="true">{{ marker.label }}</text>
    </g>
  </g>
</template>
