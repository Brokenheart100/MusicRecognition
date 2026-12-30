using MusicRecognition.Application.DTOs;
using MusicRecognition.Application.Enums;
using Riok.Mapperly.Abstractions;

namespace MusicRecognition.Application.Mappings;

// 任务实体到接口视图的编译期映射。Mapperly 在构建时生成字段赋值，
// 新增 DTO 字段时若没有对应来源会在编译期报错，避免手写映射悄悄漏字段。
// 映射只投影接口需要的字段；未映射的源字段（令牌哈希、内部调度信息等）是有意排除。
#pragma warning disable RMG020
[Mapper]
public static partial class ScoreJobMappings
{
    // 单页/父任务视图不携带子页列表；多页汇总由 ScoreService.WithPages 在映射后补齐。
    [MapperIgnoreTarget(nameof(JobView.Pages))]
    // 进度来自任务目录里的运行中进度文件，由 ScoreService 读取后补齐，不是实体列。
    [MapperIgnoreTarget(nameof(JobView.RecognitionProgress))]
    [MapperIgnoreTarget(nameof(JobView.LayoutProgress))]
    [MapperIgnoreSource(nameof(ScoreJob.TokenHash))]
    [MapperIgnoreSource(nameof(ScoreJob.RequestHash))]
    [MapperIgnoreSource(nameof(ScoreJob.FileHash))]
    public static partial JobView ToJobView(ScoreJob job);

    // Agent 任务摘要沿用原接口的大小写约定：预处理和字体族小写，引擎名保持枚举原名。
    [MapperIgnoreSource(nameof(ScoreJob.TokenHash))]
    [MapperIgnoreSource(nameof(ScoreJob.RequestHash))]
    [MapperIgnoreSource(nameof(ScoreJob.FileHash))]
    [MapProperty(nameof(ScoreJob.Id), nameof(AgentTaskSummary.TaskId))]
    [MapProperty(nameof(ScoreJob.Preprocessing), nameof(AgentTaskSummary.Preprocessing), Use = nameof(PreprocessingText))]
    [MapProperty(nameof(ScoreJob.Engine), nameof(AgentTaskSummary.Engine), Use = nameof(EngineText))]
    [MapProperty(nameof(ScoreJob.MusicFamily), nameof(AgentTaskSummary.MusicFamily), Use = nameof(MusicFamilyText))]
    public static partial AgentTaskSummary ToAgentTaskSummary(ScoreJob job, long sizeBytes);

    private static string PreprocessingText(PreprocessingMode value) => value.ToString().ToLowerInvariant();
    private static string EngineText(RecognitionEngineKind value) => value.ToString();
    private static string MusicFamilyText(MusicFontFamily value) => value.ToString().ToLowerInvariant();
}
#pragma warning restore RMG020
