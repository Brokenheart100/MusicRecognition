import type { RecentScoreState } from '../../../shared/types/score'
import { pageLayoutReady } from './pageProgress'

// 侧栏“最近乐谱”的状态投影：识谱完成（Job Ready）不等于标注排版完成（Revision Ready）。
// 多页取各页当前修订的 exportState；单页取最新修订的 state，不能拿正在查看的历史修订冒充。
type RecentJob = {
  state: string
  pageCount?: number
  currentRevision?: number
  pages?: readonly { state: string; exportState?: string | null }[] | null
}
type RecentRevision = { version: number; state: string } | null | undefined

export function recentScoreState(job: RecentJob | null | undefined, revision: RecentRevision, selectedVersion = 0): RecentScoreState | undefined {
  if (!job) return undefined
  // 排队、识别、取消、失败、部分完成仍以任务状态为准；只有 Ready 需要继续核对排版。
  if (job.state !== 'Ready') return job.state as RecentScoreState
  const pages = job.pages ?? []
  if ((job.pageCount ?? 1) > 1) {
    if (pages.some(page => page.exportState === 'Failed')) return 'LayoutFailed'
    if (!pages.length || pages.length !== (job.pageCount ?? pages.length)) return 'Layout'
    // 只要还有一页的当前修订未排版完成，整份乐谱就不算就绪。
    return pages.every(pageLayoutReady) ? 'Ready' : 'Layout'
  }
  const latest = job.currentRevision ?? 0
  if (!latest) return 'Layout'
  if (!revision || revision.version !== latest) {
    // 跟随最新修订但快照尚未返回时只能算等待排版；查看历史版本时不据此改写侧栏状态。
    return selectedVersion && selectedVersion !== latest ? undefined : 'Layout'
  }
  if (revision.state === 'Failed') return 'LayoutFailed'
  return revision.state === 'Ready' ? 'Ready' : 'Layout'
}
