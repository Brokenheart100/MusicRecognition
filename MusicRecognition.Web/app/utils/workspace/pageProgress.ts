// 每页两段进度：识别（JobState）与排版（当前修订的 ExportState）。
// 后端在运行中上报真实阶段进度（0–99）；这里把它映射成确定百分比。
// 后端缺失/损坏进度时退回不确定动画，绝不按耗时编造数字；100 只在阶段真正完成时出现。
export type PageProgressSnapshot = {
  state: string
  exportState: string | null
  recognitionProgress?: number | null
  layoutProgress?: number | null
}

// waiting 未开始、queued 已入队、processing 运行中、done 已完成、failed 失败、cancelled 已取消。
export type PagePhaseState = 'waiting' | 'queued' | 'processing' | 'done' | 'failed' | 'cancelled'

// 与 i18n 的 pageStatus.* 文案一一对应。
export type PageStatusKey =
  | 'failed' | 'queued' | 'processing' | 'cancelling' | 'cancelled'
  | 'layoutFailed' | 'layoutQueued' | 'layout' | 'ready' | 'waiting'

export type PagePhaseProgress = {
  state: PagePhaseState
  // 0–99 表示进行中的阶段进度；100 表示完成；null 表示旧后端/暂无真实进度。
  value: number | null
  // 读屏用的阶段文案。
  ariaKey: PageStatusKey
}

export type PageProgress = {
  // 当前最需要用户注意的整体阶段，用于每页的状态文字。
  statusKey: PageStatusKey
  recognition: PagePhaseProgress
  layout: PagePhaseProgress
}

// 进度右侧的展示：运行中/排队/完成为数字百分比；失败、取消、旧后端暂无进度用短文案，避免误导。
export type PagePercentDisplay = { kind: 'percent'; text: string } | { kind: 'failed' | 'cancelled' | 'pending' }

export function pageProgress(page: PageProgressSnapshot): PageProgress {
  return {
    statusKey: statusKey(page),
    recognition: recognitionPhase(page.state, page.recognitionProgress),
    layout: layoutPhase(page.exportState, page.layoutProgress),
  }
}

// 运行中进度只接受后端的有限数字，四舍五入并限制在 0–99；非法值按未知处理。
function runningProgress(value: number | null | undefined): number | null {
  if (typeof value !== 'number' || !Number.isFinite(value)) return null
  return Math.min(99, Math.max(0, Math.round(value)))
}

export function percentDisplay(phase: PagePhaseProgress): PagePercentDisplay {
  if (phase.state === 'failed') return { kind: 'failed' }
  if (phase.state === 'cancelled') return { kind: 'cancelled' }
  if (phase.value === null) return { kind: 'pending' }
  return { kind: 'percent', text: `${phase.value}%` }
}

// 失败/取消/未知用 i18n 短文案替代百分比；数字和短文案的翻译键统一在这里映射，
// 页面卡片、处理卡和读屏名称共用，避免组件各自维护一份相同的分支。
export type PagePercentMessageKey = 'pageProgress.failed' | 'pageProgress.cancelled' | 'pageProgress.pending'
export type PagePercentTranslate = (key: PagePercentMessageKey) => string

export function percentLabel(phase: PagePhaseProgress, translate: PagePercentTranslate): string {
  const display = percentDisplay(phase)
  return display.kind === 'percent' ? display.text : translate(`pageProgress.${display.kind}`)
}

// 单页是否已经完成当前修订的排版：多页顶部统计、最近乐谱状态和阶段投影共用同一判定。
export type PageLayoutState = { state: string; exportState?: string | null }

export function pageLayoutReady(page: PageLayoutState): boolean {
  return page.state === 'Ready' && page.exportState === 'Ready'
}

function recognitionPhase(state: string, progress?: number | null): PagePhaseProgress {
  switch (state) {
    case 'Queued': return { state: 'queued', value: 0, ariaKey: 'queued' }
    case 'Processing': return { state: 'processing', value: runningProgress(progress), ariaKey: 'processing' }
    // 仍在停止过程中；保留最后上报的阶段进度，直到后端落成 Cancelled。
    case 'Cancelling': return { state: 'processing', value: runningProgress(progress), ariaKey: 'cancelling' }
    case 'Ready': return { state: 'done', value: 100, ariaKey: 'ready' }
    case 'Failed': return { state: 'failed', value: 100, ariaKey: 'failed' }
    case 'Cancelled': return { state: 'cancelled', value: 0, ariaKey: 'cancelled' }
    default: return { state: 'waiting', value: 0, ariaKey: 'waiting' }
  }
}

function layoutPhase(exportState: string | null, progress?: number | null): PagePhaseProgress {
  switch (exportState) {
    case 'Queued': return { state: 'queued', value: 0, ariaKey: 'layoutQueued' }
    case 'Processing': return { state: 'processing', value: runningProgress(progress), ariaKey: 'layout' }
    case 'Ready': return { state: 'done', value: 100, ariaKey: 'ready' }
    case 'Failed': return { state: 'failed', value: 100, ariaKey: 'layoutFailed' }
    case 'Cancelled': return { state: 'cancelled', value: 0, ariaKey: 'cancelled' }
    default: return { state: 'waiting', value: 0, ariaKey: 'waiting' }
  }
}

function statusKey(page: PageProgressSnapshot): PageStatusKey {
  switch (page.state) {
    case 'Queued': return 'queued'
    case 'Processing': return 'processing'
    case 'Cancelling': return 'cancelling'
    case 'Cancelled': return 'cancelled'
    case 'Failed': return 'failed'
    case 'Ready':
      switch (page.exportState) {
        case 'Queued': return 'layoutQueued'
        case 'Processing': return 'layout'
        case 'Ready': return 'ready'
        case 'Failed': return 'layoutFailed'
        // 识别已完成但尚未看到排版状态：仍属于等待处理，不能显示“已就绪”。
        default: return 'waiting'
      }
    default: return 'waiting'
  }
}
