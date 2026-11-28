// 本机设置代理：只转发 /api/settings/recognition，且只允许通过 localhost 打开。
// 单独做一层本机检查，是因为部署后远程浏览器也可能经过 Nuxt 服务端代理。
// Nuxt 开发代理拿到的是内部转发连接，socket 上没有对端地址，所以这里以 Host 头为准：
// 远程浏览器访问域名或局域网 IP 时 Host 不是回环地址，直接拒绝。
function isLoopbackHost(host: string) {
  const hostname = host.startsWith('[') ? host.slice(1, host.indexOf(']')) : host.split(':')[0]!
  return hostname === 'localhost' || hostname === '::1' || /^127(?:\.\d{1,3}){3}$/.test(hostname)
}

// 生产环境直接由 Node HTTP 服务接客，socket 上能看到真实对端；远程地址一律拒绝。
// Nuxt 开发服务器的设置请求走内部转发，socket 没有对端地址，这时退回 Host 检查（开发服务器只监听 localhost）。
function peerIsLocal(event: { node: { req: { socket?: { remoteAddress?: string } } } }) {
  const address = event.node.req.socket?.remoteAddress
  if (!address) return true
  const normalized = address.replace(/^::ffff:/, '')
  return normalized === '::1' || /^127(?:\.\d{1,3}){3}$/.test(normalized)
}

// 写操作再要求同源 Origin，挡住恶意网页借本机浏览器改设置；GET 只读且不返回密钥，不额外要求。
function isSameOriginWrite(event: { method: string; node: { req: { headers: Record<string, string | string[] | undefined> } } }) {
  if (event.method !== 'PUT') return true
  const origin = event.node.req.headers.origin
  const host = event.node.req.headers.host
  if (typeof origin !== 'string' || typeof host !== 'string') return false
  try { return new URL(origin).host === host } catch { return false }
}

export default defineEventHandler(async (event) => {
  const suffix = (getRouterParam(event, 'path') || '').replace(/\/$/, '')
  if (suffix !== 'recognition' || !['GET', 'PUT'].includes(event.method)) {
    throw createError({ statusCode: 404, statusMessage: 'Route not found' })
  }
  if (!peerIsLocal(event) || !isLoopbackHost(event.node.req.headers.host || '') || !isSameOriginWrite(event)) {
    throw createError({ statusCode: 403, statusMessage: 'Settings are only available on this machine via localhost' })
  }
  const configured = useRuntimeConfig(event).apiBase
  if (!configured) throw createError({ statusCode: 503, statusMessage: 'Recognition API is not configured' })
  const base = new URL(configured)
  if (!['http:', 'https:'].includes(base.protocol)) throw createError({ statusCode: 503, statusMessage: 'Invalid recognition API configuration' })
  setResponseHeader(event, 'Cache-Control', 'private, no-store')
  return proxyRequest(event, new URL('/api/settings/' + suffix, base).href, {
    streamRequest: event.method === 'PUT',
    headers: { cookie: '', authorization: '' },
    fetchOptions: { redirect: 'manual' },
  })
})
