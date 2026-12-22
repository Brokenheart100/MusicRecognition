import assert from 'node:assert/strict'
import { test } from 'node:test'
import { DEFAULT_RECOGNITION_ENGINE, RECOGNITION_ENGINES, parseRecognitionEngine } from '../../shared/types/recognition'

test('recognition engines keep Audiveris as the default', () => {
  assert.equal(DEFAULT_RECOGNITION_ENGINE, 'Audiveris')
  assert.deepEqual([...RECOGNITION_ENGINES], ['Audiveris', 'Copisteria'])
})

test('stored recognition engines fall back for unknown values', () => {
  assert.equal(parseRecognitionEngine('Copisteria'), 'Copisteria')
  assert.equal(parseRecognitionEngine('Audiveris'), 'Audiveris')
  assert.equal(parseRecognitionEngine('Unknown'), 'Audiveris')
  assert.equal(parseRecognitionEngine(null), 'Audiveris')
})
