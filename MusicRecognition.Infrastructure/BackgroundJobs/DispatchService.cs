using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging;
using MusicRecognition.Application.Interfaces;
using MusicRecognition.Infrastructure.Diagnostics;
using MusicRecognition.Infrastructure.Observability;
using TickerQ.Utilities;
using TickerQ.Utilities.Entities;
using TickerQ.Utilities.Interfaces.Managers;

namespace MusicRecognition.Infrastructure.BackgroundJobs;

// 后台调度员：把数据库里“排队中”的任务领出来，交给 TickerQ 真正执行。
// 数据库里的任务表相当于一个发件箱（outbox）：状态持久化，服务重启也不丢任务。
// 多实例部署时靠一把分布式锁互斥，同一时刻只有一个实例在派发。
// The domain records form a durable dispatch outbox. Publishing a TickerQ job twice is safe:
// each handler takes the same per-score lock, then checks the persisted terminal state.
public sealed class DispatchService(IServiceScopeFactory scopes, ITimeTickerManager<TimeTickerEntity> tickers, ILogger<DispatchService> logger) : BackgroundService
{
    // 重试次数与间隔和原来的 Hangfire AutomaticRetry(Attempts = 2, DelaysInSeconds = {5, 15}) 保持一致。
    private static readonly int[] RetryIntervals = [5, 15];
    private const int Retries = 2;

