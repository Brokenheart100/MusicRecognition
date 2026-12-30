import assert from 'node:assert/strict'
import { test } from 'node:test'
import { IMAGE_EXPORT_DPI, IMAGE_EXPORT_MAX_PIXELS, imageExportScale } from '../../app/utils/media/imageExport'

// A4 在 300 DPI 下约 2480 × 3508 像素，仍低于默认像素上限。
test('image export keeps 300 DPI for an A4 page', () => {
  assert.equal(IMAGE_EXPORT_DPI, 300)
  assert.ok(Math.abs(imageExportScale(595.28, 841.89) - 300 / 72) < 1e-9)
})

// 超过像素上限时按面积上限缩小，避免生成浏览器无法处理的巨大画布。
test('image export shrinks an oversized page to the pixel budget', () => {
  const scale = imageExportScale(2384, 3370)
  assert.ok(2384 * 3370 * scale * scale <= IMAGE_EXPORT_MAX_PIXELS)
  assert.ok(scale < 300 / 72)
})

test('image export rejects a page without area', () => {
  assert.throws(() => imageExportScale(0, 100))
  assert.throws(() => imageExportScale(100, -1))
})
