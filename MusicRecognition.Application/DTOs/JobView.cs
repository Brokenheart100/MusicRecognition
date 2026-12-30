using MusicRecognition.Application.Enums;

namespace MusicRecognition.Application.DTOs;

// 任务视图（job view）：接口返回给前端的任务状态，前端靠它轮询并显示识别进度。
// 一个任务可能是一整份多页文档，也可能被拆成逐页的子任务；Pages 就是子任务列表。
// State 取值见 OpenAPI：Queued、Processing、Cancelling、Cancelled、Ready、Failed、Partial。
public sealed record JobView(Guid Id, string FileName, string State, int Attempts, int CurrentRevision,
    bool CancelRequested, string? ErrorCode, string? ErrorMessage, DateTimeOffset CreatedAt, DateTimeOffset UpdatedAt,
    PreprocessingMode Preprocessing = PreprocessingMode.None, int PageCount = 1, PageJobView[]? Pages = null,
    RecognitionEngineKind Engine = RecognitionEngineKind.Audiveris, MusicFontFamily MusicFamily = MusicFontFamily.Auto,
    int? RecognitionProgress = null, int? LayoutProgress = null);
// 单页视图：页码、子任务 ID、状态、当前修订版本、错误码、该页的导出状态（ExportState）、当前修订的标注总数和未标识数量。
// NoteCount 取自当前修订快照的 notes 数组；尚未生成修订时为 null，0 表示快照确实没有音符。
// UnannotatedCount 是当前修订排版后仍没有可见简谱数字的数量（未识别/跳过的符头 + 待人工放置的标注），
// 与画布的“处理未标注”和校对提醒同一口径；隐藏标注不计入；排版未完成或指标缺失时为 null。
// RecognitionProgress/LayoutProgress 是运行中阶段的真实里程碑百分比（0–99）；未运行或暂无进度时为 null。
public sealed record PageJobView(int Number, Guid Id, string State, int CurrentRevision, string? ErrorCode, string? ExportState, int? NoteCount = null, int? UnannotatedCount = null,
    int? RecognitionProgress = null, int? LayoutProgress = null);
