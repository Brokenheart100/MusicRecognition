import assert from 'node:assert/strict'
import { test } from 'node:test'
import { filterAuxiliaryCandidates, parseAuxiliaryCandidate, pitchText } from '../../app/utils/score/auxiliaryCandidates'

const warning = 'auxiliary-note:id=aux-2;x=806.7;y=2665.9;w=22.2;h=19.2;staff=8;staffInPart=1;system=4;measure=13;part=1;voice=5;step=C;alter=1;octave=4'

test('parses structured auxiliary candidate warning into placement context and pitch', () => {
  assert.deepEqual(parseAuxiliaryCandidate(warning), {
    id: 'aux-2', x: 806.7, y: 2665.9, measure: 13, staff: 8, staffInPart: 1, system: 4, part: 1, voice: 5,
    pitch: { step: 'C', alter: 1, octave: 4 },
  })
})

test('rejects malformed or unrelated warnings instead of offering bad placements', () => {
  assert.equal(parseAuxiliaryCandidate('unresolved-rhythm:42'), null)
  assert.equal(parseAuxiliaryCandidate(warning.replace('measure=13', 'measure=0')), null)
  assert.equal(parseAuxiliaryCandidate(warning.replace('step=C', 'step=X')), null)
  assert.equal(parseAuxiliaryCandidate(warning.replace('x=806.7', 'x=NaN')), null)
})

test('double sharp and double flat pitches render with repeated accidentals', () => {
  assert.equal(pitchText({ step: 'F', alter: 2, octave: 3 }), 'F♯♯3')
  assert.equal(pitchText({ step: 'B', alter: -2, octave: 4 }), 'B♭♭4')
  assert.equal(pitchText({ step: 'A', alter: 0, octave: 3 }), 'A3')
})

test('candidates disappear after manual note covers position or user ignores them', () => {
  const manual = [{ x: 806.7, y: 2665.9 }]
  assert.equal(filterAuxiliaryCandidates([warning], [], 9, []).length, 1)
  assert.equal(filterAuxiliaryCandidates([warning], manual, 9, []).length, 0)
  assert.equal(filterAuxiliaryCandidates([warning], [], 9, ['aux-2']).length, 0)
  // 容差内视为同一位置；稍远但仍有音高不同时，手工音符不应吞掉下一条候选。
  assert.equal(filterAuxiliaryCandidates([warning], [{ x: 820, y: 2665.9 }], 9, []).length, 1)
})

test('parses optional confidence values only when they are valid probabilities', () => {
  const parsed = parseAuxiliaryCandidate(warning + ';confidence=0.83;staffPositionConfidence=0.92;auto=0')
  assert.equal(parsed?.confidence, 0.83)
  assert.equal(parsed?.staffPositionConfidence, 0.92)
  const legacy = parseAuxiliaryCandidate(warning)
  assert.equal('confidence' in legacy!, false)
  assert.equal('staffPositionConfidence' in legacy!, false)
  const invalid = parseAuxiliaryCandidate(warning + ';confidence=1.2;staffPositionConfidence=NaN;auto=0')
  assert.equal('confidence' in invalid!, false)
  assert.equal('staffPositionConfidence' in invalid!, false)
})