import type { PDFDocumentProxy } from 'pdfjs-dist'

// 图片导出：沿用已经排版好的标注 PDF，以 300 DPI 光栅化当前页，避免在浏览器里重算标注位置。
export const IMAGE_EXPORT_DPI = 300
export const IMAGE_EXPORT_MAX_PIXELS = 32_000_000

// PDF 坐标单位是点，72 点为一英寸；页面特别大时按像素上限等比缩小，防止移动端画布超限。
export function imageExportScale(width: number, height: number, dpi = IMAGE_EXPORT_DPI, maxPixels = IMAGE_EXPORT_MAX_PIXELS) {
  if (!(width > 0) || !(height > 0)) throw new Error('image-page-has-no-area')
  const preferred = dpi / 72
  const area = width * height
  return area * preferred * preferred <= maxPixels ? preferred : Math.sqrt(maxPixels / area)
}

// 把单页标注 PDF 画到离屏画布并编码成 PNG；调用方负责把 Blob 交给浏览器下载。
export async function renderAnnotatedPageToPng(blob: Blob): Promise<Blob> {
  const pdfjs = await import('pdfjs-dist')
  const assets = `/vendor/pdfjs/${pdfjs.version}/`
  pdfjs.GlobalWorkerOptions.workerSrc = `${assets}pdf.worker.mjs`
  const pdf: PDFDocumentProxy = await pdfjs.getDocument({
    data: new Uint8Array(await blob.arrayBuffer()),
    standardFontDataUrl: `${assets}standard_fonts/`,
    wasmUrl: `${assets}wasm/`,
  }).promise
  let canvas: HTMLCanvasElement | undefined
  try {
    const page = await pdf.getPage(1)
    const base = page.getViewport({ scale: 1 })
    const viewport = page.getViewport({ scale: imageExportScale(base.width, base.height) })
    const target = document.createElement('canvas')
    canvas = target
    target.width = Math.ceil(viewport.width)
    target.height = Math.ceil(viewport.height)
    await page.render({ canvas: target, viewport, background: '#ffffff' }).promise
    return await new Promise<Blob>((resolve, reject) => {
      target.toBlob(value => value ? resolve(value) : reject(new Error('image-export-failed')), 'image/png')
    })
  } finally {
    // 300 DPI 的整页画布占用较大，导出后立即释放画布和 PDF 资源。
    if (canvas) { canvas.width = 0; canvas.height = 0 }
    await pdf.loadingTask.destroy()
  }
}