    // 常驻循环：每 2 秒扫一次数据库，把新任务派发出去，直到服务关闭。
    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        // 首次成功扫描前，把旧 Hangfire 调度号上的未完成任务放回 outbox，交给 TickerQ 接管。
        var legacyRecovered = false;
        logger.LogInformation("🚀 后台调度已启动：每 2 秒扫描一次待处理任务（锁 music-dispatch）");
        while (!stoppingToken.IsCancellationRequested)
        {
            try
            {
                // 每轮新建一个依赖注入作用域，用完即释放，数据库连接不会一直挂着。
                await using var scope = scopes.CreateAsyncScope(); var db = scope.ServiceProvider.GetRequiredService<ScoreDb>();
                // 多实例共用一个调度锁；等锁期间不扫描 outbox，避免重复派发。
                await using var gate = await DispatchLock.AcquireAsync(db.Database.GetConnectionString() ?? throw new InvalidOperationException("Missing recognitiondb connection string."), stoppingToken);
                var repository = scope.ServiceProvider.GetRequiredService<IScoreRepository>();
                if (!legacyRecovered) { await RecoverLegacyHangfireAsync(db, stoppingToken); legacyRecovered = true; }
                // 挑出“已排队、未派发、未请求取消”的识谱任务，按提交先后，每轮最多 100 个。
                foreach (var job in await db.Jobs.AsNoTracking().Where(j => j.State == "Queued" && j.BackgroundId == null && !j.CancelRequested).OrderBy(j => j.CreatedAt).ThenBy(j => j.Id).Take(100).ToListAsync(stoppingToken))
                {
                    var id = job.Id;
                    var context = await ScoreDiagnostics.ResolveAsync(repository, job, stoppingToken);
                    using var logScope = logger.BeginScope(context.Scope());
                    // TickerQ 立即持久化并派发识谱；真正的工作仍在 ScoreProcessor.Recognize。
                    var result = await tickers.AddAsync(new TimeTickerEntity
                    {
                        Function = ScoreTickerJobs.RecognizeFunction,
                        Request = TickerHelper.CreateTickerRequest(new RecognizeTickerRequest(id)),
                        ExecutionTime = DateTime.UtcNow,
                        Retries = Retries,
                        RetryIntervals = RetryIntervals
                    }, stoppingToken);
                    if (!result.IsSucceeded || result.Result is null)
                    {
                        logger.LogWarning("⚠️ {ScoreName}：识谱任务 {ScoreId} 加入 TickerQ 失败，下轮重试：{Reason}", context.ScoreName, id, result.Exception?.Message);
                        continue;
                    }
                    var backgroundId = result.Result.Id.ToString("D");
                    // The worker can start before this update. Do not overwrite its state/xmin.
                    // 只回填 TickerQ 作业号，并再次确认状态没被改动，避免覆盖 Worker 写入的进度。
                    await db.Jobs.Where(j => j.Id == id && j.State == "Queued" && j.BackgroundId == null)
                        .ExecuteUpdateAsync(s => s.SetProperty(j => j.BackgroundId, backgroundId), stoppingToken);
                    logger.LogInformation("📥 {ScoreName}：已加入识谱队列（任务 {ScoreId}，Ticker {TickerId}）", context.ScoreName, id, backgroundId);
                }
                // 再处理排版：修订处于排队且未派发时，交给 TickerQ 的 layout 通道生成带简谱标注的 PDF。
                foreach (var revision in await db.Revisions.AsNoTracking().Where(r => r.State == "Queued" && r.BackgroundId == null).OrderBy(r => r.JobId).ThenBy(r => r.Version).Take(100).ToListAsync(stoppingToken))
                {
                    // 修订属于某份乐谱，取父任务信息，让日志上下文能显示文件名。
                    var job = await db.Jobs.AsNoTracking().SingleAsync(j => j.Id == revision.JobId, stoppingToken);
                    var context = await ScoreDiagnostics.ResolveAsync(repository, job, stoppingToken);
                    using var logScope = logger.BeginScope(context.Scope());
                    // 排版走独立函数与并发闸门：即使识谱占满自己的槽位，空出的 Worker 也会优先处理排版。
                    var result = await tickers.AddAsync(new TimeTickerEntity
                    {
                        Function = ScoreTickerJobs.LayoutFunction,
                        Request = TickerHelper.CreateTickerRequest(new LayoutTickerRequest(revision.JobId, revision.Version)),
                        ExecutionTime = DateTime.UtcNow,
                        Retries = Retries,
                        RetryIntervals = RetryIntervals
                    }, stoppingToken);
                    if (!result.IsSucceeded || result.Result is null)
                    {
                        logger.LogWarning("⚠️ {ScoreName}：修订 {Revision} 加入 TickerQ 排版队列失败，下轮重试：{Reason}", context.ScoreName, revision.Version, result.Exception?.Message);
                        continue;
                    }
                    var backgroundId = result.Result.Id.ToString("D");
                    // 同样用条件更新回填 TickerQ 作业号；状态被 Worker 改过就不覆盖。
                    await db.Revisions.Where(r => r.JobId == revision.JobId && r.Version == revision.Version && r.State == "Queued" && r.BackgroundId == null)
                        .ExecuteUpdateAsync(s => s.SetProperty(r => r.BackgroundId, backgroundId), stoppingToken);
                    logger.LogInformation("🎨 {ScoreName}：修订 {Revision} 已加入排版队列（任务 {ScoreId}，Ticker {TickerId}）", context.ScoreName, revision.Version, revision.JobId, backgroundId);
                }
            }
            // 服务正在停止：安静退出循环，不当作错误。
            catch (OperationCanceledException) when (stoppingToken.IsCancellationRequested) { break; }
            // 单次扫描失败不让后台服务退出，记日志后等下一轮重试。
            catch (Exception e) { logger.LogError("❌ 后台任务调度失败，稍后重试：{ExceptionDetail}", LogRedaction.Exception(e)); }
            // 固定 2 秒一轮；空转开销很小，换来新任务几乎立刻被接走。
            await Task.Delay(TimeSpan.FromSeconds(2), stoppingToken);
        }
        logger.LogInformation("🛑 后台任务调度已停止");
    }
    // Hangfire 作业号是数字，TickerQ 的 ticker id 是 Guid。升级后把仍挂在数字作业号上的未完成任务
    // 放回 outbox（清空 BackgroundId；中断的识别/排版回到 Queued，已请求取消的落到 Cancelled），
    // 主循环下一轮会重新投递到 TickerQ；旧 hangfire 表只留作历史，不再被任何代码读取。
    private async Task RecoverLegacyHangfireAsync(ScoreDb db, CancellationToken ct)
    {
        var activeJobs = await db.Jobs.Where(j => j.BackgroundId != null && (j.State == "Queued" || j.State == "Processing" || j.State == "Cancelling")).ToListAsync(ct);
        // 多页父任务的数据库行在拆页后就一直是 Processing（页面进度由 API 按子任务汇总），它不是待执行工作，不能重新投递。
        var legacyJobs = activeJobs.Where(j => !Guid.TryParse(j.BackgroundId, out _))
            .Where(j => !(j.ParentId == null && j.PageCount > 1 && j.PagesPrepared)).ToList();
        foreach (var job in legacyJobs)
        {
            job.BackgroundId = null;
            if (job.CancelRequested || job.State == "Cancelling") job.State = "Cancelled";
            else if (job.State is "Processing" or "Cancelling") job.State = "Queued";
            job.UpdatedAt = DateTimeOffset.UtcNow;
        }
        var activeRevisions = await db.Revisions.Where(r => r.BackgroundId != null && (r.State == "Queued" || r.State == "Processing")).ToListAsync(ct);
        var legacyRevisions = activeRevisions.Where(r => !Guid.TryParse(r.BackgroundId, out _)).ToList();
        foreach (var revision in legacyRevisions)
        {
            revision.BackgroundId = null;
            if (revision.State == "Processing") revision.State = "Queued";
        }
        if (legacyJobs.Count == 0 && legacyRevisions.Count == 0) return;
        await db.SaveChangesAsync(ct);
        logger.LogInformation("♻️ 已接管旧 Hangfire 任务：识谱 {Jobs} 个、排版 {Revisions} 个，改由 TickerQ 调度", legacyJobs.Count, legacyRevisions.Count);
    }
}
