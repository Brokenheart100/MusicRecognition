// 深拷贝草稿/音高这类纯数据；使用 JSON 往返以兼容 Vue 响应式 Proxy（structuredClone 不能直接克隆 Proxy）。
export function cloneValue<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T
}
