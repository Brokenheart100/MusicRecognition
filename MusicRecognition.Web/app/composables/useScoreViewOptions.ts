import { computed, ref, type Ref } from 'vue'

export type ScoreView = 'original' | 'musicxml'

export interface ScoreViewModels {
  zoom: Ref<number>
  labels: Ref<boolean>
  clefLabels: Ref<boolean>
  staff: Ref<string>
  voice: Ref<string>
  scoreView: Ref<ScoreView>
}

// 页面级视图选项与下拉框数据：缩放、简谱显隐、谱号文字标注、谱表/声部筛选和视图切换。
// 不传 models 时创建页面状态；传入现有 ref 时复用同一份状态，只派生选项。
export function useScoreViewOptions(models?: ScoreViewModels) {
  const { t } = useI18n()
  const store = useWorkspaceStore()
  // 页面级默认值：100% 缩放、显示简谱、谱号文字默认关闭（谱号框仍保留）。
  const zoom = models?.zoom ?? ref(100)
  const labels = models?.labels ?? ref(true)
  const clefLabels = models?.clefLabels ?? ref(false)
  const staff = models?.staff ?? ref('all')
  const voice = models?.voice ?? ref('all')
  const scoreView = models?.scoreView ?? ref<ScoreView>('original')
  // 缩放档位固定为 50%~200%，避免用户拖到极端比例看不清内容。
  // 50% 方便总览整页，200% 方便精确定位密集的数字。
  const zoomLevels = [50, 75, 100, 125, 150, 175, 200] as const
  // 下拉框需要 label 和 value 结构，这里把数字档位转成百分比文字。
  const zoomOptions: { label: string; value: number }[] = zoomLevels.map(n => ({ label: `${n}%`, value: n }))
  // 简谱数字和原文的切换项：开着 labels 时在原谱上叠简谱，关掉只看原文。
  // 关闭后原谱上不再叠加数字，方便对照原文。
  const labelItems = computed(() => [
    { label: t('score.labelsOriginal'), value: 'original' },
    { label: t('score.labelsNumbered'), value: 'numbered' },
  ])
  // 把布尔值 labels 包装成下拉框用的字符串模型，set 时再转回布尔。
  // 默认值来自页面上的 labels（true 表示显示简谱）。
  const labelMode = computed({
    get: () => labels.value ? 'numbered' : 'original',
    set: (value: string | number) => { labels.value = value === 'numbered' },
  })
  // 原文视图和 MusicXML 预览两个页签。
  // MusicXML 是识别后的结构化乐谱，用来检查转换结果。
  const scoreViewItems = computed(() => [
    { label: t('score.viewOriginal'), value: 'original' },
    { label: t('score.viewMusicxml'), value: 'musicxml' },
  ])
  // 页签的字符串模型，保证只可能是两个合法值。
  const scoreViewMode = computed({
    get: () => scoreView.value,
    set: (value: string | number) => { scoreView.value = value === 'musicxml' ? 'musicxml' : 'original' },
  })
  // 谱表筛选项：从当前修订的音符里取出所有谱表号，去重排序后加全部。
  // 多行五线谱（如钢琴大谱表）分别对应不同的谱表编号。
  const staffOptions = computed(() => [{ label: t('score.staffAll'), value: 'all' }, ...[...new Set(store.notes.map(n => n.staff))].sort((a, b) => a - b).map(n => ({ label: t('score.staffN', { n }), value: String(n) }))])
  // 声部筛选项同理；声部号 0 表示未分配，显示成未分配。
  const voiceOptions = computed(() => [{ label: t('score.voiceAll'), value: 'all' }, ...[...new Set(store.notes.map(n => n.voice))].sort((a, b) => a - b).map(n => ({ label: n ? t('score.voiceN', { n }) : t('score.voiceUnassigned'), value: String(n) }))])
  return { zoom, labels, clefLabels, staff, voice, scoreView, zoomLevels, zoomOptions, labelItems, labelMode, scoreViewItems, scoreViewMode, staffOptions, voiceOptions }
}
