using TickerQ.Utilities.Base;
using TickerQ.Utilities.Enums;

namespace MusicRecognition.Infrastructure.BackgroundJobs;

// TickerQ 任务的请求只保存任务标识，文件名、令牌等敏感信息不进入持久队列。
public sealed record RecognizeTickerRequest(Guid JobId);
public sealed record LayoutTickerRequest(Guid JobId, int Version);

// TickerQ 的源码生成器直接实例化函数类，并从当前作用域解析构造函数依赖。
// 构造函数参数写全类型名，生成的代码才能找到正确的 DI 服务（ScoreProcessor 是 scoped）。
public sealed class ScoreTickerJobs
{
    public const string RecognizeFunction = "score.recognize";
    public const string LayoutFunction = "score.layout";

    private readonly ScoreProcessor processor;

    public ScoreTickerJobs(MusicRecognition.Infrastructure.ScoreProcessor processor)
    {
        this.processor = processor;
    }

    // 识谱最多同时跑 WorkerCount 个；运行时在 DependencyInjection 里按配置覆盖这个默认值。
    [TickerFunction("score.recognize", TickerTaskPriority.Normal, maxConcurrency: 1)]
    public Task RecognizeAsync(TickerFunctionContext<RecognizeTickerRequest> context, CancellationToken cancellationToken)
        => processor.Recognize(context.Request.JobId, cancellationToken);

    // 排版单独占一个槽位，高优先级且只允许 1 个并发；识谱进行中也能及时完成仅需数秒的排版。
    [TickerFunction("score.layout", TickerTaskPriority.High, maxConcurrency: 1)]
    public Task LayoutAsync(TickerFunctionContext<LayoutTickerRequest> context, CancellationToken cancellationToken)
        => processor.Render(context.Request.JobId, context.Request.Version, cancellationToken);
}
