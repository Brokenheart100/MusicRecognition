import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { pageLayoutReady, pageProgress, percentDisplay, percentLabel } from '../../app/utils/workspace/pageProgress'

const page = (state: string, exportState: string | null = null, recognitionProgress: number | null = null, layoutProgress: number | null = null) =>
  ({ state, exportState, recognitionProgress, layoutProgress })

test('recognition and layout are reported as two independent phases', () => {
  // 识别排队时，排版还没开始；两段都从 0% 开始。
  const queued = pageProgress(page('Queued'))
  assert.equal(queued.statusKey, 'queued')
  assert.deepEqual(queued.recognition, { state: 'queued', value: 0, ariaKey: 'queued' })
  assert.deepEqual(queued.layout, { state: 'waiting', value: 0, ariaKey: 'waiting' })

  // 识别运行中读取后端真实阶段进度；没有进度数据时保留不确定回退。
  const recognizing = pageProgress(page('Processing', null, 42))
  assert.equal(recognizing.statusKey, 'processing')
  assert.deepEqual(recognizing.recognition, { state: 'processing', value: 42, ariaKey: 'processing' })
  assert.equal(recognizing.layout.state, 'waiting')
  assert.equal(pageProgress(page('Processing')).recognition.value, null)

  // 识别结束后，排版依次经过排队、运行、完成。
  const layoutQueued = pageProgress(page('Ready', 'Queued', 99))
  assert.equal(layoutQueued.statusKey, 'layoutQueued')
  assert.deepEqual(layoutQueued.recognition, { state: 'done', value: 100, ariaKey: 'ready' })
  assert.deepEqual(layoutQueued.layout, { state: 'queued', value: 0, ariaKey: 'layoutQueued' })

  const layingOut = pageProgress(page('Ready', 'Processing', null, 64))
  assert.equal(layingOut.statusKey, 'layout')
  assert.deepEqual(layingOut.layout, { state: 'processing', value: 64, ariaKey: 'layout' })
  assert.equal(pageProgress(page('Ready', 'Processing')).layout.value, null)

  const ready = pageProgress(page('Ready', 'Ready'))
  assert.equal(ready.statusKey, 'ready')
  assert.deepEqual(ready.recognition, { state: 'done', value: 100, ariaKey: 'ready' })
  assert.deepEqual(ready.layout, { state: 'done', value: 100, ariaKey: 'ready' })
})

test('running percentages are clamped below 100 and tolerate bad values', () => {
  const over = pageProgress(page('Processing', 'Processing', 150, 100))
  assert.equal(over.recognition.value, 99)
  assert.equal(over.layout.value, 99)
  const negative = pageProgress(page('Processing', null, -8))
  assert.equal(negative.recognition.value, 0)
  const rounded = pageProgress(page('Processing', null, 37.6))
  assert.equal(rounded.recognition.value, 38)
  // 非法数字不能被当成确定进度；页面退回不确定动画。
  const invalid = pageProgress(page('Processing', null, Number.NaN))
  assert.equal(invalid.recognition.value, null)
})

test('percentage labels never present failed or cancelled phases as complete', () => {
  const running = pageProgress(page('Processing', null, 42))
  assert.deepEqual(percentDisplay(running.recognition), { kind: 'percent', text: '42%' })
  const done = pageProgress(page('Ready', 'Ready'))
  assert.deepEqual(percentDisplay(done.recognition), { kind: 'percent', text: '100%' })
  const failed = pageProgress(page('Failed'))
  assert.deepEqual(percentDisplay(failed.recognition), { kind: 'failed' })
  const cancelled = pageProgress(page('Cancelled'))
  assert.deepEqual(percentDisplay(cancelled.recognition), { kind: 'cancelled' })
  const unknown = pageProgress(page('Processing'))
  assert.deepEqual(percentDisplay(unknown.recognition), { kind: 'pending' })
})

test('percentLabel is the single mapping from phase state to display or translated short copy', () => {
  const messages = { 'pageProgress.failed': '失败', 'pageProgress.cancelled': '已取消', 'pageProgress.pending': '…' } as const
  const translate = (key: keyof typeof messages) => messages[key]
  assert.equal(percentLabel(pageProgress(page('Processing', null, 42)).recognition, translate), '42%')
  assert.equal(percentLabel(pageProgress(page('Ready', 'Ready')).layout, translate), '100%')
  assert.equal(percentLabel(pageProgress(page('Failed')).recognition, translate), '失败')
  assert.equal(percentLabel(pageProgress(page('Ready', 'Failed')).layout, translate), '失败')
  assert.equal(percentLabel(pageProgress(page('Cancelled')).recognition, translate), '已取消')
  assert.equal(percentLabel(pageProgress(page('Processing')).recognition, translate), '…')
})

