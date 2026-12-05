// Run on a freshly uploaded Minuet, opened at revision 1 in the original score view.
async page => {
  const assert = (ok, message) => { if (!ok) throw new Error(message) }
  const note = page.getByRole('button', { name: '校对 C5，小节 1，谱表 1', exact: true })
  await note.first().waitFor({ timeout: 60000 })
  assert(await page.locator('.version-tag').textContent() === 'v1', 'Use a dedicated revision 1')
  const id = await note.first().getAttribute('data-note-id')
  const label = page.locator(`.annotation-label[data-note-id="${id}"]`)
  const canvas = await page.locator('canvas.pdf-canvas').elementHandle()
  const navigation = await page.evaluate(() => performance.timeOrigin)
  const state = () => label.evaluate(node => ({
    position: node.getAttribute('transform'),
    paths: [...node.querySelectorAll('path')].map(path => path.getAttribute('d')),
    text: node.querySelector('text')?.textContent ?? null,
    dots: [...node.querySelectorAll('circle')].map(dot => Number(dot.getAttribute('cy'))),
  }))
  const choose = async (name, option) => {
    await page.getByRole('combobox', { name, exact: true }).click()
    await page.getByRole('option', { name: option, exact: true }).click()
  }

  const requests = { saves: 0, original: 0 }
  page.on('request', request => {
    const path = new URL(request.url()).pathname
    if (path.endsWith('/revisions') && request.method() === 'POST') requests.saves++
    if (/\/api\/scores\/[^/]+\/source$/.test(path)) requests.original++
  })

  const before = await state()
  await note.first().click()
  await choose('音名', 'D')
  const digit = await state()
  assert(digit.position === before.position && digit.paths[0] !== before.paths[0], 'The digit did not update in place')
  await page.getByRole('button', { name: '撤销', exact: true }).click()
  assert((await state()).paths[0] === before.paths[0], 'Undo did not restore the first digit')
  await page.getByRole('button', { name: '重做', exact: true }).click()
  assert((await state()).paths[0] === digit.paths[0], 'Redo did not restore the changed digit')

  await choose('变化音', '重降 ♭♭')
  await choose('八度', '2')
  const preview = await state()
  assert(preview.text === '♭♭2' && preview.dots.length === 2 &&
    preview.dots[0] < preview.dots[1] && preview.position === before.position, 'Missing font glyphs or octave dots in the local preview')
  assert(requests.saves === 0 && requests.original === 0, 'Editing sent a save or reloaded the source')

  const layoutPath = '**/api/scores/*/revisions/2/layout'
  let release
  const gate = new Promise(resolve => { release = resolve })
  const holdLayout = async route => { await gate; await route.continue() }
  await page.route(layoutPath, holdLayout)
  const nextLayout = page.waitForRequest(layoutPath, { timeout: 60000 })
  const savedLayout = page.waitForResponse(layoutPath, { timeout: 60000 })
  try {
    await page.getByRole('button', { name: '保存修改', exact: true }).click()
    await nextLayout
    assert(await label.isVisible() && JSON.stringify(await state()) === JSON.stringify(preview),
      'The submitted preview disappeared before the new layout arrived')
  } finally {
    release()
  }
  const layoutResponse = await savedLayout
  await page.unroute(layoutPath, holdLayout)
  const layout = await layoutResponse.json()
  const placed = layout.annotations.find(annotation => annotation.noteId === id)
  assert(placed?.text === '♭♭2' && placed.octaveDots === -2 && placed.status === 'placed', 'Saved label differs from the draft')
  await label.locator('path').first().waitFor()
  const canonical = await state()
  assert(canonical.paths.length === 3 && canonical.dots.length === 2 &&
    canonical.position === `translate(${placed.labelBounds[0]} ${placed.labelBounds[1]})`, 'The worker layout did not replace the preview')
  assert(requests.saves === 1 && requests.original === 0 &&
    navigation === await page.evaluate(() => performance.timeOrigin) &&
    await canvas.evaluate(element => element === document.querySelector('canvas.pdf-canvas')),
  'Saving loaded a new source or replaced the page')

  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: '导出 PDF', exact: true }).click()
  await (await download).saveAs('output/validation/pitch-preview/minuet-v2.pdf')
  const jobId = new URL(layoutResponse.url()).pathname.split('/')[3]
  return { jobId, version: 2, noteId: id, preview: preview.text, octaveDots: placed.octaveDots, requests }
}
