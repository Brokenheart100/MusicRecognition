// 谱号相关类型直接复用自动生成的接口契约（shared/api/generated），避免前端与 OpenAPI 漂移。
export type { ClefCandidate, ClefChange, ClefEvent, ClefIssue, ClefResolution, ClefReview, ClefStaffTimeline, ClefTimeline } from '../api/generated/types.gen'
// 本机草稿校验沿用生成的谱号时间轴规则；旧草稿缺少 clefTimeline 时由 DraftSchema 补 null。
export { zClefTimeline } from '../api/generated/zod.gen'
// 界面可编辑的谱号种类与门禁三态在类型层收窄，供选择器与提示使用。
export type ClefKind = 'treble' | 'bass' | 'alto' | 'tenor'
export type ClefReviewStatus = 'pass' | 'needs_review' | 'blocked'
