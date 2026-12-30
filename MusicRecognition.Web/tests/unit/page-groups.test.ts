import assert from 'node:assert/strict'
import { test } from 'node:test'
import { groupPageNumbers } from '../../app/utils/workspace/pageGroups'

test('group export keeps pages in order and chunks by size', () => {
  assert.deepEqual(groupPageNumbers([4, 1, 2, 3, 5, 6, 7, 8, 9, 10], 4), [[1, 2, 3, 4], [5, 6, 7, 8], [9, 10]])
})

test('group export removes duplicate page numbers', () => {
  assert.deepEqual(groupPageNumbers([3, 1, 3, 2], 2), [[1, 2], [3]])
})

test('group export rejects an invalid group size', () => {
  assert.deepEqual(groupPageNumbers([1, 2], 0), [])
  assert.deepEqual(groupPageNumbers([1, 2], 1.5), [])
})
