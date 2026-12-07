// 本机引擎代理：只转发 /api/local/engine 下的固定路径，且只允许通过 localhost 打开。
// 与谱号模型设置代理一样，以 Host 头判断远程访问，再以同源 Origin 判断写请求。
function isLoopbackHost(host: string) {
  const hostname = host.startsWith('[') ? host.slice(1, host.indexOf(']')) : host.split(':')[0]!
  return hostname === 'localhost' || hostname === '::1' || /^127(?:\.\d{1,3}){3}$/.test(hostname)
}

function peerIsLocal(event: { node: { req: { socket?: { remoteAddress?: string } } } }) {
  const address = event.node.req.socket?.remoteAddress
  if (!address) return true
  const normalized = address.replace(/^::ffff:/, '')
  return normalized === '::1' || /^127(?:\.\d{1,3}){3}$/.test(normalized)
}

function isSameOriginMutation(event: { method: string, node: { req: { headers: Record<string, string | string[] | undefined> } } }) {
  if (event.method === 'GET') return true
  const origin = event.node.req.headers.origin
  const host = event.node.req.headers.host
  if (typeof origin !== 'string' || typeof host !== 'string') return false
  try { return new URL(origin).host === host } catch { return false }
}

export default defineEventHandler(async (event) => {
  const suffix = (getRouterParam(event, 'path') || '').replace(/\/$/, '')
  const allowed = /^engine(?:\/recheck|\/storage(?:\/cleanup)?|\/provision(?:\/[0-9a-f]{32}(?:\/cancel)?)?)?$/
  if (!allowed.test(suffix) || !['GET', 'POST', 'DELETE'].includes(event.method)) {
    throw createError({ statusCode: 404, statusMessage: 'Route not found' })
  }
  if (!peerIsLocal(event) || !isLoopbackHost(event.node.req.headers.host || '') || !isSameOriginMutation(event)) {
    throw createError({ statusCode: 403, statusMessage: 'Local engine is only available on this machine via localhost' })
  }
  const configured = useRuntimeConfig(event).apiBase
  if (!configured) throw createError({ statusCode: 503, statusMessage: 'Recognition API is not configured' })
  const base = new URL(configured)
  if (!['http:', 'https:'].includes(base.protocol)) throw createError({ statusCode: 503, statusMessage: 'Invalid recognition API configuration' })
  setResponseHeader(event, 'Cache-Control', 'private, no-store')
  return proxyRequest(event, new URL('/api/local/' + suffix, base).href, {
    streamRequest: event.method === 'POST',
    headers: { cookie: '', authorization: '' },
    fetchOptions: { redirect: 'manual' },
  })
})
