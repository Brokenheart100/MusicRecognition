import assert from 'node:assert/strict'
import { test } from 'node:test'
import { recentScoreState } from '../../app/utils/workspace/recentStatus'
import { RecentScoreSchema } from '../../shared/types/score'

const page = (state: string, exportState: string | null) => ({ state, exportState })

test('multi-page recognition ready still waits for every page revision to be laid out', () => {
  const job = {
    state: 'Ready', pageCount: 3, currentRevision: 0,
    pages: [page('Ready', 'Ready'), page('Ready', 'Queued'), page('Ready', 'Processing')],
  }
  assert.equal(recentScoreState(job, null), 'Layout')
  assert.equal(recentScoreState({ ...job, pages: [page('Ready', 'Ready'), page('Ready', 'Ready'), page('Ready', 'Ready')] }, null), 'Ready')
})

test('multi-page layout failure is not reported as ready', () => {
  const job = { state: 'Ready', pageCount: 2, pages: [page('Ready', 'Ready'), page('Ready', 'Failed')] }
  assert.equal(recentScoreState(job, null), 'LayoutFailed')
  // 缺少逐页清单或导出状态时也不能默认整份已经就绪。
  assert.equal(recentScoreState({ state: 'Ready', pageCount: 2, pages: [] }, null), 'Layout')
  assert.equal(recentScoreState({ state: 'Ready', pageCount: 2, pages: [page('Ready', null), page('Ready', 'Ready')] }, null), 'Layout')
})

test('recognition, cancellation and partial states keep their existing meaning', () => {
  for (const state of ['Queued', 'Processing', 'Cancelling', 'Cancelled', 'Failed', 'Partial']) {
    assert.equal(recentScoreState({ state, pageCount: 3, pages: [page('Ready', 'Ready')] }, null), state)
  }
  assert.equal(recentScoreState(null, null), undefined)
})

test('single-page readiness comes from the latest revision, not from recognition alone', () => {
  const job = { state: 'Ready', pageCount: 1, currentRevision: 2 }
  assert.equal(recentScoreState(job, null), 'Layout')
  assert.equal(recentScoreState(job, { version: 2, state: 'Queued' }), 'Layout')
  assert.equal(recentScoreState(job, { version: 2, state: 'Processing' }), 'Layout')
  assert.equal(recentScoreState(job, { version: 2, state: 'Failed' }), 'LayoutFailed')
  assert.equal(recentScoreState(job, { version: 2, state: 'Ready' }), 'Ready')
})

test('viewing a historical revision does not rewrite the latest readiness', () => {
  const job = { state: 'Ready', pageCount: 1, currentRevision: 2 }
  // 正在看的历史修订已就绪/已失败，都不能代表最新修订；保留上次同步的状态。
  assert.equal(recentScoreState(job, { version: 1, state: 'Ready' }, 1), undefined)
  assert.equal(recentScoreState(job, { version: 1, state: 'Failed' }, 1), undefined)
  assert.equal(recentScoreState(job, { version: 1, state: 'Ready' }, 2), 'Layout')
})

test('new layout states survive browser storage validation', () => {
  const record = { id: '00000000-0000-4000-8000-000000000001', token: 'a'.repeat(32), name: 'Again.pdf', date: '2026-12-24T00:00:00.000Z' }
  for (const state of ['Layout', 'LayoutFailed']) {
    const parsed = RecentScoreSchema.safeParse({ ...record, state })
    assert.equal(parsed.success, true)
    if (parsed.success) assert.equal(parsed.data.state, state)
  }
})
