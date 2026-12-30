import type { Step } from '~~/shared/types/score'

// 七个音名与五种升降记号集中定义；各编辑器只负责套本地化文案。
export const PITCH_STEPS: Step[] = ['C', 'D', 'E', 'F', 'G', 'A', 'B']
const ALTERATION_KEYS = [
  'inspector.alterDoubleFlat',
  'inspector.alterFlat',
  'inspector.alterNatural',
  'inspector.alterSharp',
  'inspector.alterDoubleSharp',
] as const
const ALTERATION_VALUES = [-2, -1, 0, 1, 2] as const

export function alterationOptions(translate: (key: typeof ALTERATION_KEYS[number]) => string): { label: string; value: number }[] {
  return ALTERATION_KEYS.map((key, index) => ({ label: translate(key), value: ALTERATION_VALUES[index]! }))
}
