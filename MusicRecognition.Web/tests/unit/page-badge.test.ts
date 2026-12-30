import assert from 'node:assert/strict'
import { test } from 'node:test'
import { annotationCountText, liveUnannotatedCount, pageAnnotationCount, pageUnannotatedCount } from '../../app/utils/workspace/pageBadge'

test('inactive pages use the saved note count from the current revision', () => {
  assert.equal(pageAnnotationCount({ noteCount: 207 }), 207)
  assert.equal(pageAnnotationCount({ noteCount: 0 }), 0)
  assert.equal(pageAnnotationCount({ noteCount: null }), null)
  assert.equal(pageAnnotationCount({}), null)
  // 即使另一个页面有草稿预览，也不能套用到非当前页。
  assert.equal(pageAnnotationCount({ noteCount: 207 }, { current: false, count: 999 }), 207)
})

test('the active latest page matches the live header count when a preview exists', () => {
  // 当前页补录或删除后，草稿计数优先，和页头的“N 个音符”保持一致。
  assert.equal(pageAnnotationCount({ noteCount: 207 }, { current: true, count: 208 }), 208)
  assert.equal(pageAnnotationCount({ noteCount: 207 }, { current: true, count: 206 }), 206)
  // 排版尚未就绪、没有预览时退回服务器保存的计数，不能显示成 0。
  assert.equal(pageAnnotationCount({ noteCount: 207 }, { current: true, count: null }), 207)
  assert.equal(pageAnnotationCount({ noteCount: null }, { current: true, count: null }), null)
})

test('viewing a historical revision does not overwrite the latest saved count', () => {
  // 历史版本的预览可能是旧计数；角标仍展示该页当前修订的数量。
  assert.equal(pageAnnotationCount({ noteCount: 207 }, { current: false, count: 150 }), 207)
})

test('unknown counts use a placeholder without turning into zero', () => {
  assert.equal(annotationCountText(null), '—')
  assert.equal(annotationCountText(0), '0')
  assert.equal(annotationCountText(511), '511')
})

test('unannotated count uses the server figure except for the active latest page preview', () => {
  assert.equal(pageUnannotatedCount({ unannotatedCount: 30 }), 30)
  assert.equal(pageUnannotatedCount({ unannotatedCount: 0 }), 0)
  assert.equal(pageUnannotatedCount({ unannotatedCount: null }), null)
  assert.equal(pageUnannotatedCount({}), null)
  // 当前页补录/恢复位置后，草稿实时计数优先。
  assert.equal(pageUnannotatedCount({ unannotatedCount: 30 }, { current: true, count: 29 }), 29)
  // 没有实时预览或正在看历史版本时不能覆盖当前修订的计数。
  assert.equal(pageUnannotatedCount({ unannotatedCount: 30 }, { current: true, count: null }), 30)
  assert.equal(pageUnannotatedCount({ unannotatedCount: 30 }, { current: false, count: 0 }), 30)
})

test('live unannotated count matches the canvas rules across all staves', () => {
  const notes = ['placed', 'pending', 'hidden', 'draftPlaced', 'draftHidden', 'missing', 'added'].map(id => ({ id }))
  const annotations = [
    { noteId: 'placed', status: 'placed', labelBounds: [10, 10, 30, 20] },
    { noteId: 'pending', status: 'needs-manual-placement', labelBounds: null },
    { noteId: 'hidden', status: 'hidden', labelBounds: null },
    { noteId: 'draftPlaced', status: 'needs-manual-placement', labelBounds: null },
    { noteId: 'draftHidden', status: 'placed', labelBounds: [20, 20, 30, 20] },
  ]
  const draft = {
    addedNotes: [{ id: 'added' }],
    placements: {
      draftPlaced: { x: 100, y: 120 },
      // 草稿里只隐藏、没有改坐标；隐藏优先，不算未标识。
      draftHidden: { hidden: true },
      // 新补录的音符临时处于隐藏状态时同样不计入。
      added: { hidden: false },
    },
  }
  // 未定位的只有 pending；隐藏、缺失条目、已定位（含草稿补放）都不计入。
  assert.equal(liveUnannotatedCount(notes, annotations, draft), 1)
  // 草稿把待放置的标注放到空白处，未标识数量立即归零。
  assert.equal(liveUnannotatedCount(notes, annotations, { ...draft, placements: { ...draft.placements, pending: { x: 50, y: 60 } } }), 0)
  // 已保存的自动位置在草稿没有坐标时仍然生效。
  assert.equal(liveUnannotatedCount([{ id: 'placed' }], annotations, { addedNotes: [], placements: { placed: { x: null, y: null } } }), 0)
  // 即使音符带有谱表/声部信息，也按整页统计；调用方不传筛选后的列表。
  assert.equal(liveUnannotatedCount([{ id: 'pending' }], annotations, { addedNotes: [], placements: {} }), 1)
})
