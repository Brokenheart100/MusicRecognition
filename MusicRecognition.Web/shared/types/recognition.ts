import type { RecognitionEngineKind } from '../api/generated/types.gen'

// 识别引擎的默认值和合法取值集中在这里；设置页、上传表单和浏览器存储共用。
export type { RecognitionEngineKind }
export const RECOGNITION_ENGINES = ['Audiveris', 'Copisteria'] as const satisfies readonly RecognitionEngineKind[]
export const DEFAULT_RECOGNITION_ENGINE: RecognitionEngineKind = RECOGNITION_ENGINES[0]

export function isRecognitionEngine(value: unknown): value is RecognitionEngineKind {
  return typeof value === 'string' && (RECOGNITION_ENGINES as readonly string[]).includes(value)
}

// 浏览器里记住的引擎值只接受已知枚举；旧值或损坏的值回落到默认 Audiveris。
export function parseRecognitionEngine(value: unknown): RecognitionEngineKind {
  return isRecognitionEngine(value) ? value : DEFAULT_RECOGNITION_ENGINE
}
