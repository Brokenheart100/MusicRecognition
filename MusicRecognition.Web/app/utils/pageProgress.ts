// 每页两段进度：识别（JobState）与排版（当前修订的 ExportState）。
// 后端目前只给出阶段状态，没有百分比；这里只把已知里程碑投影成进度条，
// 运行中的阶段返回 null 让界面显示不确定动画，绝不按耗时编造百分比。
export type PageProgressSnapshot = { state: string; exportState: string | null }

// waiting 未开始、queued 已入队、processing 运行中、done 已完成、failed 失败、cancelled 已取消。
export type PagePhaseState = 'waiting' | 'queued' | 'processing' | 'done' | 'failed' | 'cancelled'

// 与 i18n 的 pageStatus.* 文案一一对应。
export type PageStatusKey =
  | 'failed' | 'queued' | 'processing' | 'cancelling' | 'cancelled'
  | 'layoutFailed' | 'layoutQueued' | 'layout' | 'ready' | 'waiting'

export type PagePhaseProgress = {
  state: PagePhaseState
  // 0 或 100 表示确定进度；null 表示进行中但无法知道具体比例。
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

export function pageProgress(page: PageProgressSnapshot): PageProgress {
  return {
    statusKey: statusKey(page),
    recognition: recognitionPhase(page.state),
    layout: layoutPhase(page.exportState),
  }
}

function recognitionPhase(state: string): PagePhaseProgress {
  switch (state) {
    case 'Queued': return { state: 'queued', value: 0, ariaKey: 'queued' }
    case 'Processing': return { state: 'processing', value: null, ariaKey: 'processing' }
    // 仍在停止过程中；进度条继续显示运行态，直到后端落成 Cancelled。
    case 'Cancelling': return { state: 'processing', value: null, ariaKey: 'cancelling' }
    case 'Ready': return { state: 'done', value: 100, ariaKey: 'ready' }
    case 'Failed': return { state: 'failed', value: 100, ariaKey: 'failed' }
    case 'Cancelled': return { state: 'cancelled', value: 0, ariaKey: 'cancelled' }
    default: return { state: 'waiting', value: 0, ariaKey: 'waiting' }
  }
}

function layoutPhase(exportState: string | null): PagePhaseProgress {
  switch (exportState) {
    case 'Queued': return { state: 'queued', value: 0, ariaKey: 'layoutQueued' }
    case 'Processing': return { state: 'processing', value: null, ariaKey: 'layout' }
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
