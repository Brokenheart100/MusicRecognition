import type { Ref } from 'vue'
import type { DocumentExport, Job, PageJob, RecentScore, Revision } from '~~/shared/types/score'
import { renderAnnotatedPageToPng } from '~/utils/media/imageExport'

// 导出动作需要的服务器能力子集；完整实现来自 useScoreServer。
export interface WorkspaceExportsServer {
  artifact: (id: string, version: number) => Promise<Blob>
  refresh: (options?: { includeSource?: boolean }) => Promise<void> | void
  exportMutation: { isPending: Readonly<Ref<boolean>>; mutateAsync: () => Promise<unknown> }
}

export interface WorkspaceExportsOptions {
  active: Readonly<Ref<RecentScore | null>>
  currentJobId: Readonly<Ref<string>>
  revision: Readonly<Ref<Revision | null>>
  dirty: Readonly<Ref<boolean>>
  multiPage: Readonly<Ref<boolean>>
  pages: Readonly<Ref<PageJob[]>>
  documentJob: Readonly<Ref<Job | null>>
  documentExport: Readonly<Ref<DocumentExport | null>>
  imageExporting: Ref<boolean>
  groupExporting: Ref<boolean>
  groupExportProgress: Ref<{ done: number; total: number }>
  error: Ref<string>
  server: WorkspaceExportsServer
  problem: (cause: unknown) => string
}

// 单页 PDF/PNG、分组 PNG 和整份合并 PDF 的导出动作；与草稿编辑、上传和服务器同步分离。
export function useWorkspaceExports(options: WorkspaceExportsOptions) {
  const { active, currentJobId, revision, dirty, multiPage, pages, documentJob, documentExport, imageExporting, groupExporting, groupExportProgress, error, server, problem } = options
  const { t } = useI18n()
  // 用临时 URL 触发浏览器下载，1 秒后释放 URL，给下载留出启动时间。
  function downloadBlob(blob: Blob, name: string) {
    const url = URL.createObjectURL(blob); const link = document.createElement('a')
    link.href = url; link.download = name; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
  // 下载当前页的标注 PDF：要求修订已排版完成且没有未保存改动。
  async function download() {
    if (!active.value || !currentJobId.value || !revision.value || revision.value.state !== 'Ready' || dirty.value) return
    try {
      const blob = await server.artifact(currentJobId.value, revision.value.version)
      downloadBlob(blob, t('store.annotatedFile', { name: active.value.name.replace(/\.[^.]+$/, ''), version: revision.value.version }))
    } catch (cause) { error.value = problem(cause) }
  }
  // 导出当前页为 PNG：把该修订已经排版好的标注 PDF 交给 PDF.js，以 300 DPI 光栅化。
  async function exportImage() {
    if (imageExporting.value || !active.value || !currentJobId.value || !revision.value || revision.value.state !== 'Ready' || dirty.value) return
    const id = currentJobId.value
    const version = revision.value.version
    const name = active.value.name.replace(/\.[^.]+$/, '')
    imageExporting.value = true
    try {
      const blob = await server.artifact(id, version)
      const image = await renderAnnotatedPageToPng(blob)
      downloadBlob(image, t('store.annotatedImage', { name, version }))
    } catch (cause) {
      error.value = cause instanceof Error && cause.message === 'image-export-failed' ? t('store.imageExportFailed') : problem(cause)
    } finally { imageExporting.value = false }
  }
  // 分组导出：按页面拆成若干组，每组逐页生成 PNG；一组下载完再处理下一组。
  async function exportPageGroups(groups: number[][]) {
    if (groupExporting.value || !active.value || !multiPage.value || dirty.value || !groups.length) return false
    const pageMap = new Map(pages.value.map(page => [page.number, page]))
    const pageNumbers = groups.flat()
    if (!pageNumbers.length || pageNumbers.some(number => {
      const page = pageMap.get(number)
      return !page || page.state !== 'Ready' || page.exportState !== 'Ready'
    })) return false
    // 先固定乐谱名，下载过程中切换页面也不会影响这一批文件的名字。
    const name = active.value.name.replace(/\.[^.]+$/, '')
    const total = pageNumbers.length
    groupExportProgress.value = { done: 0, total }
    groupExporting.value = true
    try {
      let groupNumber = 0
      for (const group of groups) {
        groupNumber += 1
        for (const number of group) {
          const page = pageMap.get(number)
          if (!page) continue
          const blob = await server.artifact(page.id, page.currentRevision)
          const image = await renderAnnotatedPageToPng(blob)
          downloadBlob(image, t('store.groupAnnotatedImage', { name, group: groupNumber, page: page.number, version: page.currentRevision }))
          groupExportProgress.value = { done: groupExportProgress.value.done + 1, total }
          // 一次点击触发多个下载时浏览器可能要求授权，留出间隔让每个下载开始。
          await new Promise(resolve => setTimeout(resolve, 300))
        }
      }
      return true
    } catch (cause) {
      error.value = cause instanceof Error && cause.message === 'image-export-failed' ? t('store.imageExportFailed') : problem(cause)
      return false
    } finally {
      groupExporting.value = false
    }
  }
  // 请求把多页标注合并成一份 PDF。
  async function exportDocument() {
    // 所有页都识别和排版完成且没有未保存改动，才允许开始合并。
    if (server.exportMutation.isPending.value || !active.value || !multiPage.value || pages.value.length !== documentJob.value?.pageCount || pages.value.some(p => p.state !== 'Ready' || p.exportState !== 'Ready') || dirty.value) return
    try { await server.exportMutation.mutateAsync(); await server.refresh() }
    catch (cause) { error.value = problem(cause) }
  }
  // 下载已经合并好的整份标注 PDF。
  async function downloadDocument() {
    if (!active.value || documentExport.value?.state !== 'Ready') return
    try {
      const blob = await server.artifact(active.value.id, documentExport.value.version)
      downloadBlob(blob, t('store.fullAnnotatedFile', { name: active.value.name.replace(/\.[^.]+$/, ''), version: documentExport.value.version }))
    } catch (cause) { error.value = problem(cause) }
  }
  return { download, exportImage, exportPageGroups, exportDocument, downloadDocument }
}
