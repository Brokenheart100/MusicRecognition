import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { zAnnotationStyle, zJobView, zPitch, zAnnotationsView, zRevisionRequest, zGetScoreResponse, zRecognitionEngineKind } from '../../shared/api/generated/zod.gen'
import { getScore } from '../../shared/api/generated/sdk.gen'
import { createClient } from '../../shared/api/generated/client'
const spec = JSON.parse(await readFile(new URL('../../openapi/score-api.json', import.meta.url), 'utf8'))
const scoreOperations = Object.entries(spec.paths)
  .filter(([path]) => path === '/api/scores' || path.startsWith('/api/scores/'))
  .flatMap(([, path]) => Object.values(path as Record<string, { operationId: string; responses: Record<string, { headers?: Record<string, unknown> }>; parameters: { in: string; name: string }[] }>))
assert.equal(scoreOperations.length, 14)
const settingsOperations = Object.values(spec.paths['/api/settings/recognition'] as Record<string, { operationId: string; parameters?: { in: string; name: string }[] }>)
assert.equal(settingsOperations.length, 2)
assert.ok(settingsOperations.every(op => !op.parameters?.some(p => p.in === 'header' && p.name === 'X-Score-Token')))
assert.equal(new Set(scoreOperations.map(op => op.operationId)).size, 14)
for (const op of scoreOperations) {
  assert.ok(op.parameters.some(p => p.in === 'header' && p.name === 'X-Score-Token'))
  assert.ok(op.responses['400'] && op.responses['401'] && op.responses['404'] && op.responses['409'] && op.responses['500'])
  const expectedStatus = op.operationId.startsWith('Create') || op.operationId.startsWith('Import') ? '202' : '200'
  assert.ok(op.responses[expectedStatus])
  if (expectedStatus === '202') assert.ok(op.responses['202'].headers?.Location)
}
assert.ok(spec.paths['/api/scores/{id}/revisions/{version}'])
assert.ok(spec.paths['/api/scores/{id}/revisions/{version}/layout'])
assert.ok(spec.paths['/api/scores/{id}/revisions/{version}/annotated-pdf'])
assert.ok(spec.paths['/api/scores/{id}/revisions/{version}/annotations'])
assert.ok(spec.paths['/api/scores/{id}/revisions/{version}/metrics'])
assert.ok(spec.paths['/api/scores/{id}/cancellations'])
assert.ok(spec.paths['/api/scores/{id}/retries'])
assert.ok(spec.paths['/api/scores/{id}/source'])
assert.ok(spec.paths['/api/scores/{id}/musicxml'])
for (const removed of ['/api/scores/{id}/revisions', '/api/scores/{id}/layout', '/api/scores/{id}/cancel', '/api/scores/{id}/retry', '/api/scores/{id}/artifacts/{name}']) {
  if (removed === '/api/scores/{id}/revisions') assert.equal(spec.paths[removed].get, undefined)
  else assert.equal(spec.paths[removed], undefined)
}
assert.equal(zPitch.safeParse({ step: 'C', alter: 3, octave: 4 }).success, false)
assert.equal(zPitch.safeParse({ step: 'C', alter: 0, octave: '4' }).success, false)
assert.equal(zJobView.safeParse({ state: 'invented' }).success, false)
assert.equal(zRecognitionEngineKind.parse(undefined), 'Audiveris')
assert.equal(zRecognitionEngineKind.parse('Audiveris'), 'Audiveris')
assert.equal(zRecognitionEngineKind.safeParse('invented').success, false)
assert.equal(zAnnotationsView.safeParse({ annotations: [] }).success, false)
assert.equal(zRevisionRequest.safeParse({ expectedRevision: 0 }).success, false)
assert.equal(zAnnotationStyle.safeParse({ fontSizePoints: 17, color: '#000000' }).success, false)
assert.equal(zAnnotationStyle.safeParse({ fontSizePoints: 6, color: 'red' }).success, false)
assert.equal(zAnnotationStyle.safeParse({ fontSizePoints: 6, color: '#000000\n' }).success, false)
assert.equal(zAnnotationStyle.safeParse({ fontSizePoints: null, color: '#000000' }).success, true)
const client = createClient({ baseUrl: 'http://contract.test', fetch: async () => Response.json({ state: 'corrupt-response' }) })
await assert.rejects(() => getScore({ client, path: { id: '00000000-0000-4000-8000-000000000001' }, headers: { 'X-Score-Token': 'contract-test' }, throwOnError: true }), error => error instanceof Error && error.name === 'ZodError')
assert.equal(zGetScoreResponse.safeParse({ state: 'corrupt-response' }).success, false)
console.log('14 resource operations, 202 Location, capability headers, ProblemDetails, numeric constraints, malformed responses and SDK runtime validation passed')
