// Start on page 1 of a dedicated two-page Minuet upload at revision 1.
async page => {
  const assert = (ok, message) => { if (!ok) throw new Error(message) }
  const heads = page.locator('.note-target')
  const head = id => page.locator(`.note-target[data-note-id="${id}"]`)
  const label = id => page.locator(`.annotation-label[data-note-id="${id}"]`)
  const pages = page.locator('.page-navigation-item')
  const save = page.getByRole('button', { name: '保存修改', exact: true })
  await heads.first().waitFor({ timeout: 60000 })
  assert(await pages.count() === 2 && (await page.locator('.version-tag').textContent()) === 'v1',
    'Use a dedicated two-page score at revision 1')
  const initialCount = await heads.count()
  const openedAt = await page.evaluate(() => performance.timeOrigin)
  const posts = []
  page.on('request', request => {
    if (request.method() === 'POST' && new URL(request.url()).pathname.endsWith('/revisions')) posts.push(request.postDataJSON())
  })
  const clickScore = async (x, y) => {
    const svg = page.locator('.annotation-overlay')
    const position = await svg.evaluate((element, [x, y]) => {
      const rect = element.getBoundingClientRect()
      const screen = new DOMPoint(x, y).matrixTransform(element.querySelector(':scope > g').getScreenCTM())
      return { x: screen.x - rect.x, y: screen.y - rect.y }
    }, [x, y])
    await svg.click({ position })
  }
  const choose = async (container, name, option) => {
    await container.getByRole('combobox', { name, exact: true }).click()
    await page.getByRole('option', { name: option, exact: true }).click()
  }
  const add = async (x, step, octave) => {
    await page.getByRole('button', { name: '添加音符', exact: true }).click()
    await clickScore(x, 290)
    const dialog = page.getByRole('dialog', { name: '添加漏掉的音符？' })
    await choose(dialog, '音名', step)
    await choose(dialog, '八度', octave)
    await choose(dialog, '变化音', '本位 ♮')
    await dialog.getByRole('button', { name: '添加', exact: true }).click()
    const id = await page.locator('.note-target:has(.head-hit.is-selected)').getAttribute('data-note-id')
    assert(id && await label(id).isVisible(), 'The local annotation did not appear immediately')
    return id
  }

  const first = await add(700, 'C', '5')
  const second = await add(1150, 'G', '4')
  assert(first !== second && await heads.count() === initialCount + 2, 'Both local additions must appear')
  await page.getByRole('button', { name: '撤销', exact: true }).click()
  assert(await head(second).count() === 0, 'Undo did not remove the second addition')
  await page.getByRole('button', { name: '重做', exact: true }).click()
  assert(await label(second).isVisible(), 'Redo did not restore the second addition')
  await head(second).click()
  await page.getByRole('button', { name: '删除音符', exact: true }).click()
  await page.getByRole('dialog', { name: '删除这个手工音符？' }).getByRole('button', { name: '删除', exact: true }).click()
  assert(await label(second).count() === 0 && posts.length === 0, 'Deleting a draft note submitted a revision or left a label')
  await page.getByRole('button', { name: '撤销', exact: true }).click()
  assert(await label(second).isVisible(), 'Undo did not restore the deleted note')

  await head(first).click()
  await choose(page, '音名', 'E')
  await page.getByRole('button', { name: '放置到空白处', exact: true }).click()
  await clickScore(1550, 135)
  const firstPosition = await label(first).getAttribute('transform')
  assert(await save.isEnabled() && posts.length === 0, 'Local edits must wait for Save')
  await pages.nth(1).click()
  await page.getByRole('dialog', { name: '切换页面？' }).getByRole('button', { name: '继续', exact: true }).click()
  await pages.nth(1).waitFor()
  await page.waitForFunction(() => document.querySelectorAll('.page-navigation-item')[1]?.getAttribute('aria-current') === 'page')
  await heads.first().waitFor({ timeout: 60000 })
  assert(await head(first).count() === 0, 'The draft leaked into the other page')
  await pages.nth(0).click()
  await label(first).waitFor()
  assert(await label(second).isVisible() && (await label(first).getAttribute('transform')) === firstPosition,
    'Page switching lost the pending additions or placement')

  const path = '**/api/scores/*/revisions/2/layout'
  let allowLayout
  const gate = new Promise(resolve => { allowLayout = resolve })
  const holdLayout = async route => { await gate; await route.continue() }
  await page.route(path, holdLayout)
  const request = page.waitForRequest(path, { timeout: 60000 })
  const response = page.waitForResponse(path, { timeout: 60000 })
  try {
    await save.click()
    await request
    assert(await label(first).isVisible() && await label(second).isVisible() &&
      await heads.count() === initialCount + 2, 'The pending notes disappeared while the worker was rendering')
  } finally {
    allowLayout()
  }
  const result = await response
  await page.unroute(path, holdLayout)
  const layout = await result.json()
  const savedFirst = layout.annotations.find(item => item.noteId === first)
  const savedSecond = layout.annotations.find(item => item.noteId === second)
  assert(layout.annotations.length === initialCount + 2 &&
    savedFirst?.text === '3' && savedFirst.octaveDots === 1 && savedFirst.status === 'placed' &&
    savedSecond?.text === '5' && savedSecond.status === 'placed', 'The worker did not export both new annotations')
  assert(posts.length === 1 && posts[0].addedNotes.length === 2 &&
    posts[0].addedNotes.find(note => note.id === first).placement &&
    posts[0].corrections.every(edit => edit.noteId !== first && edit.noteId !== second),
  'The single save did not fold the corrected pitch and placement into the new note')
  assert(openedAt === await page.evaluate(() => performance.timeOrigin), 'Editing reloaded the browser page')

  await page.getByRole('button', { name: '导出整份 PDF', exact: true }).click()
  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: '下载整份 PDF', exact: true }).click({ timeout: 60000 })
  await (await download).saveAs('output/validation/add-note-preview/minuet-annotated.pdf')
  return { pageId: new URL(result.url()).pathname.split('/')[3], version: 2, notes: layout.annotations.length, requests: posts.length }
}
