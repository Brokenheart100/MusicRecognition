import { skipHydrate } from 'pinia'
import { StorageSerializers, useSessionStorage, useStorage as useVueUseStorage } from '@vueuse/core'
import type { Ref } from 'vue'
import type { MusicFontFamily } from '~~/shared/api/generated/types.gen'
import { DEFAULT_RECOGNITION_ENGINE, parseRecognitionEngine, type RecognitionEngineKind } from '~~/shared/types/recognition'
import { RecentScoreSchema, type Draft, type RecentScore } from '~~/shared/types/score'
import { parseStoredDraft } from '~/utils/score/draft'

// 浏览器存储键：最近乐谱列表带版本号，方便未来格式升级。
const storageKey = 'pujian:scores:v1'

// 工作台持久化：最近乐谱、当前文档 id、上传凭证、草稿、音乐字体和引擎偏好。
// 从 workspace store 拆出，store 只负责把这些浏览器状态和服务器状态编排在一起。
export function useWorkspaceStorage(error: Ref<string>) {
  const { t } = useI18n()
  // 浏览器存储（localStorage、sessionStorage）的通用设置：组件挂载后再初始化，
  // 同步写入，不监听其他标签页的改动，写入失败时转成可读错误。
  const storageOptions = {
    initOnMounted: true, writeDefaults: false, flush: 'sync' as const, listenToStorageChanges: false,
    onError: () => { error.value = t('store.storageError') },
  }
  // Server state must never overwrite browser-owned records during Pinia hydration.
  // skipHydrate 让服务端渲染阶段不读本地存储，避免客户端和服务器画面不一致。
  // 自定义读写：逐条校验格式（坏数据直接丢掉），最多保留 40 条最近记录。
  const recent = skipHydrate(useVueUseStorage<RecentScore[]>(storageKey, [], undefined, {
    ...storageOptions,
    serializer: {
      read: (raw) => {
        try {
          const values: unknown = JSON.parse(raw)
          return Array.isArray(values) ? values.flatMap(value => {
            const parsed = RecentScoreSchema.safeParse(value)
            return parsed.success ? [parsed.data] : []
          }).slice(0, 40) : []
        } catch { return [] }
      },
      write: JSON.stringify,
    },
  }))
  // 记住上次打开的是哪份乐谱，刷新页面后自动恢复。
  const activeId = useVueUseStorage<string | null>('pujian:active', null, undefined, { ...storageOptions, serializer: StorageSerializers.string })
  // 进行中的上传：文件身份、访问令牌（token）和幂等键（Idempotency-Key）。
  // 存在 sessionStorage 里，同一标签页刷新后重试上传可以复用，不会重复建任务。
  const pendingUpload = useSessionStorage<{ identity: string; token: string; key: string } | null>('pujian:upload', null, {
    ...storageOptions,
    serializer: {
      read: (raw) => {
        try {
          const value = JSON.parse(raw)
          return typeof value?.identity === 'string' && /^[a-f0-9]{64}$/.test(value?.token) && typeof value?.key === 'string' ? value : null
        } catch { return null }
      },
      write: JSON.stringify,
    },
  })
  // The key changes only after a revision has loaded, before restoring its draft.
  // 当前草稿对应的存储键；切换任务或修订后才更新，避免写到错误位置。
  const storedDraftKey = ref('pujian:draft:inactive')
  // 按任务 id 加修订号持久化的草稿，刷新页面后恢复未保存的修改。
  const storedDraft = useVueUseStorage<Draft | null>(storedDraftKey, null, undefined, {
    ...storageOptions,
    serializer: { read: parseStoredDraft, write: JSON.stringify },
  })
  // 谱面音乐字体：Auto 由识别运行时按图像判断 Bravura/Leland/Primus，也可在上传前手动指定。
  const musicFamily = ref<MusicFontFamily>('Auto')
  // 识别引擎：默认 Audiveris；设置页切换后保存到浏览器，并用于之后上传的新乐谱。
  const engine = useVueUseStorage<RecognitionEngineKind>('pujian:engine', DEFAULT_RECOGNITION_ENGINE, undefined, {
    ...storageOptions,
    serializer: { read: parseRecognitionEngine, write: value => value },
  })
  return { recent, activeId, pendingUpload, storedDraftKey, storedDraft, musicFamily, engine }
}
