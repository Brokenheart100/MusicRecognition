namespace MusicRecognition.Domain.ValueObjects;

// 门禁/音高重算发现的原因（clefReview.reasons），例如缺少行首谱号、冲突、不支持谱号或无法重算音高。
// 字段与 Python clef_gate 输出的 reasons 对齐；可选字段在人工时间轴或特定原因下可能为空。
public sealed record ClefIssue(string Code, int? Staff, int? StaffInPart, int? Measure, double? X, string? Kind,
    string? Source, int? Skipped, string? Detail = null);

// 低置信/待确认的谱号候选（clefReview.pendingCandidates），保留图像位置和分数供工作台高亮。
public sealed record ClefCandidate(int? Measure, int? Staff, int? StaffInPart, string? Kind, double? Score,
    double? X, double? Y, double? W, double? H, bool Confirmed = false, double Confidence = 0, int Skipped = 0);

// 统一 PitchResolver 的重算统计：成功、音高变化和无法确定（被 skipLabel）的音符数量。
public sealed record ClefResolution(int Resolved = 0, int Changed = 0, int Unresolved = 0);

// 谱号门禁结果：status 为 pass/needs_review/blocked，reasons 和 pendingCandidates 驱动工作台高亮与跳过标注。
// SchemaVersion/DiagnosticCount 与 Python 的 GATE_SCHEMA_VERSION/诊断条数保持一致。
public sealed record ClefReview(int SchemaVersion, string Status, ClefIssue[] Reasons, ClefCandidate[] PendingCandidates,
    ClefResolution Resolution, int DiagnosticCount);
