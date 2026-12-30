import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { previewAnnotation, previewNumberedLabel } from '../../app/utils/score/annotationPreview'
import type { Annotation, Numbering, Pitch } from '../../shared/types/score'

type GoldenCase = {
  name: string
  pitch: Pitch
  measure: number
  numbering: Numbering
  expected: { degree: number; alteration: number; octaveDots: number }
}

test('draft numbering preserves fixed-C spelling above and below middle C', () => {
  const fixed: Numbering = { mode: 'FixedC', keys: [] }
  assert.deepEqual(previewNumberedLabel({ step: 'B', alter: 0, octave: 3 }, 1, fixed),
    { degree: 7, alteration: 0, octaveDots: -1 })
  assert.deepEqual(previewNumberedLabel({ step: 'D', alter: 1, octave: 5 }, 1, fixed),
    { degree: 2, alteration: 1, octaveDots: 1 })
  assert.deepEqual(previewNumberedLabel({ step: 'E', alter: -1, octave: 5 }, 1, fixed),
    { degree: 3, alteration: -1, octaveDots: 1 })
})

// 同一份黄金用例也由 tests/MusicRecognition.Domain.Tests/NumberingGoldenFixtureTests.cs 读取；
// 任何一端改了换算规则，另一端会立刻失败，防止草稿预览与后端保存的简谱悄悄分叉。
test('draft numbering preview matches the shared domain golden cases', () => {
  const fixture = JSON.parse(readFileSync(new URL('../../../tests/fixtures/numbering-golden.json', import.meta.url), 'utf8')) as { cases: GoldenCase[] }
  assert.ok(fixture.cases.length >= 12)
  for (const item of fixture.cases) {
    assert.deepEqual(previewNumberedLabel(item.pitch, item.measure, item.numbering), item.expected, item.name)
  }
})

test('draft numbering uses the latest key at the note and the relative major in minor keys', () => {
  const movable: Numbering = {
    mode: 'MovableDo',
    keys: [
      { startMeasure: 5, tonic: { step: 'A', alter: 0, octave: 4 }, scale: 'NaturalMinor' },
      { startMeasure: 1, tonic: { step: 'G', alter: 0, octave: 4 }, scale: 'Major' },
    ],
  }
  const pitch = { step: 'F', alter: 1, octave: 4 } as const
  assert.deepEqual(previewNumberedLabel(pitch, 4, movable), { degree: 7, alteration: 0, octaveDots: -1 })
  assert.deepEqual(previewNumberedLabel(pitch, 5, movable), { degree: 4, alteration: 1, octaveDots: 0 })
  assert.equal(previewNumberedLabel(pitch, 2, { mode: 'MovableDo', keys: [] }), null)
})

test('draft glyph changes keep the anchor and put octave dots on the new digit', () => {
  const saved: Annotation = {
    noteId: 'n1', interId: 1, status: 'placed', text: '1', degree: '1', alteration: 0, octaveDots: 1,
    fontSize: 14, width: 11.4, height: 17.15, baselineOffset: [1.5, 15.65], dots: [[5.7, 2.65, 1.15]],
    bounds: [20, 30, 10, 10], labelBounds: [20, 42, 32, 60],
  }
  const preview = previewAnnotation(saved, { degree: 4, alteration: -2, octaveDots: -2 })
  assert.equal(preview.text, '♭♭4')
  assert.deepEqual(preview.labelBounds, saved.labelBounds)
  assert.equal(preview.dots.length, 2)
  const [first, second] = preview.dots
  assert.ok(first && second && first[1] > preview.baselineOffset[1] && second[1] > first[1])
  assert.ok(first[0] > preview.width / 2 && first[0] === second[0])
  assert.equal(saved.text, '1')
  assert.equal(saved.dots.length, 1)
})
