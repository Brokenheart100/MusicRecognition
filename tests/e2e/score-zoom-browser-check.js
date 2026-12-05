// Start on a recognized PDF with visible annotations in the original score view.
async page => {
  const assert = (ok, message) => { if (!ok) throw new Error(message) }
  const paper = page.getByTestId('score-paper')
  await paper.locator('.annotation-overlay .note-target').first().waitFor({ timeout: 60000 })
  const zoom = page.getByRole('combobox', { name: '缩放比例', exact: true })
  const setZoom = async percent => {
    await zoom.click()
    await page.getByRole('option', { name: `${percent}%`, exact: true }).click()
  }
  const waitForBitmap = async () => {
    await page.waitForFunction(() => {
      const canvas = document.querySelector('.pdf-canvas')
      const paper = document.querySelector('[data-testid="score-paper"]')
      if (paper?.dataset.rendered !== 'true' || !canvas?.dataset.pdfTransform) return false
      return Math.abs(canvas.width - canvas.getBoundingClientRect().width * Math.min(devicePixelRatio, 2)) <= 1
    })
    return paper.evaluate(element => {
      const canvas = element.querySelector('.pdf-canvas')
      const overlay = element.querySelector('.annotation-overlay > g').getScreenCTM()
      const viewport = JSON.parse(canvas.dataset.pdfTransform)
      const probe = document.createElement('canvas')
      probe.width = 96
      probe.height = 128
      const context = probe.getContext('2d')
      context.drawImage(canvas, 0, 0, 96, 128)
      const pixels = context.getImageData(0, 0, 96, 128).data
      const ink = pixels.some((value, index) => index % 4 === 0 && value < 180 && pixels[index + 3] > 200)
      return {
        width: canvas.width,
        cssWidth: canvas.getBoundingClientRect().width,
        pdfScale: Math.hypot(viewport[0], viewport[1]),
        annotationScale: Math.hypot(overlay.a, overlay.b),
        ink,
      }
    })
  }
  await setZoom(100)
  const initial = await waitForBitmap()
  const monitor = await paper.evaluateHandle(element => {
    const canvas = element.querySelector('.pdf-canvas')
    const overlay = element.querySelector('.annotation-overlay')
    const interruptions = new Set()
    const inspect = () => {
      if (!element.isConnected || element.querySelector('.pdf-canvas') !== canvas) interruptions.add('Canvas replaced')
      if (element.dataset.rendered !== 'true' || canvas.style.display === 'none') interruptions.add('PDF hidden')
      if (element.querySelector('.annotation-overlay') !== overlay || overlay.style.display === 'none') interruptions.add('Annotations hidden')
      if (element.querySelector('.paper-loading')) interruptions.add('Loading mask shown')
    }
    let frame, frames = 0
    const watchFrame = () => { frames++; inspect(); frame = requestAnimationFrame(watchFrame) }
    frame = requestAnimationFrame(watchFrame)
    const observer = new MutationObserver(inspect)
    observer.observe(element, { subtree: true, childList: true, attributes: true, attributeFilter: ['style', 'data-rendered'] })
    return { stop() { observer.disconnect(); cancelAnimationFrame(frame); return { frames, interruptions: [...interruptions] } } }
  })
  const samples = []
  let observed
  try {
    for (const percent of [125, 100, 200, 50]) {
      await setZoom(percent)
      const sample = await waitForBitmap()
      assert(Math.abs(sample.cssWidth - initial.cssWidth * percent / 100) < 1, 'Unexpected display width after zoom')
      samples.push(sample)
    }
    const increase = page.getByRole('button', { name: '放大', exact: true })
    const decrease = page.getByRole('button', { name: '缩小', exact: true })
    for (const control of [increase, increase, decrease, increase, increase]) await control.click()
    const last = await waitForBitmap()
    assert(Math.abs(last.cssWidth - initial.cssWidth * 1.25) < 1, 'The final zoom did not win')
    samples.push(last)
  } finally {
    observed = await monitor.evaluate(value => value.stop())
    await monitor.dispose()
  }
  assert(initial.ink && samples.every(sample => sample.ink), 'A committed canvas was blank')
  assert(samples.every(sample => Math.abs(sample.pdfScale / initial.pdfScale - sample.annotationScale / initial.annotationScale) < .002),
    'PDF and annotations scaled differently')
  assert(observed.frames > 0 && observed.interruptions.length === 0, JSON.stringify(observed))
  return { ...observed, widths: samples.map(sample => sample.width), dpr: await page.evaluate(() => devicePixelRatio) }
}
