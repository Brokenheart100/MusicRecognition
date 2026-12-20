import type { PDFDocumentProxy, RenderTask } from 'pdfjs-dist'
import { useDebounceFn, useElementSize } from '@vueuse/core'
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'

export interface CanvasPdfSource {
  url: string
  pdf: boolean
  blob: Blob
  pageId?: string
}

// 画布渲染层：加载 PDF 原稿并按纸张宽度画到 canvas，同时计算纸张尺寸、旋转和缩放几何。
// 交互状态在 ScoreCanvas 编排：换文档时要先重置拖拽/框选/放置/新增谱号，再调用 loadSource。
export function useScoreCanvasRenderer(zoom: () => number) {
  const store = useWorkspaceStore()
  const { t } = useI18n()
  // stage、svgEl、canvas、group 是模板需要直接绑定的四个 DOM 节点。
  const stage = ref<HTMLElement>()
  const svgEl = ref<SVGSVGElement>()
  const canvas = ref<HTMLCanvasElement>()
  const group = ref<SVGGElement>()
  // 实时测量画布容器宽度，纸张宽度跟着容器自适应，窗口缩放时不用手动计算。
  const { width: stageWidth } = useElementSize(stage)
  // 渲染的三段状态：空闲、读取 PDF、画到 canvas，供加载动画和遮罩使用。
  const renderPhase = ref<'idle' | 'loading' | 'rendering'>('idle')
  const renderError = ref('')
  const rendered = ref(false)
  // 后端还没给出页面尺寸时的兜底值：A4 纸在 216 DPI 下的像素大小（1786×2526）。
  const fallback = ref({ width: 1786, height: 2526 })
  const pageLayout = computed(() => store.layoutPreview?.annotations)
  // 页面的真实像素尺寸。PDF 坐标以点（1/72 英寸）为单位，乘上后端光栅化用的
  // DPI（每英寸像素数）再除以 72，就得到画布上的像素宽高；cropBox 是去掉白边后的可见区域。
  const physical = computed(() => {
    const data = pageLayout.value
    if (!data) return fallback.value
    const geometry = data.pdfGeometry
    if (!geometry) return { width: data.width, height: data.height }
    return { width: (geometry.cropBox[2] - geometry.cropBox[0]) * geometry.rasterDpi / 72, height: (geometry.cropBox[3] - geometry.cropBox[1]) * geometry.rasterDpi / 72 }
  })
  // 有些扫描页在 PDF 里标了旋转 90 度或 270 度，此时显示宽高要对调。
  const rotated = computed(() => [90, 270].includes(pageLayout.value?.pdfGeometry?.rotation ?? 0))
  // 最终用于显示的尺寸（已考虑旋转），SVG 的 viewBox 和纸张长宽比都用它。
  const display = computed(() => rotated.value ? { width: physical.value.height, height: physical.value.width } : physical.value)
  // 纸张显示宽度：最多 790 像素、最少 250 像素，并随缩放百分比变化。
  const paperWidth = computed(() => Math.min(790, Math.max(250, stageWidth.value - 64)) * zoom() / 100)
  // SVG 旋转矩阵：把原始页面坐标映射到旋转后的显示坐标，
  // 90 或 270 度时交换 x/y，180 度时两个方向都取反；0 度就是恒等变换。
  const matrix = computed(() => {
    const { width: w, height: h } = physical.value
    return ({ 0: 'matrix(1 0 0 1 0 0)', 90: `matrix(0 1 -1 0 ${h} 0)`, 180: `matrix(-1 0 0 -1 ${w} ${h})`, 270: `matrix(0 -1 1 0 0 ${w})` } as Record<number, string>)[pageLayout.value?.pdfGeometry?.rotation ?? 0]
  })
  // pdf 是当前 PDF 文档对象，task 是正在进行的渲染任务（新渲染前要取消旧的）。
  let pdf: PDFDocumentProxy | undefined
  let task: RenderTask | undefined
  // sequence 和 renderSequence 是两份票据号：异步结果回来时核对号码，
  // 号码对不上说明用户已经切页或再次缩放，旧结果直接丢弃，避免画面错乱。
  let sequence = 0
  let renderSequence = 0

  // 原稿是单页子 PDF。缩放时让现有画面随纸宽一起缩放，
  // 新位图在离屏画布画完后再一次性替换。
  async function paint() {
    const sourcePdf = pdf
    const target = canvas.value
    if (!sourcePdf || !target) return
    // 每次渲染取一个递增票号，异步返回时检查票号是否还是最新的，防止旧画面覆盖新画面。
    const ticket = ++renderSequence
    if (!rendered.value) renderPhase.value = 'rendering'
    const previousTask = task
    previousTask?.cancel()
    let frame: HTMLCanvasElement | undefined
    try {
      await previousTask?.promise.catch(() => { })
      if (ticket !== renderSequence) return
      const page = await sourcePdf.getPage(1)
      if (ticket !== renderSequence) return
      const original = page.getViewport({ scale: 1 })
      const width = paperWidth.value
      const viewport = page.getViewport({ scale: width / original.width })
      const ratio = Math.min(window.devicePixelRatio || 1, 2)
      frame = document.createElement('canvas')
      frame.width = Math.ceil(viewport.width * ratio)
      frame.height = Math.ceil(viewport.height * ratio)
      task = page.render({ canvas: frame, viewport, transform: [ratio, 0, 0, ratio, 0, 0] })
      await task.promise
      if (ticket !== renderSequence || width !== paperWidth.value || target !== canvas.value) return
      const context = target.getContext('2d')
      if (!context) throw new Error('Canvas 2D context is unavailable')
      // 在同一次同步操作中调整像素尺寸并复制位图，浏览器不会显示中间的空白画布。
      target.width = frame.width
      target.height = frame.height
      context.drawImage(frame, 0, 0)
      target.dataset.pdfTransform = JSON.stringify(viewport.transform)
      rendered.value = true
      renderError.value = ''
    } catch (cause) {
      if (ticket === renderSequence && !rendered.value && (cause as Error).name !== 'RenderingCancelledException') renderError.value = t('canvas.pdfPreviewError')
    } finally {
      if (frame) { frame.width = 0; frame.height = 0 }
      if (ticket === renderSequence) { task = undefined; renderPhase.value = 'idle' }
    }
  }

  // 加载新的原稿文件：清掉旧 PDF、旧的 Blob URL，并用票据号丢弃过期的异步加载结果。
  // 交互状态（drag/marquee/placing/addingClef）的同步重置由 ScoreCanvas 在调用前完成。
  async function loadSource(source: CanvasPdfSource | null | undefined, previousSource?: CanvasPdfSource | null) {
    // 切换文档也算一次渲染世代：旧文档的异步加载结果回来时必须丢弃。
    const ticket = ++sequence
    ++renderSequence
    renderPhase.value = source?.pdf ? 'loading' : 'idle'
    rendered.value = false; renderError.value = ''
    task?.cancel()
    const previousPdf = pdf
    pdf = undefined
    // 非 PDF 的扫描图会生成临时 Blob URL，换文档时要释放，否则内存越用越多。
    if (previousSource?.url) URL.revokeObjectURL(previousSource.url)
    try {
      await previousPdf?.loadingTask.destroy()
      if (ticket !== sequence || !source?.pdf) return
      // PDF.js 的 worker 和字体、解码资源都放在站点本地的 /vendor/pdfjs/版本/ 下，
      // 这样不依赖外网 CDN，离线也能用，版本跟着依赖走。
      const pdfjs = await import('pdfjs-dist')
      // 把整个 PDF 读进内存再解析；standardFontDataUrl 和 wasmUrl 提供内置字体与解码器。
      const assets = `/vendor/pdfjs/${pdfjs.version}/`
      pdfjs.GlobalWorkerOptions.workerSrc = `${assets}pdf.worker.mjs`
      const document = await pdfjs.getDocument({ data: new Uint8Array(await source.blob.arrayBuffer()), standardFontDataUrl: `${assets}standard_fonts/`, wasmUrl: `${assets}wasm/` }).promise
      // 加载期间用户又切了文档：销毁刚加载好的 PDF，直接返回。
      if (ticket !== sequence) { await document.loadingTask.destroy(); return }
      pdf = document
      // 先用 3 倍缩放量一遍页面尺寸，作为拿不到后端几何信息时的兜底纸张大小。
      const page = await pdf.getPage(1), viewport = page.getViewport({ scale: 3 })
      fallback.value = { width: viewport.width, height: viewport.height }
      // 等 DOM 更新出 canvas 之后再真正绘制。
      await nextTick(); await paint()
    } catch { if (ticket === sequence) { renderError.value = t('canvas.pdfReadError'); renderPhase.value = 'idle' } }
    finally { if (ticket === sequence && renderPhase.value === 'loading') renderPhase.value = 'idle' }
  }

  // 窗口变宽或用户缩放时重画；防抖 100 毫秒，避免拖动缩放条时疯狂重绘。
  watch(paperWidth, useDebounceFn(() => { void paint() }, 100))
  // 组件卸载：让所有未完成的异步任务失效，取消渲染并释放 PDF 和 Blob URL。
  onBeforeUnmount(() => { ++sequence; ++renderSequence; task?.cancel(); void pdf?.loadingTask.destroy(); if (store.source?.url) URL.revokeObjectURL(store.source.url) })

  return { stage, svgEl, canvas, group, renderPhase, renderError, rendered, pageLayout, physical, display, paperWidth, matrix, loadSource }
}
