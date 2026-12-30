// 分组导出：页码先去重排序，再按固定页数切成连续组；非法页数返回空数组。
export function groupPageNumbers(pageNumbers: readonly number[], size: number): number[][] {
  if (!Number.isInteger(size) || size < 1) return []
  const sorted = [...new Set(pageNumbers)].filter(number => Number.isInteger(number) && number > 0).sort((a, b) => a - b)
  const groups: number[][] = []
  for (let index = 0; index < sorted.length; index += size) groups.push(sorted.slice(index, index + size))
  return groups
}
