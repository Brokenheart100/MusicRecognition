// 从 $fetch、生成的 SDK 或普通 Error 中取出可读错误说明。
// 生成的 SDK 在 throwOnError 时直接抛 ProblemDetails JSON（detail/title 在顶层），
// 而 $fetch 的错误把响应体放在 data 里；两处统一处理。
type ProblemShape = {
  title?: string
  detail?: string
  message?: string
  statusMessage?: string
  data?: { detail?: string; title?: string }
}

export function describeRequestError(reason: unknown): string {
  const failure = reason as ProblemShape | null | undefined
  return failure?.data?.detail || failure?.data?.title || failure?.detail || failure?.title
    || failure?.statusMessage || failure?.message || String(reason)
}
