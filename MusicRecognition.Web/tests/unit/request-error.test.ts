import assert from 'node:assert/strict'
import { test } from 'node:test'
import { describeRequestError } from '../../app/utils/workspace/requestError'

test('describeRequestError reads generated SDK and $fetch error shapes', () => {
  assert.equal(describeRequestError({ title: 'Forbidden', detail: '只能在本机修改' }), '只能在本机修改')
  assert.equal(describeRequestError({ data: { title: 'Bad Request', detail: '接口地址太长' } }), '接口地址太长')
  assert.equal(describeRequestError(new Error('offline')), 'offline')
})