test('pageLayoutReady is the shared completion rule for cards and recent-score status', () => {
  assert.equal(pageLayoutReady({ state: 'Ready', exportState: 'Ready' }), true)
  assert.equal(pageLayoutReady({ state: 'Ready', exportState: 'Processing' }), false)
  assert.equal(pageLayoutReady({ state: 'Ready', exportState: null }), false)
  assert.equal(pageLayoutReady({ state: 'Processing', exportState: 'Ready' }), false)
})

test('failed and cancelled phases are terminal and never look complete', () => {
  const recognitionFailed = pageProgress(page('Failed'))
  assert.equal(recognitionFailed.statusKey, 'failed')
  assert.deepEqual(recognitionFailed.recognition, { state: 'failed', value: 100, ariaKey: 'failed' })
  assert.equal(recognitionFailed.layout.state, 'waiting')

  const layoutFailed = pageProgress(page('Ready', 'Failed'))
  assert.equal(layoutFailed.statusKey, 'layoutFailed')
  assert.equal(layoutFailed.layout.state, 'failed')
  assert.equal(layoutFailed.layout.ariaKey, 'layoutFailed')

  const cancelled = pageProgress(page('Cancelled'))
  assert.equal(cancelled.statusKey, 'cancelled')
  assert.equal(cancelled.recognition.state, 'cancelled')
  assert.equal(cancelled.recognition.value, 0)

  const cancelling = pageProgress(page('Cancelling', null, 35))
  assert.equal(cancelling.statusKey, 'cancelling')
  assert.equal(cancelling.recognition.state, 'processing')
  assert.equal(cancelling.recognition.value, 35)
  assert.equal(pageProgress(page('Cancelling')).recognition.value, null)

  // 重识别失败时旧修订可能仍可排版：两段如实反映各自状态。
  const retryFailedWithOldLayout = pageProgress(page('Failed', 'Ready'))
  assert.equal(retryFailedWithOldLayout.statusKey, 'failed')
  assert.equal(retryFailedWithOldLayout.layout.state, 'done')
})

test('missing or unknown states fall back to waiting instead of claiming progress', () => {
  const unknown = pageProgress({ state: 'Partial', exportState: null })
  assert.equal(unknown.statusKey, 'waiting')
  assert.equal(unknown.recognition.state, 'waiting')
  assert.equal(unknown.layout.state, 'waiting')

  const readyWithoutLayout = pageProgress(page('Ready'))
  assert.equal(readyWithoutLayout.statusKey, 'waiting')
  assert.equal(readyWithoutLayout.recognition.state, 'done')
  assert.equal(readyWithoutLayout.layout.state, 'waiting')
})

test('every phase status and bar label has copy in both locales', () => {
  const statuses = new Set<string>()
  for (const state of ['Queued', 'Processing', 'Cancelling', 'Cancelled', 'Ready', 'Failed', 'Partial']) {
    for (const exportState of [null, 'Queued', 'Processing', 'Ready', 'Failed']) {
      const progress = pageProgress({ state, exportState })
      for (const key of [progress.statusKey, progress.recognition.ariaKey, progress.layout.ariaKey]) statuses.add(key)
    }
  }
  for (const file of ['zh-CN.json', 'en.json']) {
    const locale = JSON.parse(readFileSync(new URL(`../../i18n/locales/${file}`, import.meta.url), 'utf8'))
    for (const key of statuses) assert.ok(locale.pageStatus[key], `${file} is missing pageStatus.${key}`)
    for (const key of ['recognition', 'layout', 'failed', 'cancelled', 'pending'])
      assert.ok(locale.pageProgress[key], `${file} is missing pageProgress.${key}`)
    assert.ok(locale.score.pageAriaProgress.includes('{recognition}') && locale.score.pageAriaProgress.includes('{layout}'), `${file} pageAriaProgress must describe both phases`)
    assert.ok(locale.score.pageNavDone.includes('{recognized}') && locale.score.pageNavDone.includes('{laidOut}'), `${file} pageNavDone must describe both phases`)
    for (const key of ['pageUnannotated', 'pageUnannotatedPending', 'pageUnannotatedTitle', 'pageUnannotatedZeroTitle', 'pageUnannotatedPendingTitle'])
      assert.ok(locale.score[key], `${file} is missing score.${key}`)
    assert.ok(locale.score.pageUnannotated.includes('{count}'), `${file} pageUnannotated must include the count`)
    assert.ok(locale.score.pageAria.includes('{unannotated}') && locale.score.pageAriaUnannotatedPending.includes('{count}'), `${file} aria copy must describe unannotated counts`)
  }
})
