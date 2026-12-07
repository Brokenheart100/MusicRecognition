// 本机引擎状态由本机 API 读取；界面只拿到检查结果和版本，不拿到安装路径。
export type LocalEngineCheckStatus = 'ok' | 'missing' | 'invalid' | 'warning' | 'skipped' | 'unsupported'

export type LocalEngineCheck = { id: string, status: LocalEngineCheckStatus, detail: string | null }

export type LocalEngineStatus = {
  enabled: boolean
  state: 'ready' | 'missing' | 'incomplete' | 'unsupported'
  engineVersion: string | null
  adapterVersion: string | null
  pythonVersion: string | null
  popplerVersion: string | null
  generatedAt: string | null
  checks: LocalEngineCheck[]
}

export type LocalEngineStorage = {
  cacheBytes: number
  cacheFiles: number
  logBytes: number
  logFiles: number
}

export type LocalEngineOperation = {
  id: string
  mode: 'auto' | 'repair' | 'existing'
  state: 'running' | 'cancelling' | 'succeeded' | 'failed' | 'cancelled'
  progress: number
  message: string
  errorCode: string | null
  startedAt: string
  finishedAt: string | null
}
